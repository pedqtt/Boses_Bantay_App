"""One-off: send the backfilled documents to Supabase through the temporary kb_bulk_load function.

Reads the one-time code from .private/kb-upload-token.txt and the project URL and public key from the installed .env
(names BB_SUPABASE_URL, BB_SUPABASE_ANON_KEY). Prints counts only, never secrets.
"""
import json
import re
import sys
from pathlib import Path

import httpx

import config

ENV = Path.home() / 'AppData/Local/BosesBantay/.env'


def env(name):
    m = re.search(rf'^{name}=(.*)$', ENV.read_text(encoding='utf-8'), re.M)
    return m.group(1).strip().strip('"\'')


def parse_statements(sql):
    """Turn the generated per-document .sql back into payload lists by parsing nothing fancy: rebuild from builders."""
    raise NotImplementedError


def main():
    from .backfill_sql import build_payloads  # noqa
    token = (config.ROOT / '.private' / 'kb-upload-token.txt').read_text().strip()
    url, key = env('BB_SUPABASE_URL').rstrip('/'), env('BB_SUPABASE_ANON_KEY')
    for name, payload in build_payloads():
        r = httpx.post(f'{url}/rest/v1/rpc/kb_bulk_load', timeout=120,
                       headers={'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                       json={'p_token': token, 'p_payload': payload})
        print(name, r.status_code, r.text[:200] if r.status_code != 200 else r.json())
        if r.status_code != 200:
            sys.exit(1)


if __name__ == '__main__':
    main()
