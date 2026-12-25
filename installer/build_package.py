"""Build the downloadable host setup package (run this on the administrator's computer).

    python installer/build_package.py

Creates dist/BosesBantay-Host-Setup.zip containing:
  Setup-BosesBantay.cmd         double-click to install on a new computer
  setup_gui.py                  the setup window (what you see)
  setup_host.py                 the setup program it runs
  public-config.json            the PUBLIC Supabase address and anon key only
  app/boses-bantay-mobile/...   the Services App (runtime files only)
  app/whisper-server/...        the speech worker (source only)

Safety checks before the zip is written:
  * only the public Supabase address and anon (publishable) key are read from the
    shared .env; a server key in that slot stops the build
  * no staged file may contain a server key, the local API key or any value that
    looks like a secret
  * no tests, documents, recordings, transcripts, virtual environments or .env files
"""
import argparse
import json
import re
import sys
import time
import zipfile
from base64 import urlsafe_b64decode
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOBILE = HERE.parent
RAG_BOT = Path('services/chatbot/rag-bot')
BOT = Path('services/chatbot/bot-v2')
WHISPER_FILES = ['app.py', 'chat.py', 'chat_search.py', 'extraction.py', 'llm.py', 'summarize.py', 'requirements.txt']
SKIP_DIRS = {'__pycache__', '.venv', 'venv', '.private', 'docs', 'recordings', 'transcripts', 'node_modules'}
SKIP_NAMES = re.compile(r'^(test_.*|verify_.*|eval.*|\.env.*|.*\.log|.*\.pyc|.*\.md|dev[_-]tools\..*)$', re.I)
SECRET_PATTERNS = [
    re.compile(r'eyJ[A-Za-z0-9_-]{30,}'),                       # JWT (Supabase legacy keys)
    re.compile(r'sb_secret_[A-Za-z0-9_-]{10,}'),
    re.compile(r'sk-[A-Za-z0-9]{20,}'),
    re.compile(r'\bbb-[A-Za-z0-9]{12,}'),                        # old Boses Bantay key style
    re.compile(r'\b[0-9]{2}[A-Za-z0-9]{20,}_[A-Za-z0-9]{20,}\b'),  # Ngrok token style
]


class BuildError(RuntimeError):
    pass


