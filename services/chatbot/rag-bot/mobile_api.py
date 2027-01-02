"""Chat and voice gateway for the mobile app. The Barangay Bot service (bot-v2) writes the answers.

Two modes, chosen with BB_GATEWAY_MODE in the shared .env:

* legacy (default): the app sends the shared mobile API key; chat sessions live
  in this computer's SQLite file and are bound with a local signing key.
* stateless: the app sends the resident's Supabase login token. Sessions live
  in Supabase (bb_chat_sessions), owned by that resident, so ANY approved host
  computer can continue the conversation. The bot reads as the resident.
  No service-role key, mobile API key or local signing key is needed.

Switch a host to stateless only after the Phase 1 migrations are applied and
the app build that sends login tokens is installed.
"""
import argparse
import collections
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
from bot_client import BotClient, BotUnavailable, redact_personal_text
from menu_flow import load_kb
from sessions import SQLiteSessionStore, SupabaseSessionStore, SessionAccessDenied
from resident_auth import AuthUnavailable, ResidentAuth, STAFF_ROLES, bearer_token
from voice_gateway import VoiceGateway, VoiceFailure

BOT_OFF = 'Hindi available ang Barangay-Bot ngayon. Pakisubukan muli mamaya.'
BOT_SLOW = 'Matagal sumagot ang Barangay-Bot. Pakisubukan muli.'
BOT_BUSY = 'Maraming nagtatanong ngayon. Pakisubukan muli sandali.'
HEARTBEAT = 5         # seconds between "still working" signals to a waiting phone
AT_ONCE = 1           # questions answered at the same time. More is not faster: the graphics card is the limit (measured 26 December 2026)
MAX_WAITING = 60      # questions in line on this computer; more are asked to try again
GONE_AFTER = 45       # a question nobody has waited for this long is dropped from the line
KEEP_ANSWER = 180     # an answer stays this long, for a phone that lost the connection and asks again


class Question:
    """One question in line. A phone that reconnects with the same request id waits for this one again."""
    def __init__(self):
        self.done, self.seen, self.finished = threading.Event(), time.monotonic(), None
        self.body = self.error = None

    def wait(self, still_here=None):
        while not self.done.wait(HEARTBEAT):
            if still_here:
                still_here()  # raises when the phone has hung up
            self.seen = time.monotonic()
        if self.error:
            raise self.error
        return self.body

    def finish(self, body=None, error=None):
        self.body, self.error, self.finished = body, error, time.monotonic()
        self.done.set()


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class Resident:
    """A verified app login for one request. The token is never logged or stored."""
    __slots__ = ('user_id', 'token')
    def __init__(self, user_id, token):
        self.user_id, self.token = user_id, token


