"""Enroll this computer as a Boses Bantay host and keep it registered (Phase 2).

A System Administrator creates a one-time code in the Web Admin (Services >
Computers > Add computer). Enrolling with that code gives this computer its
own id and secret, stored ENCRYPTED in .private/node-identity.bin with
Windows DPAPI (only this Windows user on this computer can decrypt it).

While services run, the agent sends a heartbeat every ~20 seconds with the
health of the gateway, Whisper and Ollama, so the Web Admin can show which
computers are online. If an administrator revokes the computer, the next
heartbeat says so and the agent erases the stored identity.

Command line (run with the rag-bot .venv Python):
    python node_agent.py enroll ABCDE-FGHJK --name "Barangay Hall PC"
    python node_agent.py status
    python node_agent.py heartbeat      # send one heartbeat now
    python node_agent.py forget         # remove this computer's identity

Secrets are never printed or logged. Only the public Supabase URL and the
public anon/publishable key are needed; no service-role key.
"""
import argparse
import ctypes
import json
import os
import platform
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app_update


def app_version():
    """The build of this install, for example 'Build 20270102172400'. It is the package stamp the installer or the update button
    wrote when it installed this copy, so every computer reports the same kind of value and they can be compared."""
    build = app_update.installed_version()
    return f'Build {build}' if build else 'Unknown build'


APP_VERSION = app_version()
ROOT = Path(__file__).resolve().parent
DEFAULT_IDENTITY = ROOT / '.private' / 'node-identity.bin'
HEALTH_TIMEOUT = 2


class NodeError(RuntimeError):
    """A readable problem to show the operator (never contains secrets)."""


class NodeRevoked(NodeError):
    pass


# ------------------------------------------------------------ secret storage
class _Blob(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_uint32), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = function(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(target))  # UI_FORBIDDEN
    if not ok:
        raise NodeError('Windows could not ' + ('protect' if protect else 'read') + ' the stored computer identity.')
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel32.LocalFree(target.pbData)


def protect(data):
    if os.name == 'nt':
        return b'DPAPI1' + _dpapi(data, True)
    return b'PLAIN1' + data  # non-Windows (tests/development only)


def unprotect(blob):
    if blob.startswith(b'DPAPI1'):
        return _dpapi(blob[6:], False)
    if blob.startswith(b'PLAIN1'):
        return blob[6:]
    raise NodeError('The stored computer identity is unreadable. Run "forget" and enroll again.')


# ----------------------------------------------------------------- health
def _probe(url, opener=urlopen):
    try:
        with opener(url, timeout=HEALTH_TIMEOUT) as response:
            body = response.read(1024 * 1024)
            return (response.status == 200), body
    except Exception:
        return False, b''


