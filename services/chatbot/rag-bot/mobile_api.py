"""Local/mobile HTTP adapter for the SAME session/RAG engine as app.py.

Two modes, chosen with BB_GATEWAY_MODE in the shared .env:

* legacy (default): the app sends the shared mobile API key; chat sessions live
  in this computer's SQLite file and are bound with a local signing key.
  Retrieval uses the service-role key.
* stateless: the app sends the resident's Supabase login token. Sessions live
  in Supabase (bb_chat_sessions), owned by that resident, so ANY approved host
  computer can continue the conversation. Retrieval runs as the resident.
  No service-role key, mobile API key or local signing key is needed.

Switch a host to stateless only after the Phase 1 migrations are applied and
the app build that sends login tokens is installed.
"""
import argparse
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

import config
from chat_runtime import runtime_logger
from guide_schema import FRIENDLY_ERROR
from citations import UNVERIFIED
import kb_retrieval
from menu_flow import load_kb, localized, opening
from session_chat import stream_session_message
from sessions import SQLiteSessionStore, SupabaseSessionStore, SessionAccessDenied
from resident_auth import AuthUnavailable, ResidentAuth, STAFF_ROLES, bearer_token
from voice_gateway import VoiceGateway, VoiceFailure


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class Resident:
    """A verified app login for one request. The token is never logged or stored."""
    __slots__ = ('user_id', 'token')
    def __init__(self, user_id, token):
        self.user_id, self.token = user_id, token