class MobileChat:
    def __init__(self, store, signing_key, bot, resident_store_factory=None):
        self.store, self.signing_key, self.bot = store, signing_key, bot
        self.resident_store_factory = resident_store_factory  # stateless mode: a store that runs as the resident
        self.lock = threading.Lock()
        self.line = collections.deque()   # questions waiting for their turn
        self.questions = {}               # (resident, session, request id) -> Question
        self.busy = []                    # the chats that are being answered now

    def _store(self, resident):
        if resident is None:
            if self.store is None:
                raise APIError(401, 'Mag-sign in muli para magamit ang Barangay-Bot.')
            return self.store
        if self.resident_store_factory is None:
            raise APIError(503, 'This gateway is not set up for signed-in chats yet.')
        return self.resident_store_factory(resident.token)

    def new_session(self, resident=None):
        store = self._store(resident)
        nonce = secrets.token_hex(16)
        if resident is None:
            token = nonce + '.' + hmac.new(self.signing_key, nonce.encode(), hashlib.sha256).hexdigest()
        else:
            # Same shape as legacy ids, but random: ownership is enforced by
            # Supabase (bb_chat_sessions.owner_id = the signed-in resident).
            token = nonce + '.' + secrets.token_hex(32)
        state = store.load(token)
        state.opened = True
        store.save(state)
        reply = {'session_id': token, 'answer': load_kb()['greeting'], 'status': 'menu'}
        starters = self.bot.starters(resident.token if resident else '')
        if starters:
            reply['starters'] = starters
        cards = self.bot.cards(resident.token if resident else '')
        if cards:
            reply['cards'] = cards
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

    def reply(self, payload, resident=None, still_here=None):
        if not isinstance(payload, dict):
            raise APIError(400, 'Expected a JSON object.')
        token = self.validate_session(payload.get('session_id'), resident)
        store = self._store(resident)
        query = payload.get('query')
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 4000:
            raise APIError(400, 'Enter a question between 1 and 4,000 characters.')
        request_id = payload.get('request_id')
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9-]{8,64}', request_id):
            request_id = secrets.token_hex(16)  # an older app: every request is a new question
        card = payload.get('card')  # the document card the resident opened right before typing this
        if isinstance(card, str) and re.fullmatch(r'[a-f0-9]{16}', card):
            self.bot.opened(token, card, resident.token if resident else '')
        key = (resident.user_id if resident else '', token, request_id)
        with self.lock:
            now = time.monotonic()
            for old in [k for k, q in self.questions.items() if q.finished is not None and now - q.finished > KEEP_ANSWER]:
                del self.questions[old]
            question = self.questions.get(key)
            if question is not None and question.error is not None:
                question = None  # it failed before, so asking again is a real new try
            if question is not None:
                question.seen = now
            else:
                if len(self.line) >= MAX_WAITING:
                    raise APIError(503, BOT_BUSY)
                question = self.questions[key] = Question()
                item = (question, token, query.strip(), store, resident)
                self.line.append(item)
                if len(self.busy) < AT_ONCE:
                    self.busy.append(None)
                    threading.Thread(target=self._work, daemon=True).start()
                else:
                    threading.Thread(target=self._skip_line, args=(item,), daemon=True).start()
        return question.wait(still_here)

    def _work(self):
        """Answers questions from the line, first come, first served. Up to AT_ONCE of these run. One chat gets one answer at a time."""
        while True:
            with self.lock:
                self.busy.remove(None)
                item = next((i for i in self.line if i[1] not in self.busy), None)
                if item is None:
                    return
                self.line.remove(item)
                self.busy.append(item[1])
            self._finish(item)

    def _finish(self, item):
        question, token, query, store, resident = item
        try:
            if time.monotonic() - question.seen > GONE_AFTER:
                raise APIError(503, BOT_SLOW)
            question.finish(self._answer(token, query, store, resident))
        except Exception as error:
            question.finish(error=error)
        finally:
            with self.lock:
                self.busy[self.busy.index(token)] = None

    def _skip_line(self, item):
        """A call for help, or a question whose answer is already known, does not wait for the others."""
        _, token, query, _, resident = item
        if not self.bot.ready(token, redact_personal_text(query), resident.token if resident else ''):
            return
        with self.lock:
            if item not in self.line or token in self.busy:
                return  # it is being answered already
            self.line.remove(item)
            self.busy.append(token)
        self._finish(item)
        with self.lock:
            if len(self.busy) > AT_ONCE:
                self.busy.remove(None)  # the others already take the next questions
                return
        self._work()

    def rate(self, payload, resident=None):
        """The resident marks an answer of this chat as helpful or not helpful, or takes that back."""
        self.validate_session(payload.get('session_id'), resident)
        row_id, not_helpful = payload.get('id'), payload.get('not_helpful')
        if not (isinstance(row_id, str) and re.fullmatch('[0-9a-f]{12}', row_id) and isinstance(not_helpful, bool)):
            raise APIError(400, 'Invalid mark.')
        helpful, reason = payload.get('helpful') is True and not not_helpful, payload.get('reason')
        if reason not in (None, 'wrong', 'incomplete', 'off_topic', 'unclear', 'outdated', 'tagalog', 'other'):
            raise APIError(400, 'Invalid mark.')
        try:
            self.bot.rate(row_id, not_helpful, helpful, reason if not_helpful else None)
        except (BotUnavailable, TimeoutError):
            raise APIError(503, BOT_OFF)
        return {'ok': True}

    def corrections(self, payload):
        """The phone sends the fee answers it kept; it learns which ones were corrected. Nothing is logged or saved."""
        answers = payload.get('answers')
        good = isinstance(answers, list) and len(answers) <= 10 and all(
            isinstance(item, dict) and isinstance(item.get('question'), str) and 0 < len(item['question']) <= 300
            and isinstance(item.get('fees'), list) and len(item['fees']) <= 12 and all(isinstance(fee, str) and len(fee) <= 24 for fee in item['fees'])
            and type(item.get('at')) in (int, float) for item in answers)
        if not good:
            raise APIError(400, 'Invalid list of answers.')
        try:
            found = self.bot.corrections([{key: item[key] for key in ('question', 'fees', 'at')} for item in answers]) if answers else []
        except (BotUnavailable, TimeoutError):
            raise APIError(503, BOT_OFF)
        return {'corrections': found}

    def _answer(self, token, query, store, resident):
        state = store.load(token)  # refuses a session that belongs to someone else
        try:
            reply = self.bot.ask(token, redact_personal_text(query), resident.token if resident else '')
        except BotUnavailable as error:
            runtime_logger().warning('bot_unavailable reason=%s', error)
            raise APIError(503, BOT_OFF)
        except TimeoutError:
            raise APIError(503, BOT_SLOW)
        state.language = reply['language']
        try:
            store.save(state)  # keeps the chat session from expiring; no question or answer is stored
        except Exception:
            runtime_logger().exception('session_save_failed')
        return {**reply, 'session_id': token}