def local_health(env=None, opener=urlopen):
    """Health of the local services and the installed Ollama model names."""
    env = env if env is not None else os.environ
    ollama = (env.get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')
    whisper = (env.get('VOICE_UPSTREAM_URL') or 'http://127.0.0.1:8000').rstrip('/')
    gateway_ok, _ = _probe('http://127.0.0.1:8503/health', opener)
    whisper_ok, _ = _probe(whisper + '/health', opener)
    ollama_ok, tags = _probe(ollama + '/api/tags', opener)
    bot_ok, _ = _probe('http://127.0.0.1:8765/api/config', opener)
    models = []
    if ollama_ok:
        try:
            models = sorted({m.get('name', '') for m in json.loads(tags).get('models', []) if m.get('name')})[:20]
        except Exception:
            models = []
    health = {'gateway': 'online' if gateway_ok else 'offline',
              'whisper': 'online' if whisper_ok else 'offline',
              'ollama': 'online' if ollama_ok else 'offline',
              'bot': 'online' if bot_ok else 'offline'}
    health['ready'] = all(value == 'online' for value in health.values())
    return health, {'installed': models, 'chat': 'gemma4:e4b', 'embedding': 'bge-m3'}


# ------------------------------------------------------------------ agent
CHECK_SECONDS = 2    # how often this computer asks Supabase for changes
HEALTH_SECONDS = 20  # how often it tests its own services


def display_id(number):
    """The computer's ID as shown to staff, for example HOST-0000-0001."""
    return f'HOST-{int(number) // 10000:04d}-{int(number) % 10000:04d}' if number else ''


class NodeAgent:
    def __init__(self, base_url, api_key, identity_path=DEFAULT_IDENTITY, opener=urlopen, request_timeout=8):
        self.base_url = (base_url or '').rstrip('/')
        self.api_key = api_key or ''
        self.identity_path = Path(identity_path)
        self.opener, self.request_timeout = opener, request_timeout
        self.lock = threading.Lock()

    @classmethod
    def from_config(cls, **kwargs):
        import config  # loads the shared Boses Bantay .env
        if not config.SUPABASE_URL or not config.SUPABASE_ANON_KEY:
            raise NodeError('Set BB_SUPABASE_URL and BB_SUPABASE_ANON_KEY in the shared Boses Bantay .env.')
        return cls(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, **kwargs)

    # -- identity
    def identity(self):
        if not self.identity_path.is_file():
            return None
        data = json.loads(unprotect(self.identity_path.read_bytes()))
        return data if data.get('node_id') and data.get('node_secret') else None

    @property
    def enrolled(self):
        try:
            return self.identity() is not None
        except NodeError:
            return False

    def _save_identity(self, data):
        self.identity_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.identity_path.with_suffix('.tmp')
        temporary.write_bytes(protect(json.dumps(data).encode('utf-8')))
        os.replace(temporary, self.identity_path)

    def forget(self):
        try:
            self.identity_path.unlink()
        except FileNotFoundError:
            pass

    def _sync_record(self, result):
        """Keep the stored name and ID the same as the database, which assigns them."""
        if not isinstance(result, dict):
            return result
        record = {key: result[key] for key in ('node_name', 'node_number') if result.get(key)}
        identity = self.identity() if record else None
        if identity and any(identity.get(key) != value for key, value in record.items()):
            self._save_identity({**identity, **record})
        return result

    # -- Supabase RPC
    def _rpc(self, name, args):
        if not self.base_url.startswith('https://') or not self.api_key:
            raise NodeError('Supabase is not configured for this computer.')
        request = Request(f'{self.base_url}/rest/v1/rpc/{name}', method='POST',
                          data=json.dumps(args).encode('utf-8'),
                          headers={'apikey': self.api_key, 'Authorization': 'Bearer ' + self.api_key,
                                   'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with self.opener(request, timeout=self.request_timeout) as response:
                body = response.read(256 * 1024)
        except HTTPError as error:
            try:
                message = json.loads(error.read(4096)).get('message') or ''
            except Exception:
                message = ''
            if error.code in (401, 403) and 'not enrolled' in message.lower():
                raise NodeRevoked('This computer is no longer enrolled. Ask an administrator for a new code.') from None
            raise NodeError(message or f'Supabase returned HTTP {error.code}.') from None
        except OSError as error:
            raise NodeError(f'Could not reach Supabase ({type(error).__name__}). Check the internet connection.') from None
        return json.loads(body) if body and body.strip() else None

    # -- operations
    def enroll(self, code, name=None):
        if self.enrolled:
            raise NodeError('This computer is already enrolled. Use "forget" first to enroll it again.')
        machine = {'os': f'{platform.system()} {platform.release()}'.strip(), 'app_version': app_version()}
        rows = self._rpc('bb_node_enroll', {'p_code': code, 'p_node_name': name or None, 'p_machine': machine})
        row = rows[0] if isinstance(rows, list) and rows else rows
        if not isinstance(row, dict) or not row.get('node_id') or not row.get('node_secret'):
            raise NodeError('Supabase returned an unexpected enrollment response.')
        self._save_identity({'node_id': row['node_id'], 'node_secret': row['node_secret'],
                             'node_name': row.get('node_name') or name or 'Host computer'})
        return {'node_id': row['node_id'], 'node_name': row.get('node_name')}

    def _credentials(self):
        identity = self.identity()
        if not identity:
            raise NodeError('This computer is not enrolled yet.')
        return {'p_node_id': identity['node_id'], 'p_secret': identity['node_secret']}

    def _handle_revoked(self, result):
        if isinstance(result, dict) and result.get('status') == 'revoked':
            self.forget()
            raise NodeRevoked('An administrator revoked this computer. Its stored identity was removed.')
        return result

    def bootstrap(self):
        """Gateway settings and the Ngrok token for this start-up. Keep in memory only."""
        try:
            return self._sync_record(self._handle_revoked(self._rpc('bb_node_bootstrap', self._credentials())))
        except NodeRevoked:
            self.forget()
            raise

    def heartbeat(self, health=None, models=None, request_count=None):
        if health is None or models is None:
            health, models = local_health()
        args = {**self._credentials(), 'p_health': health, 'p_app_version': app_version(),
                'p_models': models, 'p_request_count': request_count}
        try:
            return self._sync_record(self._handle_revoked(self._rpc('bb_node_heartbeat', args)))
        except NodeRevoked:
            self.forget()
            raise

    def run(self, stop_event, interval=CHECK_SECONDS, on_status=None, health_source=local_health,
            health_seconds=HEALTH_SECONDS):
        """Heartbeat until stopped or revoked. Network errors are retried quietly."""
        was_enrolled = False
        health = models = None
        checked = 0.0
        while not stop_event.is_set():
            if was_enrolled and not self.enrolled:
                # Another request (for example at service start) found the revocation first.
                if on_status: on_status('revoked', 'An administrator revoked this computer.')
                return
            if self.enrolled:
                was_enrolled = True
                try:
                    # Check in often so renames and revocations arrive quickly; test the local
                    # services (and the shared address) less often, as before.
                    if health is None or time.monotonic() - checked >= health_seconds:
                        health, models = health_source()
                        checked = time.monotonic()
                    self.heartbeat(health, models)
                    if on_status: on_status('online' if health.get('ready') else 'degraded', health)
                except NodeRevoked as error:
                    if on_status: on_status('revoked', str(error))
                    return
                except NodeError as error:
                    if on_status: on_status('error', str(error))
            stop_event.wait(interval)


def start_background(on_status=None, interval=CHECK_SECONDS, health_source=local_health):
    """Start heartbeats in a daemon thread if this computer is enrolled."""
    agent = NodeAgent.from_config()
    stop = threading.Event()
    thread = threading.Thread(target=agent.run, args=(stop, interval, on_status, health_source),
                              name='bb-node-heartbeat', daemon=True)
    thread.start()
    return agent, stop


def main(argv=None):
    parser = argparse.ArgumentParser(description='Enroll this computer as a Boses Bantay host.')
    sub = parser.add_subparsers(dest='command', required=True)
    enroll = sub.add_parser('enroll', help='Enroll with a code from the Web Admin.')
    enroll.add_argument('code')
    enroll.add_argument('--name', help='Name shown in the Web Admin (defaults to the name given with the code).')
    sub.add_parser('status', help='Show whether this computer is enrolled.')
    sub.add_parser('heartbeat', help='Send one heartbeat now.')
    sub.add_parser('forget', help='Remove this computer\'s stored identity.')
    args = parser.parse_args(argv)
    try:
        agent = NodeAgent.from_config()
        if args.command == 'enroll':
            result = agent.enroll(args.code, args.name)
            print(f'Enrolled as "{result["node_name"]}". This computer will appear in the Web Admin once services run.')
        elif args.command == 'status':
            identity = agent.identity()
            print(f'Enrolled as "{identity["node_name"]}".' if identity else 'Not enrolled.')
        elif args.command == 'heartbeat':
            health, models = local_health()
            agent.heartbeat(health, models)
            print('Heartbeat sent: ' + ', '.join(f'{k} {v}' for k, v in health.items() if k != 'ready'))
        elif args.command == 'forget':
            agent.forget()
            print('Stored computer identity removed.')
        return 0
    except NodeError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
