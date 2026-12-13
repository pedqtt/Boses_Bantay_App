"""Verify Boses Bantay app logins at the gateway, without privileged keys.

The mobile app sends the signed-in resident's Supabase access token as
`Authorization: Bearer <token>`. The gateway asks Supabase Auth who the token
belongs to (using only the public anon/publishable key) and caches the answer
briefly, so a conversation does not cost an extra round trip per message.

Tokens are never logged or stored; the cache is keyed by a SHA-256 hash of the
token and lives only in this process's memory.
"""
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# bb_current_role() returns these canonical names (see the Web Admin migration
# 20261105000100_barangay_officer_rbac.sql). Residents are not staff.
STAFF_ROLES = frozenset({
    'Barangay Secretary',
    'Tanod / BPSO',
    'Lupong Tagapamayapa Member',
    'Sangguniang Barangay Kagawad',
    'Punong Barangay (Barangay Captain)',
    'System Administrator',
})

_UUID = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')


class AuthUnavailable(RuntimeError):
    """Supabase could not be reached to verify the login (retryable)."""


def bearer_token(header_value):
    """Return the token from an `Authorization: Bearer ...` header, or ''."""
    value = (header_value or '').strip()
    if not value.lower().startswith('bearer '):
        return ''
    token = value[7:].strip()
    return token if 16 <= len(token) <= 8192 and ' ' not in token else ''


class ResidentAuth:
    def __init__(self, base_url, api_key, cache_seconds=60, max_entries=1024,
                 clock=time.monotonic, opener=urlopen, request_timeout=5):
        self.base_url = (base_url or '').rstrip('/')
        self.api_key = api_key or ''
        self.cache_seconds, self.max_entries = cache_seconds, max_entries
        self.clock, self.opener, self.request_timeout = clock, opener, request_timeout
        self._cache = OrderedDict()
        self._lock = threading.Lock()

    @property
    def configured(self):
        return self.base_url.startswith('https://') and bool(self.api_key)

    def _headers(self, token):
        return {'apikey': self.api_key, 'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}

    def user_id(self, token):
        """The resident's user id, or None if the token is missing/invalid/expired.

        Raises AuthUnavailable when Supabase cannot be reached.
        """
        if not token or not self.configured:
            return None
        key = hashlib.sha256(token.encode('utf-8')).hexdigest()
        now = self.clock()
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[1] > now:
                self._cache.move_to_end(key)
                return cached[0]
            self._cache.pop(key, None)
        request = Request(self.base_url + '/auth/v1/user', headers=self._headers(token))
        try:
            with self.opener(request, timeout=self.request_timeout) as response:
                user = json.loads(response.read(65536))
        except HTTPError as error:
            if error.code in (401, 403):
                return None
            raise AuthUnavailable(f'Supabase Auth returned HTTP {error.code}.') from None
        except Exception as error:
            raise AuthUnavailable(type(error).__name__) from None
        user_id = str(user.get('id') or '') if isinstance(user, dict) else ''
        if not _UUID.fullmatch(user_id):
            return None
        with self._lock:
            self._cache[key] = (user_id, now + self.cache_seconds)
            while len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)
        return user_id

    def staff_role(self, token):
        """The caller's canonical staff role via bb_current_role(), else ''.

        Runs as the signed-in user, so no service-role key is needed.
        Raises AuthUnavailable when Supabase cannot be reached.
        """
        if not token or not self.configured:
            return ''
        headers = {**self._headers(token), 'Content-Type': 'application/json'}
        request = Request(self.base_url + '/rest/v1/rpc/bb_current_role', data=b'{}', method='POST', headers=headers)
        try:
            with self.opener(request, timeout=self.request_timeout) as response:
                role = json.loads(response.read(4096))
        except HTTPError as error:
            if error.code in (401, 403):
                return ''
            raise AuthUnavailable(f'Supabase returned HTTP {error.code}.') from None
        except Exception as error:
            raise AuthUnavailable(type(error).__name__) from None
        return role if isinstance(role, str) else ''

    def is_staff(self, token):
        return self.staff_role(token) in STAFF_ROLES