class MobileChat:
    def __init__(self, store, signing_key, database_factory, models_factory,
                 resident_store_factory=None, resident_database_factory=None):
        self.store, self.signing_key = store, signing_key
        self.database_factory, self.models_factory = database_factory, models_factory
        # Stateless mode: per-request store/database that run as the resident.
        self.resident_store_factory = resident_store_factory
        self.resident_database_factory = resident_database_factory
        self.lock = threading.Lock()

    def _context(self, resident):
        if resident is None:
            if self.store is None:
                raise APIError(401, 'Mag-sign in muli para magamit ang Barangay-Bot.')
            return self.store, self.database_factory
        if self.resident_store_factory is None:
            raise APIError(503, 'This gateway is not set up for signed-in chats yet.')
        token = resident.token
        database_factory = (lambda: self.resident_database_factory(token)) if self.resident_database_factory else self.database_factory
        return self.resident_store_factory(token), database_factory

    def new_session(self, resident=None):
        store, database_factory = self._context(resident)
        nonce = secrets.token_hex(16)
        if resident is None:
            token = nonce + '.' + hmac.new(self.signing_key, nonce.encode(), hashlib.sha256).hexdigest()
        else:
            # Same shape as legacy ids, but random: ownership is enforced by
            # Supabase (bb_chat_sessions.owner_id = the signed-in resident).
            token = nonce + '.' + secrets.token_hex(32)
        state = store.load(token)
        greeting = opening(state)
        store.save(state)
        reply = {'session_id': token, 'answer': greeting, 'status': 'menu'}
        try:
            starters = kb_retrieval.starters(state.language or 'english', database_factory()) if kb_retrieval.suggestions_enabled() else []
            if starters:
                reply['starters'] = starters  # real questions from published documents; the app may show them in place of the fixed list
        except Exception:
            pass
        return reply

    def validate_session(self, token, resident=None):
        if not isinstance(token, str) or not re.fullmatch(r'[a-f0-9]{32}\.[a-f0-9]{64}', token):
            raise APIError(400, 'Invalid chat session. Start a new chat.')
        if resident is not None:
            return token
        nonce, signature = token.split('.')
        expected = hmac.new(self.signing_key, nonce.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise APIError(401, 'Invalid chat session. Start a new chat.')
        return token

    def reply(self, payload, on_stream_event=None, resident=None):
        if not isinstance(payload, dict):
            raise APIError(400, 'Expected a JSON object.')
        token = self.validate_session(payload.get('session_id'), resident)
        store, database_factory = self._context(resident)
        query = payload.get('query')
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 4000:
            raise APIError(400, 'Enter a question between 1 and 4,000 characters.')
        if not self.lock.acquire(blocking=False):
            raise APIError(503, 'May kasalukuyang request po. Pakisubukan muli sandali.')
        try:
            events = list(stream_session_message(query, token, store,
                database_factory=database_factory, models_factory=self.models_factory, on_stream_event=on_stream_event))
            answer = ''.join(e.text for e in events if e.kind == 'text')
            completed = next((e for e in reversed(events) if e.kind == 'done'), None)
            sources = completed.sources if completed else ()
            state = store.load(token)
            # The existing engine deliberately returns friendly text at its
            # response boundary. Recognize only its exact error-prefix constants.
            failed = any(answer.startswith(message) for message in [*FRIENDLY_ERROR.values(), *UNVERIFIED.values()])
            kb = load_kb()
            suggestions = list(completed.suggestions) if completed and not failed else []
            if not failed and not suggestions:
                if state.current_step == 'categories':
                    suggestions = [localized(c['name'], state.language) for c in kb['categories']]
                elif state.current_step == 'topics':
                    category = next((c for c in kb['categories'] if c['id'] == state.selected_category), None)
                    suggestions = [localized(t['name'], state.language) for t in category['topics']] if category else []
                elif state.current_step == 'detail':
                    suggestions = [localized(d['name'], state.language) for d in kb['details']]
            # Native Text is plain text, so don't show Markdown escape slashes.
            answer = re.sub(r'\\([\\`*_{}\[\]<>#|])', r'\1', answer)
            return {'answer': answer, 'session_id': token,
                'status': 'service_failure' if failed else ('menu' if state.current_step != 'answer' else 'answer'),
                'retryable': failed, 'language': state.language, 'current_step': state.current_step,
                'suggestions': suggestions,
                'sources': [{'id': p.number, 'documentTitle': p.source,
                             'section': ('pahina ' if state.language == 'tagalog' else 'page ') + str(p.page) if p.page else '',
                             'excerpt': p.content} for p in sources]}
        finally:
            self.lock.release()


def handler_for(engine, api_key, voice_gateway=None, web_origins=None, resident_auth=None, mode='legacy'):
    allowed_origins={origin.strip().rstrip("/") for origin in (web_origins or []) if origin.strip()}
    stateless = mode == 'stateless'
    if stateless and resident_auth is None:
        raise ValueError('Stateless mode needs resident_auth.')
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)
            self.request_started=time.perf_counter()
            self.request_id=secrets.token_hex(4)

        def log_message(self, *args):
            pass  # Do not persist questions, IP addresses, keys, or tokens.

        def respond(self, status, body):
            route=self.path if self.path in {'/health','/status','/api/session','/api/chat','/api/chat/stream','/transcribe','/extract','/summarize'} else '[unknown]'
            runtime_logger().info('http request_id=%s method=%s route=%s status=%d duration_ms=%.1f',
                self.request_id,self.command,route,status,(time.perf_counter()-self.request_started)*1000)
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Request-ID', self.request_id)
            origin=self.headers.get('Origin','').rstrip('/')
            if self.path=='/status' and origin and origin in allowed_origins:
                self.send_header('Access-Control-Allow-Origin',origin)
                self.send_header('Vary','Origin')
            self.end_headers()
            self.wfile.write(data)

        def start_event_stream(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache, no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.flush()

        def send_stream_event(self, event):
            data = json.dumps(event, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            self.wfile.write(b'data: ' + data + b'\n\n')
            self.wfile.flush()

        def do_GET(self):
            if self.path=='/health':
                self.respond(200, {'status':'ok','service':'boses-rag-mobile', 'capabilities':['chat', *(['transcription','extraction','summarization'] if voice_gateway else [])]})
                return
            if self.path!='/status':
                self.respond(404, {'error':'Not found'});return
            origin=self.headers.get('Origin','').rstrip('/')
            if origin and origin not in allowed_origins:
                self.respond(403,{'error':'This website origin is not allowed.'});return
            authorization=self.headers.get('Authorization','')
            if not authorization.startswith('Bearer '):
                self.respond(401,{'error':'Sign in to the Web Admin to view service status.'});return
            access_token=authorization[7:].strip()
            authorized=self.web_admin_session_allowed(access_token) if access_token else False
            if authorized is None:
                self.respond(503,{'error':'Could not verify the Web Admin session right now. Please retry.'});return
            if not authorized:
                self.respond(403,{'error':'A signed-in Web Admin staff account is required.'});return
            voice_ready=bool(voice_gateway and voice_gateway.health())
            ollama_ready=False
            try:
                host=(os.environ.get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')
                with urlopen(host+'/api/tags',timeout=2) as response:
                    ollama_ready=response.status==200 and isinstance(json.loads(response.read(1024*1024)),dict)
            except Exception:
                ollama_ready=False
            self.respond(200,{'service':'boses-local-readonly-status','checked_at':datetime.now(timezone.utc).isoformat(),'services':[
                {'id':'api','name':'Mobile chat and voice gateway','status':'online','detail':'Local gateway is responding.'},
                {'id':'transcription','name':'Whisper transcription','status':'online' if voice_ready else 'offline','detail':'Audio transcription upstream.'},
                {'id':'ollama','name':'Ollama AI','status':'online' if ollama_ready else 'offline','detail':'Local chat and embedding models.'},
            ]})

        def web_admin_session_allowed(self, access_token):
            if stateless:
                try:
                    return resident_auth.staff_role(access_token) in STAFF_ROLES
                except AuthUnavailable:
                    return None
            base=(os.environ.get('SUPABASE_URL') or '').rstrip('/')
            anon=os.environ.get('SUPABASE_ANON_KEY','')
            service=os.environ.get('SUPABASE_SERVICE_ROLE_KEY','')
            if not base or not anon or not service:
                return None
            user_request=Request(base+'/auth/v1/user',headers={
                'apikey':anon,'Authorization':'Bearer '+access_token,
                'Accept':'application/json'})
            try:
                with urlopen(user_request,timeout=3) as response:
                    user=json.loads(response.read(65536))
            except HTTPError as error:
                return False if error.code in {401,403} else None
            except Exception:
                return None
            user_id=str(user.get('id') or '')
            if not re.fullmatch(r'[0-9a-fA-F-]{36}',user_id):
                return False
            query=urlencode({'select':'roles(role_name)','id':'eq.'+user_id})
            profile_request=Request(base+'/rest/v1/users?'+query,headers={
                'apikey':service,'Authorization':'Bearer '+service,
                'Accept':'application/json'})
            try:
                with urlopen(profile_request,timeout=3) as response:
                    rows=json.loads(response.read(65536))
            except Exception:
                return None
            if not isinstance(rows,list) or not rows:
                return False
            relation=rows[0].get('roles')
            if isinstance(relation,list):
                relation=relation[0] if relation else {}
            role=relation.get('role_name') if isinstance(relation,dict) else ''
            return role in {
                'Barangay Secretary','Tanod / BPSO','Lupon Member',
                'Kagawad (Committee Chair)','Barangay Captain',
                'Punong Barangay','System Administrator',
            }

        def do_OPTIONS(self):
            origin=self.headers.get('Origin','').rstrip('/')
            if self.path!='/status' or origin not in allowed_origins:
                self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',origin)
            self.send_header('Vary','Origin')
            self.send_header('Access-Control-Allow-Methods','GET, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','Authorization, ngrok-skip-browser-warning')
            self.send_header('Access-Control-Max-Age','600')
            self.send_header('Content-Length','0')
            self.end_headers()

        def do_POST(self):
            stream_started = False
            stream_route = self.path == '/api/chat/stream'
            try:
                # Browser origins are not needed by the native app. A separate
                # explicit CORS/auth deployment is required for web clients.
                if self.headers.get('Origin'):
                    raise APIError(403, 'Browser origins are not enabled for this native mobile adapter.')
                resident = None
                if stateless:
                    token = bearer_token(self.headers.get('Authorization', ''))
                    try:
                        user_id = resident_auth.user_id(token) if token else None
                    except AuthUnavailable:
                        raise APIError(503, 'Hindi ma-verify ang login ngayon. Pakisubukan muli sandali.')
                    if not user_id:
                        raise APIError(401, 'Mag-sign in muli para magamit ang Barangay-Bot.')
                    resident = Resident(user_id, token)
                else:
                    provided = self.headers.get('X-API-Key', '')
                    if not api_key or not hmac.compare_digest(provided.encode(), api_key.encode()):
                        raise APIError(401, 'Hindi tinanggap ang chatbot API key.')
                voice_route = self.path in {'/transcribe','/extract','/summarize'}
                if self.path not in {'/api/session','/api/chat','/api/chat/stream'} and not voice_route:
                    raise APIError(404, 'Not found')
                if self.headers.get('Transfer-Encoding'):
                    raise APIError(400, 'Transfer encoding is not supported.')
                length = int(self.headers.get('Content-Length','0'))
                if voice_route:
                    if voice_gateway is None:
                        raise APIError(503, 'Hindi pa naka-configure ang speech service. Buksan muli ang Start Boses Bantay.')
                    if self.path != '/transcribe' and self.headers.get_content_type() != 'application/json':
                        raise APIError(415, 'Use application/json.')
                    result = voice_gateway.forward(self.path, self.rfile, length, self.headers.get('Content-Type',''))
                    self.respond(200, result)
                    return
                if not 0 < length <= 32768:
                    raise APIError(413, 'Request is empty or too large.')
                if self.headers.get_content_type() != 'application/json':
                    raise APIError(415, 'Use application/json.')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise APIError(400, 'Expected a JSON object.')
                if stream_route:
                    self.start_event_stream()
                    stream_started = True
                    body = engine.reply(payload, on_stream_event=lambda kind, data: self.send_stream_event({'type': kind, **data}), resident=resident)
                    self.send_stream_event({'type': 'done', 'result': body})
                    runtime_logger().info('http request_id=%s method=POST route=/api/chat/stream status=200 duration_ms=%.1f', self.request_id, (time.perf_counter()-self.request_started)*1000)
                    return
                body = engine.new_session(resident) if self.path == '/api/session' else engine.reply(payload, resident=resident)
                self.respond(200, body)
            except SessionAccessDenied:
                body={'answer':'Hindi na valid ang chat session. Magsimula po ng bagong chat.','retryable':False,'status':'service_failure'}
                if stream_started: self.send_stream_event({'type':'error','result':body})
                else: self.respond(401, body)
            except (APIError, VoiceFailure) as error:
                body={'answer':error.message, 'retryable':error.status == 503,'status':'service_failure'}
                if stream_started: self.send_stream_event({'type':'error','result':body})
                else: self.respond(error.status, body)
            except (ValueError, UnicodeError):
                body={'answer':'Invalid request. Please retry.','status':'service_failure'}
                if stream_started: self.send_stream_event({'type':'error','result':body})
                else: self.respond(400, body)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:
                runtime_logger().exception('mobile_api_failed')
                body={'answer':FRIENDLY_ERROR['taglish'],'retryable':True,'status':'service_failure'}
                if stream_started: self.send_stream_event({'type':'error','result':body})
                else: self.respond(503, body)
    return Handler


class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.slots = threading.BoundedSemaphore(16)
    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise
    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request,address)
        finally:
            self.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8503)
    args = parser.parse_args()
    mode = (os.environ.get('GATEWAY_MODE') or 'legacy').strip().lower()
    if mode not in {'legacy', 'stateless'}:
        raise SystemExit('BB_GATEWAY_MODE must be legacy or stateless.')
    key = os.environ.get('RAG_API_KEY','').strip()
    from ollama import Client
    from supabase import create_client
    models = lambda: Client(host=config.OLLAMA_HOST,timeout=180)
    stopped = threading.Event()
    resident_auth = None
    if mode == 'stateless':
        config.validate_supabase_public()
        resident_auth = ResidentAuth(config.SUPABASE_URL, config.SUPABASE_ANON_KEY)
        def resident_database(token):
            client = create_client(config.SUPABASE_URL, config.SUPABASE_ANON_KEY)
            client.postgrest.auth(token)
            return client
        engine = MobileChat(None, b'', None, models,
            resident_store_factory=lambda token: SupabaseSessionStore(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token),
            resident_database_factory=resident_database)
    else:
        if len(key) < 24:
            raise SystemExit('Set a random RAG_API_KEY of at least 24 characters in the backend .env.')
        private = config.ROOT / '.private'
        private.mkdir(exist_ok=True)
        secret_file = private / 'mobile-session.key'
        try:
            with secret_file.open('xb') as target:
                target.write(secrets.token_bytes(32))
        except FileExistsError:
            pass
        secret = secret_file.read_bytes()
        if len(secret) != 32:
            raise SystemExit('Invalid mobile session signing key. Restore it before starting.')
        def database():
            config.validate_supabase()
            return create_client(config.SUPABASE_URL,config.SUPABASE_SERVICE_ROLE_KEY)
        store = SQLiteSessionStore(private / 'mobile-sessions.sqlite3')
        engine = MobileChat(store,secret,database,models)
        def cleanup():
            while not stopped.wait(60):
                store.purge_expired()
        threading.Thread(target=cleanup,daemon=True).start()
    voice_key = os.environ.get('VOICE_UPSTREAM_API_KEY') or key
    voice = VoiceGateway(os.environ.get('VOICE_UPSTREAM_URL','http://127.0.0.1:8000'), voice_key) if voice_key else None
    origins=(os.environ.get('WEB_ADMIN_ORIGINS') or 'https://boses-bantay-web-admin.vercel.app,http://localhost:5173,http://localhost:5175').split(',')
    server = BoundedServer((args.host,args.port),handler_for(engine,key,voice,origins,resident_auth=resident_auth,mode=mode))
    def warm_models():
        # Load the chat and embedding models now so the first resident message is not a cold start.
        try:
            client = models()
            client.chat(model=config.CHAT_MODEL, messages=[{'role': 'user', 'content': 'hi'}], think=False,
                        options={'num_ctx': config.CHAT_NUM_CTX, 'num_predict': 1}, keep_alive=config.CHAT_KEEP_ALIVE)
            client.embed(model=config.QUERY_EMBED_MODEL, input='search_query: warmup', keep_alive=config.EMBED_KEEP_ALIVE)
        except Exception:
            pass
    threading.Thread(target=warm_models, daemon=True).start()
    print(f'Mobile chatbot listening on {args.host}:{args.port} ({mode} mode)',flush=True)
    try:
        server.serve_forever()
    finally:
        stopped.set()
        server.server_close()

if __name__ == '__main__': main()