STAFF_TEST_GAP = 15  # seconds between staff tests, for the whole gateway


def handler_for(engine, api_key, voice_gateway=None, web_origins=None, resident_auth=None, mode='legacy'):
    allowed_origins={origin.strip().rstrip("/") for origin in (web_origins or []) if origin.strip()}
    stateless = mode == 'stateless'
    staff_test_guard, staff_test_running, staff_test_last = threading.Lock(), threading.Lock(), [0.0]
    if stateless and resident_auth is None:
        raise ValueError('Stateless mode needs resident_auth.')
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)
            self.request_started=time.perf_counter()
            self.request_id=secrets.token_hex(4)
            self.body_read=False

        def log_message(self, *args):
            pass  # Do not persist questions, IP addresses, keys, or tokens.

        def skip_body(self):
            """Take in a small unread request first. Otherwise Windows cuts the connection and the phone never sees the reason."""
            if self.command != 'POST' or self.body_read: return
            self.body_read = True
            try:
                length = int(self.headers.get('Content-Length','0'))
                if 0 < length <= 32768: self.rfile.read(length)
            except (ValueError, OSError):
                pass

        def respond(self, status, body):
            self.skip_body()
            route=self.path if self.path in {'/health','/status','/api/session','/api/chat','/api/chat/stream','/transcribe'} else '[unknown]'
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
            if self.path in {'/status','/api/staff-test'} and origin and origin in allowed_origins:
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

        def send_heartbeat(self):
            self.wfile.write(b': waiting\n\n')
            self.wfile.flush()

        def do_GET(self):
            if self.path=='/health':
                self.respond(200, {'status':'ok','service':'boses-rag-mobile', 'capabilities':['chat', *(['transcription'] if voice_gateway else [])]})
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
            if self.path not in {'/status','/api/staff-test'} or origin not in allowed_origins:
                self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',origin)
            self.send_header('Vary','Origin')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS' if self.path=='/api/staff-test' else 'GET, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type, ngrok-skip-browser-warning')
            self.send_header('Access-Control-Max-Age','600')
            self.send_header('Content-Length','0')
            self.end_headers()

        def staff_test(self):
            """A test for signed-in Web Admin staff: one question through the public address and the same bot, marked as a staff test.
            One at a time and not more often than every STAFF_TEST_GAP seconds, so it cannot slow residents down."""
            origin=self.headers.get('Origin','').rstrip('/')
            if not origin or origin not in allowed_origins:
                self.respond(403,{'error':'This website origin is not allowed.'});return
            authorization=self.headers.get('Authorization','')
            if not authorization.startswith('Bearer '):
                self.respond(401,{'error':'Sign in to the Web Admin to run a staff test.'});return
            access_token=authorization[7:].strip()
            authorized=self.web_admin_session_allowed(access_token) if access_token else False
            if authorized is None:
                self.respond(503,{'error':'Could not verify the Web Admin session right now. Please retry.'});return
            if not authorized:
                self.respond(403,{'error':'A signed-in Web Admin staff account is required.'});return
            try:
                length=int(self.headers.get('Content-Length','0'))
            except ValueError:
                length=0
            if not 0 < length <= 2048 or self.headers.get_content_type()!='application/json':
                self.respond(400,{'error':'Send a small JSON request.'});return
            self.body_read=True
            try:
                payload=json.loads(self.rfile.read(length))
            except ValueError:
                payload=None
            if not isinstance(payload,dict):
                self.respond(400,{'error':'Expected a JSON object.'});return
            bot=getattr(engine,'bot',None)
            try:
                if payload.get('action')=='examples':
                    self.respond(200,{'questions':bot.staff_examples(access_token)});return
                question=redact_personal_text(str(payload.get('question') or '').strip())
                if payload.get('action')!='ask' or not 5<=len(question)<=300:
                    self.respond(400,{'error':'Type a question of 5 to 300 characters.'});return
                with staff_test_guard:
                    waited=time.monotonic()-staff_test_last[0]
                    if waited<STAFF_TEST_GAP:
                        self.respond(429,{'error':f'Please wait {int(STAFF_TEST_GAP-waited)+1} more seconds before the next staff test.'});return
                    if not staff_test_running.acquire(blocking=False):
                        self.respond(429,{'error':'A staff test is already running. Please wait for it to finish.'});return
                    staff_test_last[0]=time.monotonic()
                try:
                    began=time.perf_counter()
                    answer,source=bot.staff_ask(question,access_token)
                    took=int((time.perf_counter()-began)*1000)
                finally:
                    staff_test_running.release()
                self.respond(200,{'service':'boses-staff-test','marked':'staff test','checked_at':datetime.now(timezone.utc).isoformat(),'question':question,'answer':answer,'source':source,'ms':took})
            except BotUnavailable:
                self.respond(503,{'error':'The chatbot is not running on this computer. Please start it in the Services App.'})
            except TimeoutError:
                self.respond(504,{'error':'The chatbot took too long to answer.'})

        def do_POST(self):
            if self.path=='/api/staff-test':
                return self.staff_test()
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
                voice_route = self.path == '/transcribe'
                if self.path not in {'/api/session','/api/chat','/api/chat/stream','/api/corrections','/api/rate'} and not voice_route:
                    raise APIError(404, 'Not found')
                if self.headers.get('Transfer-Encoding'):
                    raise APIError(400, 'Transfer encoding is not supported.')
                length = int(self.headers.get('Content-Length','0'))
                if voice_route:
                    if voice_gateway is None:
                        raise APIError(503, 'Hindi pa naka-configure ang speech service. Buksan muli ang Start Boses Bantay.')
                    self.body_read = True
                    result = voice_gateway.forward(self.path, self.rfile, length, self.headers.get('Content-Type',''))
                    self.respond(200, result)
                    return
                if not 0 < length <= 32768:
                    raise APIError(413, 'Request is empty or too large.')
                if self.headers.get_content_type() != 'application/json':
                    raise APIError(415, 'Use application/json.')
                self.body_read = True
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise APIError(400, 'Expected a JSON object.')
                if stream_route:
                    self.start_event_stream()
                    stream_started = True
                    self.send_heartbeat()  # tells the app at once that a computer has its question
                    body = engine.reply(payload, resident=resident, still_here=self.send_heartbeat)
                    self.send_stream_event({'type': 'done', 'result': body})
                    runtime_logger().info('http request_id=%s method=POST route=/api/chat/stream status=200 duration_ms=%.1f', self.request_id, (time.perf_counter()-self.request_started)*1000)
                    return
                body = (engine.new_session(resident) if self.path == '/api/session' else engine.corrections(payload) if self.path == '/api/corrections' else engine.rate(payload, resident) if self.path == '/api/rate'
                        else engine.reply(payload, resident=resident))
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
            except (ConnectionError, TimeoutError):  # the phone hung up
                pass
            except Exception:
                runtime_logger().exception('mobile_api_failed')
                body={'answer':BOT_OFF,'retryable':True,'status':'service_failure'}
                if stream_started: self.send_stream_event({'type':'error','result':body})
                else: self.respond(503, body)
    return Handler


