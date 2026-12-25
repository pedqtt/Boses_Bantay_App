"""Shared public address for every approved computer (Phase 3).

Every enrolled computer runs the same Ngrok endpoint with pooling turned on:

    ngrok http 8503 --url <barangay address> --pooling-enabled

Ngrok spreads residents' requests across all computers that are currently
connected, and stops sending to a computer the moment it disconnects. So the
address never changes, and if one computer turns off the others keep serving.

The barangay Ngrok token comes from Supabase Vault (bb_node_bootstrap) and is
passed to ngrok as the NGROK_AUTHTOKEN environment variable for that process
only. It is never written to disk, printed, or logged.

Health gating: a computer only joins the shared address while its chatbot
gateway, bot and Ollama answer, and leaves after several failed checks in a row,
so residents are not sent to a computer that cannot reply.
"""
from urllib.parse import urlparse
from urllib.request import urlopen

GATEWAY_HEALTH = 'http://127.0.0.1:8503/health'


class PoolError(RuntimeError):
    """A readable problem to show the operator (never contains secrets)."""


def gateway_url(bootstrap):
    url = str(((bootstrap or {}).get('gateway') or {}).get('gateway_url') or '').strip().rstrip('/')
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.path not in ('', '/') or parsed.query:
        raise PoolError('The shared public address is not set. A System Administrator can set it in Web Admin > Services > Computers.')
    return f'https://{parsed.hostname}'


def pooled_command(binary, bootstrap, log_path, local_token_available=False):
    """Arguments and extra environment for a pooled ngrok process."""
    url = gateway_url(bootstrap)
    token = str((bootstrap or {}).get('ngrok_authtoken') or '').strip()
    extra_env = {}
    if token:
        extra_env['NGROK_AUTHTOKEN'] = token
    elif not local_token_available:
        raise PoolError('The barangay Ngrok token is not stored in Supabase yet. Ask a System Administrator to finish the Computers setup.')
    arguments = [str(binary), 'http', '8503', '--url', url, '--pooling-enabled',
                 '--log', str(log_path), '--log-format', 'json']
    return arguments, extra_env, url


def gateway_healthy(opener=urlopen, timeout=2):
    try:
        with opener(GATEWAY_HEALTH, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def can_serve(health):
    """Chat needs the gateway, the bot and Ollama. Whisper only affects voice reports."""
    health = health or {}
    return all(health.get(part) == 'online' for part in ('gateway', 'bot', 'ollama'))


class PoolSupervisor:
    """Joins or leaves the shared address based on local health.

    join(), leave() and is_joined() are supplied by the service controller.
    After an operator presses Stop on the tunnel (or Stop all), the supervisor
    stays out of the pool until the operator starts it again.
    """

    def __init__(self, join, leave, is_joined, leave_after=3):
        self.join, self.leave, self.is_joined = join, leave, is_joined
        self.leave_after = max(1, int(leave_after))
        self.paused = False
        self.strikes = 0
        self.last_error = ''

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False
        self.strikes = 0

    def update(self, health):
        """Return the pool state for this check: joined, serving, waiting, left, paused or error."""
        if self.paused:
            return 'paused'
        try:
            joined = bool(self.is_joined())
            if can_serve(health):
                self.strikes = 0
                if joined:
                    return 'serving'
                self.join()
                self.last_error = ''
                return 'joined'
            self.strikes += 1
            if joined and self.strikes >= self.leave_after:
                self.leave()
                return 'left'
            return 'serving' if joined else 'waiting'
        except Exception as error:  # keep heartbeats alive whatever happens
            self.last_error = str(error)[:300]
            return 'error'