def parse_env(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            name, _, value = line.partition('=')
            values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def _jwt_role(token):
    try:
        payload = token.split('.')[1] + '=' * (-len(token.split('.')[1]) % 4)
        return json.loads(urlsafe_b64decode(payload)).get('role')
    except Exception:
        return None


def public_config(env):
    url = (env.get('BB_SUPABASE_URL') or env.get('EXPO_PUBLIC_SUPABASE_URL') or '').rstrip('/')
    key = env.get('BB_SUPABASE_ANON_KEY') or env.get('EXPO_PUBLIC_SUPABASE_ANON_KEY') or ''
    if not re.fullmatch(r'https://[a-z0-9-]+\.supabase\.co', url):
        raise BuildError('BB_SUPABASE_URL is missing or invalid in the shared .env.')
    if key.startswith('sb_secret_') or _jwt_role(key) == 'service_role':
        raise BuildError('BB_SUPABASE_ANON_KEY holds a SERVER key. Put the public (anon) key there. Nothing was built.')
    if not (key.startswith('sb_publishable_') or _jwt_role(key) == 'anon'):
        raise BuildError('BB_SUPABASE_ANON_KEY is missing or is not a public (anon) key.')
    return {'supabase_url': url, 'supabase_anon_key': key}


def runtime_files(folder, patterns=('*.py', '*.json', 'requirements.txt')):
    for pattern in patterns:
        for path in sorted(Path(folder).glob(pattern)):
            if path.is_file() and not SKIP_NAMES.match(path.name) and not SKIP_DIRS.intersection(path.parts):
                yield path


def collect(mobile, whisper):
    """List of (source path, path inside the zip)."""
    mobile, whisper = Path(mobile), Path(whisper)
    files = []
    launcher = mobile / 'Boses Bantay Controls.cmd'
    if not launcher.is_file():
        raise BuildError('Boses Bantay Controls.cmd was not found in the project folder.')
    files.append((launcher, 'app/boses-bantay-mobile/Boses Bantay Controls.cmd'))
    backend = mobile / RAG_BOT
    if not (backend / 'mobile_api.py').is_file():
        raise BuildError(f'The chatbot backend was not found at {backend}.')
    for path in runtime_files(backend):
        files.append((path, f'app/boses-bantay-mobile/{RAG_BOT.as_posix()}/{path.name}'))
    if not (mobile / BOT / 'start.py').is_file():
        raise BuildError(f'The Barangay Bot was not found at {mobile / BOT}.')
    for path in runtime_files(mobile / BOT, ('*.py', 'requirements.txt')):
        files.append((path, f'app/boses-bantay-mobile/{BOT.as_posix()}/{path.name}'))
    for name in WHISPER_FILES:
        path = whisper / name
        if not path.is_file():
            raise BuildError(f'The Whisper worker file {name} was not found in {whisper}.')
        files.append((path, f'app/whisper-server/{name}'))
    return files


def forbidden_values(env):
    """Private values that must never appear in the package (compared, never printed)."""
    names = ['BB_SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_SERVICE_ROLE_KEY', 'BB_MOBILE_API_KEY', 'BB_VOICE_UPSTREAM_API_KEY',
             'BB_WHISPER_API_KEY', 'RAG_API_KEY', 'WHISPER_API_KEY', 'NGROK_AUTHTOKEN']
    return {name: env[name] for name in names if len(env.get(name, '')) >= 12}


def scan(files, env):
    private = forbidden_values(env)
    for source, target in files:
        if source.suffix.lower() in {'.cmd', '.txt', '.py', '.json'}:
            text = source.read_text(encoding='utf-8', errors='ignore')
            for name, value in private.items():
                if value in text:
                    raise BuildError(f'{target} contains the value of {name}. Nothing was built.')
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    raise BuildError(f'{target} contains something that looks like a secret. Nothing was built.')


README = """Boses Bantay host setup
=======================

1. Unzip this folder anywhere (not inside the zip).
2. Double-click  Setup-BosesBantay.cmd  and follow the window that opens.
   Press Install. It installs the tools and sets up the app.
3. When asked, enter the one-time enrollment code from the Web Admin
   (Services > Computers > Add computer). It expires after 15 minutes,
   so you can also press Enter and enter it later in the app
   (Setup > This computer).
4. The Services App opens by itself when setup finishes. Install the AI models
   under Models, then press Start all. Later, open the app from the
   "Boses Bantay Services" shortcut on the desktop.

Keep the computer on and online while it serves residents. Only computers
approved by a System Administrator can serve; an administrator can revoke a
computer at any time from the Web Admin.

If Windows SmartScreen warns about the setup file, choose "More info" then
"Run anyway" (the file is not code-signed).
"""


def build(mobile=MOBILE, whisper=None, env_file=None, out=None):
    mobile = Path(mobile)
    whisper = Path(whisper or mobile.parent / 'whisper-server')
    shared = mobile.parent / '.env'
    env_file = Path(env_file or (shared if shared.is_file() or not (mobile / '.env').is_file() else mobile / '.env'))
    out = Path(out or mobile / 'dist' / 'BosesBantay-Host-Setup.zip')
    if not env_file.is_file():
        raise BuildError(f'The shared settings file was not found: {env_file}')
    env = parse_env(env_file.read_text(encoding='utf-8-sig'))
    config = public_config(env)
    config['package_version'] = time.strftime('%Y%m%d%H%M%S')  # lets an installed copy know when a newer setup arrives
    files = collect(mobile, whisper)
    for extra, target in ((HERE / 'setup_host.py', 'setup_host.py'), (HERE / 'setup_gui.py', 'setup_gui.py'), (HERE / 'Setup-BosesBantay.cmd', 'Setup-BosesBantay.cmd')):
        if not extra.is_file():
            raise BuildError(f'{extra.name} is missing from the installer folder.')
        files.append((extra, target))
    scan(files, env)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_suffix('.partial')
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as package:
        for source, target in files:
            package.write(source, target)
        package.writestr('public-config.json', json.dumps(config, indent=2) + '\n')
        package.writestr('README.txt', README)
    temporary.replace(out)
    return out, len(files) + 2


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build the Boses Bantay host setup package.')
    parser.add_argument('--mobile', type=Path, default=MOBILE)
    parser.add_argument('--whisper', type=Path)
    parser.add_argument('--env', type=Path, dest='env_file')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args(argv)
    try:
        out, count = build(args.mobile, args.whisper, args.env_file, args.out)
    except BuildError as error:
        print(f'Build stopped: {error}', file=sys.stderr)
        return 1
    print(f'Built {out} ({count} files, {out.stat().st_size // 1024} KB).')
    print('Share this zip with the computer you want to approve; it contains no private keys.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