class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.slots = threading.BoundedSemaphore(96)  # more than MAX_WAITING, so a phone in line is never cut off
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


def keep_awake(stopped, every=60):
    """A sleeping computer answers nobody. While this runs and the computer is plugged in, Windows is asked not to sleep by itself.
    On battery it sleeps as usual. Closing the lid or choosing Sleep still works, and the request ends with this program."""
    if os.name != 'nt':
        return
    import ctypes

    class Power(ctypes.Structure):
        _fields_ = [('ac', ctypes.c_ubyte), ('rest', ctypes.c_ubyte * 11)]

    kernel, CONTINUOUS, SYSTEM_REQUIRED = ctypes.windll.kernel32, 0x80000000, 0x00000001
    while True:
        power = Power()
        plugged = not kernel.GetSystemPowerStatus(ctypes.byref(power)) or power.ac != 0  # unknown counts as plugged in
        kernel.SetThreadExecutionState(ctypes.c_uint(CONTINUOUS | (SYSTEM_REQUIRED if plugged else 0)))
        if stopped.wait(every):
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8503)
    args = parser.parse_args()
    mode = (os.environ.get('GATEWAY_MODE') or 'legacy').strip().lower()
    if mode not in {'legacy', 'stateless'}:
        raise SystemExit('BB_GATEWAY_MODE must be legacy or stateless.')
    key = os.environ.get('RAG_API_KEY','').strip()
    stopped = threading.Event()
    bot = BotClient()
    resident_auth = None
    if mode == 'stateless':
        config.validate_supabase_public()
        resident_auth = ResidentAuth(config.SUPABASE_URL, config.SUPABASE_ANON_KEY)
        engine = MobileChat(None, b'', bot,
            resident_store_factory=lambda token: SupabaseSessionStore(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token))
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
        store = SQLiteSessionStore(private / 'mobile-sessions.sqlite3')
        engine = MobileChat(store,secret,bot)
        def cleanup():
            while not stopped.wait(60):
                store.purge_expired()
        threading.Thread(target=cleanup,daemon=True).start()
    voice_key = os.environ.get('VOICE_UPSTREAM_API_KEY') or key
    voice = VoiceGateway(os.environ.get('VOICE_UPSTREAM_URL','http://127.0.0.1:8000'), voice_key) if voice_key else None
    origins=(os.environ.get('WEB_ADMIN_ORIGINS') or 'https://boses-bantay-web-admin.vercel.app,http://localhost:5173,http://localhost:5175').split(',')
    threading.Thread(target=keep_awake, args=(stopped,), daemon=True).start()
    server = BoundedServer((args.host,args.port),handler_for(engine,key,voice,origins,resident_auth=resident_auth,mode=mode))
    threading.Thread(target=bot.warm, daemon=True).start()  # so the first question is not a cold start
    print(f'Mobile chatbot listening on {args.host}:{args.port} ({mode} mode)',flush=True)
    try:
        server.serve_forever()
    finally:
        stopped.set()
        server.server_close()

if __name__ == '__main__': main()
