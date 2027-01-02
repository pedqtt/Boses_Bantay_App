"""Boses Bantay host computer setup (Phase 4). Windows 10/11, standard library only.

Turns a fresh computer into an approved Boses Bantay host:

  1. installs the tools (Python is already present if you are reading this):
     Ollama and Ngrok, using winget (FFmpeg is not needed: the speech library
     brings its own audio decoder)
  2. copies the Services App and the Whisper worker into the install folder
  3. creates their Python environments and installs the requirements
  4. writes the local settings file (.env) with the PUBLIC Supabase settings
     and a freshly generated local key; no administrator secrets are used
  5. puts the AI models in ONE fixed folder inside the install (models\\ollama and
     models\\huggingface): models already there are kept, models found elsewhere on
     this computer are copied (no download), and only what is missing is downloaded
  6. creates a desktop shortcut and asks for the one-time enrollment code

The install is self-contained: it runs its own Ollama on its own port (11435) using
its own models folder, so it never touches or depends on another Ollama install.

It can be run again at any time: finished steps are skipped, existing settings
(including the generated local key) are never overwritten, and the app's own
data folders (.private, recordings) are never touched.

    python setup_host.py                 # normal run
    python setup_host.py --skip-models   # do everything except the big downloads
    python setup_host.py --skip-enroll   # do not ask for an enrollment code
    python setup_host.py --dry-run       # print what would happen, change nothing

Secrets are never printed. The Ngrok token is NOT needed here: an enrolled
computer receives it from Supabase Vault when it starts.
"""
import argparse
import collections
import hashlib
import http.client
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from base64 import urlsafe_b64decode
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHAT_MODEL = 'gemma4:e4b'
EMBED_MODEL = 'bge-m3'
# What was tested, so every install is the same. Pinned to the versions running on the administrator's computer.
OLLAMA_VERSION = '0.40.26'
MODEL_DIGESTS = {  # what `ollama list` shows as the model's fingerprint
    'gemma4:e4b': 'dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c',
    'bge-m3': '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab',
}
SPEECH_COMMITS = {  # the exact Hugging Face revision of each speech model; large-v3 is the tested one
    'large-v3': 'edaa852ec7e145841d8ffdb056a99866b5f0a478',
    'small': '536b0662742c02347bc0e980a01041f333bce120',
}
OLLAMA_PORT = 11435  # this install's own Ollama (the system-wide one keeps 11434)
OLLAMA_URL = f'http://127.0.0.1:{OLLAMA_PORT}'
WINGET_TOOLS = [  # (label, winget id, how to find it afterwards)
    ('Ollama (runs the AI models)', 'Ollama.Ollama', 'ollama'),
    ('Ngrok (the shared public address)', 'Ngrok.Ngrok', 'ngrok'),
]
SHORTCUT_NAME = 'Boses Bantay Services.lnk'
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # no flashing console windows when run from the window
MAX_ROOT = 70  # longest install folder path that stays inside Windows' 260-character limit
STEPS = ['Check this computer', 'Install tools', 'Copy the app', 'Python and settings', 'AI models', 'Desktop shortcut']


class SetupError(RuntimeError):
    """A readable problem for the person running setup (never contains secrets)."""


# ----------------------------------------------------------------- settings
def read_public_config(package_dir=HERE):
    """The public Supabase address and anon (publishable) key shipped with the package."""
    path = Path(package_dir) / 'public-config.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise SetupError('public-config.json is missing or unreadable. Download the setup package again.') from None
    return validate_public_config(data)


def _jwt_role(token):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return json.loads(urlsafe_b64decode(payload)).get('role')
    except Exception:
        return None


def validate_public_config(data):
    url = str((data or {}).get('supabase_url') or '').strip().rstrip('/')
    key = str((data or {}).get('supabase_anon_key') or '').strip()
    if not re.fullmatch(r'https://[a-z0-9-]+\.supabase\.co', url):
        raise SetupError('The Supabase address in public-config.json is not valid.')
    if key.startswith('sb_secret_') or _jwt_role(key) == 'service_role':
        raise SetupError('public-config.json contains a SERVER key. Only the public (anon) key may be shipped. Rebuild the package.')
    if not (key.startswith('sb_publishable_') or _jwt_role(key) == 'anon'):
        raise SetupError('The Supabase public key in public-config.json is not a public (anon) key.')
    return {'supabase_url': url, 'supabase_anon_key': key}


def model_dirs(root):
    """The fixed model folders of this install (the same on every computer)."""
    base = Path(root) / 'models'
    return {'ollama': base / 'ollama', 'hf': base / 'huggingface'}


def whisper_choice(has_nvidia_gpu):
    """Speech model settings. A GPU keeps the best model; CPU-only computers use a lighter one."""
    if has_nvidia_gpu:
        return {'WHISPER_MODEL': 'large-v3', 'WHISPER_DEVICE': 'cuda', 'WHISPER_COMPUTE_TYPE': 'int8_float16'}
    return {'WHISPER_MODEL': 'small', 'WHISPER_DEVICE': 'cpu', 'WHISPER_COMPUTE_TYPE': 'int8'}


def build_settings(public, root, gpu, local_key=None, speech_model=None):
    """Everything the shared .env needs on a host computer. Server keys are deliberately absent."""
    root = Path(root)
    whisper_dir = root / 'whisper-server'
    key = local_key or secrets.token_urlsafe(32)
    values = {
        'BB_SUPABASE_URL': public['supabase_url'],
        'BB_SUPABASE_ANON_KEY': public['supabase_anon_key'],
        'BB_GATEWAY_MODE': 'stateless',
        'BB_MOBILE_API_KEY': key,           # local key between the gateway and its Whisper worker
        'BB_VOICE_UPSTREAM_API_KEY': key,
        'BB_OLLAMA_HOST': OLLAMA_URL,
        'BB_OLLAMA_MODELS': model_dirs(root)['ollama'].as_posix(),
        'BB_HF_HOME': model_dirs(root)['hf'].as_posix(),
        'BB_WHISPER_SERVICE_DIR': whisper_dir.as_posix(),
        'BB_WHISPER_PYTHON': (whisper_dir / 'venv' / 'Scripts' / 'python.exe').as_posix(),
        'BB_VOICE_UPSTREAM_URL': 'http://127.0.0.1:8000',
    }
    values.update(whisper_choice(gpu))
    if speech_model:
        values['WHISPER_MODEL'] = speech_model
    return values


def parse_env(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, _, value = line.partition('=')
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def merge_env_text(existing_text, wanted):
    """Add missing settings to an .env file; keep every existing line (and value) as it is."""
    have = parse_env(existing_text or '')
    additions = [f'{name}={value}' for name, value in wanted.items() if not have.get(name)]
    if not additions:
        return existing_text or ''
    text = existing_text or '# Boses Bantay host settings (created by setup). Do not share this file.\n'
    if text and not text.endswith('\n'):
        text += '\n'
    return text + '\n'.join(additions) + '\n'


# ------------------------------------------------------------------ package
COPY_TREES = [  # (folder inside the package, folder under the install root)
    ('app/boses-bantay-mobile', 'boses-bantay-mobile'),
    ('app/whisper-server', 'whisper-server'),
]
KEEP = {'.venv', 'venv', '.private', 'recordings', 'transcripts', '__pycache__'}


def copy_package(package_dir, root, say=print):
    count = 0
    for source_name, target_name in COPY_TREES:
        source, target = Path(package_dir) / source_name, Path(root) / target_name
        if not source.is_dir():
            raise SetupError(f'The package is incomplete (missing {source_name}). Download it again.')
        for path in source.rglob('*'):
            relative = path.relative_to(source)
            if KEEP.intersection(relative.parts) or not path.is_file():
                continue
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            count += 1
    say(f'   copied {count} files')
    return count


# ------------------------------------------------------------------- runner
PACKAGE_COUNT = {'rag-bot': 2, 'bot-v2': 45, 'whisper-server': 42, 'whisper-server-cpu': 39}  # measured; only drives the progress bar
UNITS = {'KB': 1, 'MB': 1024, 'GB': 1024 ** 2}


def winget_fraction(line):
    """How far one tool install is, from a line winget printed (None when the line says nothing)."""
    size = re.search(r'([\d.]+)\s*([KMG]B)\s*/\s*([\d.]+)\s*([KMG]B)', line)
    if size:
        done = float(size[1]) * UNITS[size[2]]
        total = float(size[3]) * UNITS[size[4]]
        return 0.8 * min(done / total, 1) if total else None
    percent = re.search(r'(\d{1,3})\s*%', line)
    if percent:
        return 0.8 * min(int(percent[1]) / 100, 1)
    if 'Starting package install' in line:
        return 0.85
    return 1.0 if 'Successfully installed' in line else None


def explain(lines):
    """What to do about a failure, worked out from what the failing program printed."""
    text = '\n'.join(lines).lower()
    for words, advice in (
            (('no space left', 'not enough space', 'errno 28', '0x80070070'),
             'The disk is full. Free some space, then try again.'),
            (('access is denied', 'winerror 5', 'winerror 32', 'permission denied', 'being used by another process'),
             'A file is in use or blocked. Close Boses Bantay Services (or restart the computer), then try again.'),
            (('getaddrinfo', 'timed out', 'connectionerror', 'connection broken', 'connection reset', 'failed to establish',
              'max retries', 'temporary failure', '0x80072ee', 'could not resolve', 'network'),
             'The internet connection failed. Check it, then try again.'),
            (('certificate_verify_failed', 'ssl'),
             'A secure connection failed. Check the date and time, and any proxy or antivirus, then try again.'),
            (('0x800704c7', 'cancelled by the user', 'canceled by the user'),
             'Windows permission was declined. Try again and select Yes.'),
    ):
        if any(word in text for word in words):
            return advice
    return 'Open the log folder for details, then try again.'


class Runner:
    """Runs commands. With detail= set (the window), output is streamed line by line to it
    instead of going to a console, and cancel (a threading.Event) stops the current command."""

    def __init__(self, dry_run=False, log_path=None, say=print, detail=None, cancel=None, progress=None):
        self.dry_run, self.say, self.log_path = dry_run, say, log_path
        self.detail, self.cancel, self.process = detail, cancel, None
        self.progress = progress or (lambda fraction: None)  # 0..1 within the current step
        self.recent = collections.deque(maxlen=40)  # the last lines, to explain a failure

    def log(self, text):
        if self.log_path:
            try:
                with open(self.log_path, 'a', encoding='utf-8') as out:
                    out.write(text + '\n')
            except OSError:
                pass

    def check_cancelled(self):
        if self.cancel is not None and self.cancel.is_set():
            raise SetupError('Setup was cancelled.')

    def pause(self, seconds):
        if self.cancel is not None:
            self.cancel.wait(seconds)
        else:
            time.sleep(seconds)
        self.check_cancelled()

    def run(self, command, check=True, capture=False, timeout=None, env=None, attempts=1, watch=None):
        """attempts > 1 retries a failed command; watch(line) sees each output line."""
        self.check_cancelled()
        shown = ' '.join(str(part) for part in command)
        self.log('$ ' + shown)
        if self.dry_run:
            self.say('   [dry run] ' + shown)
            return subprocess.CompletedProcess(command, 0, '', '')
        args = [str(part) for part in command]
        for attempt in range(1, attempts + 1):
            self.recent.clear()
            if self.detail is not None and not capture:
                result = self._stream(args, env, watch)
            else:
                result = subprocess.run(args, capture_output=capture, text=True, timeout=timeout, env=env,
                                        creationflags=NOWIN if self.detail is not None else 0)
                if capture:
                    self.log((result.stdout or '') + (result.stderr or ''))
            if result.returncode == 0 or attempt == attempts:
                break
            self.say(f'   that did not work; trying again ({attempt + 1} of {attempts})...')
            self.pause(5 * attempt)
        if check and result.returncode != 0:
            raise SetupError(f'{Path(str(command[0])).stem} failed (code {result.returncode}). {explain(self.recent)}')
        return result

    def _stream(self, args, env, watch=None):
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   text=True, encoding='utf-8', errors='replace', env=env, creationflags=NOWIN)
        self.process = process
        if self.cancel is not None:  # a quiet program must still be cancellable
            threading.Thread(target=self._stop_when_cancelled, args=(process,), daemon=True).start()
        try:
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    self.log(line)
                    self.recent.append(line)
                    self.detail(line)
                    if watch:
                        watch(line)
            process.wait()
        finally:
            process.stdout.close()
            self.process = None
        self.check_cancelled()
        return subprocess.CompletedProcess(args, process.returncode, '', '')

    def _stop_when_cancelled(self, process):
        while process.poll() is None:
            if self.cancel.wait(0.2):
                if os.name == 'nt':  # the whole tree: winget and pip start helpers of their own
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True,
                                   creationflags=NOWIN)
                if process.poll() is None:
                    process.kill()
                return


def find_tool(name):
    """A tool on PATH or in the usual per-user install folders (PATH is stale right after winget)."""
    if name == 'ngrok' and os.path.lexists(ngrok_store()):  # an app alias, which is_file() can miss
        return str(ngrok_store())
    found = shutil.which(name)
    if found:
        return found
    local = Path(os.environ.get('LOCALAPPDATA', ''))
    candidates = {
        'ollama': [local / 'Programs/Ollama/ollama.exe'],
        'ngrok': [local / 'Microsoft/WinGet/Links/ngrok.exe', local / 'Programs/ngrok/ngrok.exe'],
    }.get(name, [])
    if name == 'ngrok':  # winget's own folder, when no link was made and PATH is not refreshed yet
        candidates += sorted((local / 'Microsoft/WinGet/Packages').glob('Ngrok.Ngrok_*/ngrok.exe'))
    return next((str(path) for path in candidates if path.is_file()), None)


def ngrok_installed():
    """Ngrok from winget may be a Store (MSIX) package that is not on PATH."""
    if find_tool('ngrok'):
        return True
    try:
        result = subprocess.run(['powershell', '-NoProfile', '-Command', "(Get-AppxPackage -Name 'ngrok.ngrok') -ne $null"],
                                capture_output=True, text=True, timeout=30, creationflags=NOWIN)
        return 'True' in (result.stdout or '')
    except Exception:
        return False


def has_nvidia_gpu(runner):
    exe = shutil.which('nvidia-smi')
    if not exe:
        return False
    try:
        result = subprocess.run([exe, '-L'], capture_output=True, text=True, timeout=15, creationflags=NOWIN)
        return result.returncode == 0 and 'GPU' in (result.stdout or '')
    except Exception:
        return False


def ollama_up(url='http://127.0.0.1:11434', timeout=3):
    try:
        with urllib.request.urlopen(url + '/api/tags', timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


# ------------------------------------------------------------------- ngrok
# The ordinary winget package lags behind, and Windows Security can flag a downloaded ngrok.exe.
# The Microsoft Store version is what ngrok recommends on Windows, and it updates itself.
NGROK_NEEDED = (3, 20)  # the shared address needs --url and --pooling-enabled
NGROK_STORE_ID = '9MVS1J51GMK6'


def ngrok_store():
    """The command the Microsoft Store version adds."""
    return Path(os.environ.get('LOCALAPPDATA', '')) / 'Microsoft/WindowsApps/ngrok.exe'


def ngrok_version(exe):
    try:
        said = subprocess.run([str(exe), 'version'], capture_output=True, text=True, timeout=30,
                              creationflags=NOWIN).stdout or ''
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'(\d+)\.(\d+)\.(\d+)', said)
    return tuple(int(part) for part in found.groups()) if found else None


def ngrok_ready():
    """An agent new enough for the shared address is already here."""
    exe = find_tool('ngrok')
    return bool(exe) and (ngrok_version(exe) or (0,)) >= NGROK_NEEDED


def install_ngrok(runner):
    """Install the Microsoft Store version, after removing the old winget one that hides it."""
    # winget treats the old package as "already installed" and then never fetches the Store one
    runner.run(['winget', 'uninstall', '-e', '--id', 'Ngrok.Ngrok', '--silent', '--disable-interactivity'], check=False)
    for attempt in (1, 2, 3):
        runner.say('   installing Ngrok from the Microsoft Store...' if attempt == 1 else
                   f'   trying Ngrok again ({attempt} of 3)...')
        runner.run(['winget', 'install', '--id', NGROK_STORE_ID, '-s', 'msstore', '--silent', '--disable-interactivity',
                    '--accept-package-agreements', '--accept-source-agreements'], check=False)
        if runner.dry_run or ngrok_ready():
            return
        if attempt < 3:
            runner.pause(5 * attempt)
    raise SetupError('Ngrok could not be installed from the Microsoft Store. Open the Microsoft Store, '
                     'search for ngrok, install it, then run setup again.')


# ---------------------------------------------------------------- safety checks
def venv_folders(root):
    return ((rag_bot_dir(root), '.venv'), (rag_bot_dir(root).parent / 'bot-v2', '.venv'), (Path(root) / 'whisper-server', 'venv'))


def lock_setup(root):
    """Only one setup may work on a folder at a time. Returns the open lock file."""
    handle = open(Path(root) / '.private' / 'setup.lock', 'a')
    if os.name == 'nt':
        import msvcrt
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            raise SetupError('Setup is already running on this computer. Close the other window first.') from None
    return handle


def internet_up(url='https://pypi.org/simple/pip/', attempts=3):
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=15) as response:
                return response.status == 200
        except Exception:
            if attempt < attempts - 1:
                time.sleep(3)
    return False


def preflight(root, skip_tools=False):
    """Fail now, with a clear reason, rather than half way through."""
    try:
        probe = Path(root) / '.private' / 'write-test'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink()
    except OSError:
        raise SetupError(f'Setup cannot write to {root}. Choose another install folder.') from None
    fresh = not all((folder / name / 'Scripts' / 'python.exe').is_file() for folder, name in venv_folders(root))
    missing = not skip_tools and not (find_tool('ollama') and ngrok_ready())
    if (fresh or missing) and free_gb(root) < 2:
        raise SetupError('The install drive has less than 2 GB free. Free some space, then try again.')
    if (fresh or missing) and not internet_up():
        raise SetupError('No internet connection. Connect to the internet, then try again.')


# -------------------------------------------------------------------- steps
OLLAMA_DOWNLOAD = f'https://github.com/ollama/ollama/releases/download/v{OLLAMA_VERSION}/OllamaSetup.exe'  # the publisher's own installer, per user


def download_ollama(runner):
    """Ollama without winget: fetch the official installer and run it quietly (no administrator needed)."""
    runner.say('   downloading Ollama from ollama.com (large, please wait)...')
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        target = Path(folder) / 'OllamaSetup.exe'
        try:
            with urllib.request.urlopen(OLLAMA_DOWNLOAD, timeout=60) as response, open(target, 'wb') as out:
                for chunk in iter(lambda: response.read(1 << 20), b''):
                    runner.check_cancelled()
                    out.write(chunk)
        except (OSError, http.client.HTTPException) as error:
            runner.log(repr(error))
            raise SetupError(f'Ollama could not be downloaded. {explain([str(error)])}') from None
        runner.say('   installing Ollama...')
        result = runner.run([target, '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'], check=False)
        runner.log(f'OllamaSetup ended with code {result.returncode}')


def install_tools(runner):
    winget = bool(shutil.which('winget')) or runner.dry_run
    present = lambda tool: ngrok_ready() if tool == 'ngrok' else bool(find_tool(tool))
    for index, (label, winget_id, tool) in enumerate(WINGET_TOOLS):
        runner.progress(index / len(WINGET_TOOLS))
        if present(tool):
            runner.say(f'   {label}: already installed')
            continue
        if tool == 'ngrok':  # missing or outdated; only the shared address needs it, so finish the rest
            try:
                if not winget:
                    raise SetupError('Ngrok was not installed. Get it from the Microsoft Store (search for ngrok).')
                install_ngrok(runner)
            except SetupError as error:
                runner.check_cancelled()
                runner.say(f'   WARNING: {error}')
            continue

        def watch(line, index=index):
            fraction = winget_fraction(line)
            if fraction is not None:
                runner.progress((index + fraction) / len(WINGET_TOOLS))

        for attempt in (1, 2) if winget else ():
            runner.say(f'   installing {label}...' if attempt == 1 else f'   trying {label} again...')
            pin = ['--version', OLLAMA_VERSION] if tool == 'ollama' else []
            result = runner.run(['winget', 'install', '-e', '--id', winget_id, *pin, '--silent', '--disable-interactivity',
                                 '--accept-package-agreements', '--accept-source-agreements'], check=False, watch=watch)
            if runner.dry_run or present(tool):
                break
            runner.log(f'{winget_id}: winget ended with code {result.returncode & 0xffffffff:#010x}; '
                       f'{tool} was not found afterwards')
            runner.pause(5)
        if not runner.dry_run and not present(tool):
            download_ollama(runner)
            if not present(tool):
                raise SetupError(f'{label} could not be installed. {explain(runner.recent)}')
    runner.progress(1)


def venv_works(python):
    """False for a half-made environment (for example, setup was closed while creating it)."""
    if not python.is_file():
        return False
    try:
        return subprocess.run([str(python), '-m', 'pip', '--version'], capture_output=True, timeout=60,
                              creationflags=NOWIN).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def make_environments(runner, root, gpu):
    shares = (0.05, 0.2, 0.75) if gpu else (0.1, 0.4, 0.5)  # the GPU speech libraries are by far the larger download
    for (folder, venv_name), start, share in zip(venv_folders(root), (0, shares[0], shares[0] + shares[1]), shares):
        python = folder / venv_name / 'Scripts' / 'python.exe'
        if not venv_works(python):
            runner.say(f'   creating the {folder.name} Python environment...')
            runner.run([sys.executable, '-m', 'venv', '--clear', folder / venv_name])
        requirements = folder / 'requirements.txt'
        count = PACKAGE_COUNT.get(folder.name, 50)
        if not gpu and folder.name == 'whisper-server' and requirements.is_file():
            # CPU-only computers do not need the large NVIDIA GPU libraries.
            lines = [line for line in requirements.read_text(encoding='utf-8').splitlines()
                     if not line.strip().lower().startswith('nvidia-')]
            requirements = folder / 'requirements-cpu.txt'
            requirements.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            count = PACKAGE_COUNT['whisper-server-cpu']
        seen = [0]

        def watch(line, start=start, share=share, count=count):
            if line.startswith(('Collecting ', 'Requirement already satisfied')):
                seen[0] += 1
                runner.progress(start + share * 0.85 * min(seen[0] / count, 1))
            elif line.startswith('Installing collected packages'):
                runner.progress(start + share * 0.9)

        runner.progress(start)
        runner.say(f'   installing {folder.name} requirements (a few minutes)...')
        # faster-whisper passes an option that PyAV 17 and later no longer accept, so every transcription failed
        extra = ['av>=11,<17'] if folder.name == 'whisper-server' else []
        lock = HERE / 'locks' / f'{folder.name}.txt'  # every package at the tested version, not only the ones named above
        pinned = ['-c', lock] if lock.is_file() else []
        runner.run([python, '-m', 'pip', 'install', '--disable-pip-version-check', '--retries', '5', '--timeout', '60',
                    '-r', requirements, *pinned, *extra], attempts=3, watch=watch)
        if folder.name == 'bot-v2' and requirements.is_file():  # tells bot-v2/start.py that its packages are in place
            (folder / venv_name / 'installed.sha256').write_text(hashlib.sha256(requirements.read_bytes().replace(b'\r\n', b'\n')).hexdigest(), encoding='ascii')
    runner.progress(1)


def write_settings(runner, root, public, gpu, speech_model=None):
    env_path = Path(root) / '.env'
    existing = env_path.read_text(encoding='utf-8-sig') if env_path.is_file() else ''
    merged = merge_env_text(existing, build_settings(public, root, gpu, speech_model=speech_model))
    if speech_model:
        merged = re.sub(r'(?m)^WHISPER_MODEL=.*$', lambda _: f'WHISPER_MODEL={speech_model}', merged)
    if runner.dry_run:
        runner.say('   [dry run] would write ' + str(env_path))
        return env_path
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text(merged, encoding='utf-8')
    if os.name == 'nt':  # only this Windows user (and administrators) can read the local key
        user = os.environ.get('USERNAME', '')
        if user:
            subprocess.run(['icacls', str(env_path), '/inheritance:r', '/grant:r', f'{user}:(F)'],
                           capture_output=True, text=True)
    return env_path


# ------------------------------------------------------------------- models
def required_ollama_models():
    return [CHAT_MODEL, EMBED_MODEL]


def chosen_models(root):
    """The speech model saved in this install's settings ({} before setup wrote it)."""
    try:
        values = parse_env((Path(root) / '.env').read_text(encoding='utf-8-sig'))
    except OSError:
        return {}
    return {key: values[name] for key, name in (('speech', 'WHISPER_MODEL'),) if values.get(name)}


def ollama_manifest(models_dir, name):
    repo, _, tag = name.partition(':')
    return Path(models_dir) / 'manifests' / 'registry.ollama.ai' / 'library' / repo / (tag or 'latest')


def ollama_blob(models_dir, digest):
    return Path(models_dir) / 'blobs' / digest.replace(':', '-')


def ollama_digests(manifest):
    data = json.loads(Path(manifest).read_text(encoding='utf-8'))
    digests = [layer['digest'] for layer in data.get('layers', []) if layer.get('digest')]
    if (data.get('config') or {}).get('digest'):
        digests.append(data['config']['digest'])
    return digests


def ollama_model_complete(models_dir, name):
    """The manifest exists and every file it lists is present (sizes are verified by `ollama pull`)."""
    manifest = ollama_manifest(models_dir, name)
    try:
        return manifest.is_file() and all(ollama_blob(models_dir, d).is_file() for d in ollama_digests(manifest))
    except (OSError, ValueError, KeyError):
        return False


def copy_ollama_model(source, destination, name):
    """Copy one model (manifest + blobs) from another Ollama models folder. Only missing files are copied."""
    manifest = ollama_manifest(source, name)
    for digest in ollama_digests(manifest):
        target = ollama_blob(destination, digest)
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ollama_blob(source, digest), target)
    target_manifest = ollama_manifest(destination, name)
    target_manifest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(manifest, target_manifest)  # last, so a half-copied model is never listed


def ollama_source_dirs(root):
    candidates = [os.environ.get('OLLAMA_MODELS'), Path.home() / '.ollama' / 'models']
    own = model_dirs(root)['ollama'].resolve()
    found = []
    for candidate in candidates:
        if candidate and Path(candidate).is_dir() and Path(candidate).resolve() != own:
            found.append(Path(candidate))
    return found


def whisper_repo_name(size):
    return f'models--Systran--faster-whisper-{size}'


def whisper_model_present(hf_home, size):
    snapshots = Path(hf_home) / 'hub' / whisper_repo_name(size) / 'snapshots'
    return snapshots.is_dir() and any((snap / 'model.bin').is_file() for snap in snapshots.iterdir() if snap.is_dir())


def whisper_source_dirs(root):
    candidates = []
    for variable, sub in (('HF_HUB_CACHE', ''), ('HF_HOME', 'hub')):
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable]) / sub)
    candidates.append(Path.home() / '.cache' / 'huggingface' / 'hub')
    own = (model_dirs(root)['hf'] / 'hub').resolve()
    return [c for c in candidates if c.is_dir() and c.resolve() != own]


def copy_whisper_model(source_hub, hf_home, size):
    """Copy a cached speech model (snapshot files, symlinks resolved) into this install's cache."""
    name = whisper_repo_name(size)
    source = Path(source_hub) / name
    destination = Path(hf_home) / 'hub' / name
    for relative in ('refs', 'snapshots'):
        if not (source / relative).is_dir():
            return False
        shutil.copytree(source / relative, destination / relative, symlinks=False, dirs_exist_ok=True)
    return True


def model_status(root, gpu):
    """Where each required model stands in this install: present or missing."""
    dirs, size = model_dirs(root), whisper_choice(gpu)['WHISPER_MODEL']
    status = {name: ollama_model_complete(dirs['ollama'], name) for name in required_ollama_models()}
    status[f'speech model "{size}"'] = whisper_model_present(dirs['hf'], size)
    return status


def ollama_env(root):
    env = dict(os.environ)
    env['OLLAMA_HOST'] = f'127.0.0.1:{OLLAMA_PORT}'
    env['OLLAMA_MODELS'] = str(model_dirs(root)['ollama'])
    return env


# ------------------------------------------------------------- speech model
# The speech library cannot continue a half-finished file, so setup downloads it itself:
# several connections at once, each continuing from what is already on disk.
HF = 'https://huggingface.co'
SPEECH_FILES = ('config.json', 'preprocessor_config.json', 'model.bin', 'tokenizer.json', 'vocabulary.')
CONNECTIONS, SPLIT_ABOVE, TRIES = 4, 64 * 1024 ** 2, 6


def speech_files(size):
    """(repository, commit, [(name, bytes, sha256 or None)]) for one speech model."""
    repo = f'Systran/faster-whisper-{size}'
    commit = SPEECH_COMMITS.get(size)
    where = f'{repo}/revision/{commit}' if commit else repo
    with urllib.request.urlopen(f'{HF}/api/models/{where}?blobs=true', timeout=60) as response:
        data = json.load(response)
    files = [(item['rfilename'], item['size'], (item.get('lfs') or {}).get('sha256'))
             for item in data['siblings'] if item['rfilename'].startswith(SPEECH_FILES)]
    if not any(name == 'model.bin' for name, _, _ in files):
        raise ValueError('the speech model listing has no model.bin')
    return repo, data['sha'], files


def on_disk(path):
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


def fetch_range(url, part, first, last, stop):
    """Fill part with bytes first..last, continuing and retrying; gives up only when nothing arrives."""
    want, failures = last - first + 1, 0
    while not stop.is_set():
        have = on_disk(part)
        if have > want:  # left over from being joined together
            os.truncate(part, want)
            have = want
        if have == want:
            return
        try:
            request = urllib.request.Request(url, headers={'Range': f'bytes={first + have}-{last}'})
            with urllib.request.urlopen(request, timeout=60) as response, open(part, 'ab') as out:
                if response.status != 206:
                    raise OSError('network: the server did not continue the download')
                while not stop.is_set():
                    chunk = response.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
        except (OSError, http.client.HTTPException) as error:
            if getattr(error, 'errno', None) == 28:
                raise
        if on_disk(part) > have:
            failures = 0
        else:
            failures += 1
            if failures >= TRIES:
                raise OSError('network: the download stopped receiving data')
            stop.wait(min(30, 3 * failures))


def fetch_file(runner, url, target, size, sha256, arrived):
    """Download one file in pieces that survive a closed setup; arrived(bytes) reports progress."""
    if on_disk(target) == size:
        arrived(size)
        return
    count = CONNECTIONS if size > SPLIT_ABOVE else 1
    step = -(-size // count)
    ranges = [(i * step, min(size, (i + 1) * step) - 1) for i in range(count)]
    parts = [target.with_name(f'{target.name}.part{i}') for i in range(count)]
    stop, errors = threading.Event(), []

    def work(part, first, last):
        try:
            fetch_range(url, part, first, last, stop)
        except Exception as error:
            errors.append(error)
            stop.set()

    threads = [threading.Thread(target=work, args=(part, *bounds), daemon=True) for part, bounds in zip(parts, ranges)]
    for thread in threads:
        thread.start()
    try:
        while any(thread.is_alive() for thread in threads):
            runner.check_cancelled()
            arrived(sum(on_disk(part) for part in parts))
            next(t for t in threads if t.is_alive()).join(0.5) if any(t.is_alive() for t in threads) else None
    finally:
        stop.set()
        for thread in threads:
            thread.join(70)
    if errors:
        raise errors[0]
    with open(parts[0], 'r+b') as whole:
        whole.truncate(ranges[0][1] + 1)
        whole.seek(0, 2)
        for part in parts[1:]:
            with open(part, 'rb') as piece:
                shutil.copyfileobj(piece, whole, 1 << 20)
            part.unlink()
    digest = hashlib.sha256()
    if sha256:
        with open(parts[0], 'rb') as whole:
            for chunk in iter(lambda: whole.read(1 << 20), b''):
                digest.update(chunk)
    if on_disk(parts[0]) != size or (sha256 and digest.hexdigest() != sha256):
        parts[0].unlink()
        raise OSError('network: the downloaded file was damaged and has been removed')
    parts[0].replace(target)
    arrived(size)


def download_speech_model(runner, hf_home, size, progress=lambda fraction: None):
    folder = Path(hf_home) / 'hub' / whisper_repo_name(size)
    try:
        repo, commit, files = speech_files(size)
        snapshot = folder / 'snapshots' / commit
        snapshot.mkdir(parents=True, exist_ok=True)
        total = sum(length for _, length, _ in files)
        before, began, first, said = 0, time.monotonic(), None, [0.0]

        def arrived(bytes_of_file):
            nonlocal first
            done, now = before + bytes_of_file, time.monotonic()
            first = done if first is None else first
            progress(done / total)
            if now - said[0] < (1 if runner.detail else 15) and done < total:
                return
            said[0] = now
            text = f'speech model: {done / 1e9:.2f} of {total / 1e9:.2f} GB'
            if now - began > 3 and done > first:
                speed = (done - first) / (now - began)
                text += f'  |  {speed / 1e6:.1f} MB/s  |  about {int((total - done) / speed / 60) + 1} min left'
            (runner.detail or runner.say)('   ' + text)

        for name, length, sha256 in files:
            fetch_file(runner, f'{HF}/{repo}/resolve/{commit}/{name}', snapshot / name, length, sha256, arrived)
            before += length
        (folder / 'refs').mkdir(parents=True, exist_ok=True)
        (folder / 'refs' / 'main').write_text(commit, encoding='ascii')
    except (OSError, ValueError, KeyError) as error:
        runner.log(repr(error))
        raise SetupError(f'The speech model did not finish downloading. {explain([str(error)])} '
                         'Running setup again continues where it stopped.') from None


def ensure_models(runner, root, gpu):
    """Make sure every model is in this install's own folders: keep, copy from this computer, or download."""
    dirs, say = model_dirs(root), runner.say
    chosen = chosen_models(root)
    size = chosen.get('speech') or whisper_choice(gpu)['WHISPER_MODEL']

    say('   Voice reports')
    # Speech model
    if whisper_model_present(dirs['hf'], size):
        say(f'   speech model "{size}": already in {dirs["hf"]}')
    else:
        copied = False
        for source in ([] if runner.dry_run else whisper_source_dirs(root)):
            if copy_whisper_model(source, dirs['hf'], size) and whisper_model_present(dirs['hf'], size):
                say(f'   speech model "{size}": copied from {source} (no download)')
                copied = True
                break
        if not copied:
            say(f'   speech model "{size}": downloading (large, please wait)...')
            if runner.dry_run:
                say('   [dry run] would download the speech model')
            else:
                download_speech_model(runner, dirs['hf'], size, lambda fraction: runner.progress(0.5 * fraction))

    # Ollama models
    say('   Resident chatbot')
    names = required_ollama_models()
    for name in names:
        if ollama_model_complete(dirs['ollama'], name):
            say(f'   AI model {name}: already in {dirs["ollama"]}')
            continue
        for source in ([] if runner.dry_run else ollama_source_dirs(root)):
            if ollama_model_complete(source, name):
                copy_ollama_model(source, dirs['ollama'], name)
                say(f'   AI model {name}: copied from {source} (no download)')
                break
    env = ollama_env(root)
    ollama = find_tool('ollama') or 'ollama'
    server = None
    try:
        if not runner.dry_run:
            dirs['ollama'].mkdir(parents=True, exist_ok=True)
            if not ollama_up(OLLAMA_URL):
                say('   starting this install\'s own Ollama...')
                server = subprocess.Popen([ollama, 'serve'], env=env, creationflags=NOWIN)
                for _ in range(40):
                    if ollama_up(OLLAMA_URL):
                        break
                    time.sleep(1)
                else:
                    raise SetupError('Ollama did not start. Run setup again; if it keeps failing, restart the computer first.')
        for index, name in enumerate(names):
            def watch(line, index=index):
                percent = re.search(r'(\d{1,3})%', line)
                if percent:
                    runner.progress(0.5 + 0.5 * (index + min(int(percent[1]), 100) / 100) / len(names))

            # Finishes instantly when the model is complete; downloads only what is missing.
            runner.run([ollama, 'pull', name], env=env, attempts=4, watch=watch)
        if not runner.dry_run:
            check_model_fingerprints(runner, names)
    finally:
        if server is not None:
            server.terminate()


def check_model_fingerprints(runner, names):
    """Tell the person when a model is not the exact build that was tested (Ollama can change what a name points to)."""
    try:
        with urllib.request.urlopen(OLLAMA_URL + '/api/tags', timeout=30) as response:
            listed = {item['name'].removesuffix(':latest'): item.get('digest', '') for item in json.load(response)['models']}
    except (OSError, ValueError, KeyError):
        runner.say('   WARNING: could not check the AI models against the tested versions.')
        return
    for name in names:
        wanted = MODEL_DIGESTS.get(name)
        if wanted and listed.get(name.removesuffix(':latest')) != wanted:
            runner.say(f'   WARNING: {name} is not the build that was tested with Boses Bantay. Answers may differ from the other computers.')
            runner.log(f'{name}: fingerprint {listed.get(name.removesuffix(":latest"), "missing")[:12]} instead of {wanted[:12]}')


def verify_package(folder):
    """Stops setup when a file in the unpacked package is not the one that was built (damaged download)."""
    manifest = Path(folder) / 'MANIFEST.sha256'
    if not manifest.is_file():
        return  # a developer's folder, not a built package
    for line in manifest.read_text(encoding='utf-8').splitlines():
        digest, _, name = line.partition('  ')
        path = Path(folder) / name
        if not name or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SetupError(f'The setup package is damaged ({name} does not match). Download the setup file again.')


def create_shortcut(runner, root):
    """Desktop shortcut that opens the Services App directly (no console window)."""
    folder = rag_bot_dir(root)
    target = folder / '.venv' / 'Scripts' / 'pythonw.exe'
    script = folder / 'open_controls.py'
    quote = lambda value: str(value).replace("'", "''")  # a user name may contain an apostrophe
    command = ('$s=(New-Object -ComObject WScript.Shell).CreateShortcut('
               f"(Join-Path ([Environment]::GetFolderPath('Desktop')) '{SHORTCUT_NAME}'));"
               f"$s.TargetPath='{quote(target)}';$s.Arguments='\"{quote(script)}\"';"
               f"$s.WorkingDirectory='{quote(folder)}';$s.IconLocation='{quote(target)},0';"
               "$s.Description='Boses Bantay Services App';$s.Save()")
    runner.run(['powershell', '-NoProfile', '-Command', command], check=False)


def enroll(runner, root, code, name):
    python = Path(root) / 'boses-bantay-mobile' / 'services' / 'chatbot' / 'rag-bot' / '.venv' / 'Scripts' / 'python.exe'
    agent = python.parent.parent.parent / 'node_agent.py'
    env = dict(os.environ)
    env['BOSES_BANTAY_ENV_FILE'] = str(Path(root) / '.env')
    result = runner.run([python, agent, 'enroll', code, '--name', name], check=False, env=env, capture=True)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or '').strip().splitlines()
        raise SetupError(message[-1] if message else 'Enrollment failed.')


MARKER_NAME = 'install-complete.json'
DETACHED_PROCESS = 0x00000008


def rag_bot_dir(root):
    return Path(root) / 'boses-bantay-mobile' / 'services' / 'chatbot' / 'rag-bot'


def package_version(package=HERE):
    """Which build of the setup package this is ('' when unknown)."""
    try:
        data = json.loads((Path(package) / 'public-config.json').read_text(encoding='utf-8-sig'))
        return str(data.get('package_version') or '')
    except (OSError, ValueError, AttributeError):
        return ''


def marker_path(root):
    return Path(root) / '.private' / MARKER_NAME


def write_marker(root, version):
    path = marker_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'package_version': version, 'installed_at': time.strftime('%Y-%m-%d %H:%M:%S')}), encoding='utf-8')


def installed_version(root):
    """The package version recorded when setup last finished, or None if setup never finished here."""
    try:
        return str(json.loads(marker_path(root).read_text(encoding='utf-8')).get('package_version') or '')
    except (OSError, ValueError, AttributeError):
        return None


def is_installed(root):
    return marker_path(root).is_file() and (rag_bot_dir(root) / '.venv' / 'Scripts' / 'python.exe').is_file()


def app_python(root):
    """pythonw (no console window) from the app's own environment, else its python.exe."""
    scripts = rag_bot_dir(root) / '.venv' / 'Scripts'
    return scripts / 'pythonw.exe' if (scripts / 'pythonw.exe').is_file() else scripts / 'python.exe'


def quit_running_app():
    """An app left in the background still runs the old files, so ask it to leave."""
    try:
        with socket.create_connection(('127.0.0.1', 8505), timeout=2) as link:
            link.sendall(b'quit')
            link.recv(16)
        time.sleep(1)
    except OSError:
        pass


def launch_services_app(root):
    quit_running_app()
    """Opens the Boses Bantay Services App (its own window) without tying it to this process."""
    folder = rag_bot_dir(root)
    subprocess.Popen([str(app_python(root)), str(folder / 'open_controls.py')], cwd=str(folder),
                     creationflags=NOWIN | DETACHED_PROCESS, close_fds=True)


def free_gb(path):
    """Free space in GB on the drive that holds path (it need not exist yet)."""
    folder = Path(path)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return shutil.disk_usage(folder).free / 1024 ** 3


def default_root():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'BosesBantay'


def run_setup(root, package=HERE, skip_models=False, skip_tools=False, skip_enroll=False, dry_run=False,
              say=print, detail=None, cancel=None, step=None, enrollment=None, speech_model=None,
              progress=None):
    """The whole setup. Used by the command line and by the window (setup_gui.py).

    step(n)        called as each of the 6 steps begins (n = 1..6), and with 7 when finished
    progress(n, f) how far step n is, f from 0 to 1
    enrollment(error) returns (code, name) to enroll now, or None to skip; called again with the
                   error text if enrolling failed
    Returns 0 on success, 1 on failure (the reason has been said)."""
    root = Path(root)
    log = root / '.private' / 'setup.log'
    current, lock = [1], None
    report = progress or (lambda n, fraction: None)
    runner = Runner(dry_run, log if not dry_run else None, say=say, detail=detail, cancel=cancel,
                    progress=lambda fraction: report(current[0], fraction))

    def mark(n):
        current[0] = n
        if step:
            step(n)

    try:
        if os.name != 'nt' and not dry_run:
            raise SetupError('This setup is for Windows computers.')
        if not dry_run and not (3, 10) <= sys.version_info[:2] <= (3, 12):
            raise SetupError(f'Python {sys.version_info[0]}.{sys.version_info[1]} is not supported; setup needs Python 3.10 to 3.12.')
        if not dry_run and len(str(root)) > MAX_ROOT:  # some Python packages nest very deeply
            raise SetupError('The install folder path is too long for Windows. Choose a shorter one, such as C:\\BosesBantay.')
        public = read_public_config(package)
        verify_package(package)
        if not dry_run:
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                raise SetupError(f'Setup cannot write to {root}. Choose another install folder.') from None
            lock = lock_setup(root)
        say('\nBoses Bantay host setup')
        say(f'Install folder: {root}\n')
        mark(1)
        gpu = has_nvidia_gpu(runner)
        say(f'1/6 Checking this computer ... {"NVIDIA graphics card found (best speech quality)" if gpu else "no NVIDIA graphics card (a lighter speech model will be used)"}')
        if not dry_run:
            preflight(root, skip_tools)
        runner.check_cancelled()
        mark(2)
        say('2/6 Installing tools')
        if not skip_tools:
            install_tools(runner)
        mark(3)
        say('3/6 Copying the app')
        if not dry_run:
            copy_package(package, root, say)
        runner.check_cancelled()
        mark(4)
        say('4/6 Setting up Python and settings')
        write_settings(runner, root, public, gpu, speech_model=speech_model)
        if not dry_run:
            make_environments(runner, root, gpu)
        mark(5)
        say('5/6 Checking the AI models')
        if skip_models:
            say('   skipped (install them in the app: AI models)')
        else:
            ensure_models(runner, root, gpu)
        mark(6)
        say('6/6 Creating the desktop shortcut')
        create_shortcut(runner, root)
        if not skip_enroll and not dry_run and enrollment is not None:
            say('\nLast step: this computer must be approved by a System Administrator.')
            error = None
            while True:
                answer = enrollment(error)
                if not answer:
                    say('Enrollment skipped. Do it later in the app: Setup > This computer.')
                    break
                code, name = answer
                try:
                    enroll(runner, root, code, name)
                    say(f'Enrolled as "{name}".')
                    break
                except SetupError as problem:
                    error = str(problem)
                    say(f'Enrollment did not work: {error}')
        if not dry_run:
            write_marker(root, package_version(package))
        mark(7)
        say('\nDone. Open "Boses Bantay Services" on the desktop, install the models, then press Start all.')
        return 0
    except SetupError as error:
        say(f'\nSetup stopped: {error}')
        say('Fix the problem and run setup again; finished steps are skipped.')
        return 1
    except KeyboardInterrupt:
        say('\nSetup cancelled. Run it again to continue.')
        return 1
    except (OSError, subprocess.SubprocessError) as error:
        runner.log(repr(error))
        say(f'\nSetup stopped: {explain([str(error)])}')
        return 1
    finally:
        if lock:
            lock.close()


def ask_enrollment_in_console(error=None):
    if error:
        print(f'   ({error})')
    print('In the Web Admin go to Services > Computers > Add computer and copy the one-time code.')
    code = input('Enrollment code (press Enter to do this later in the app): ').strip()
    if not code:
        return None
    name = input(f'Name for this computer [{platform.node()}]: ').strip() or platform.node()
    return code, name


def main(argv=None):
    parser = argparse.ArgumentParser(description='Set up this computer as a Boses Bantay host.')
    parser.add_argument('--root', type=Path, default=default_root(), help='install folder')
    parser.add_argument('--package', type=Path, default=HERE, help='folder holding app/ and public-config.json')
    parser.add_argument('--skip-models', action='store_true')
    parser.add_argument('--skip-tools', action='store_true')
    parser.add_argument('--skip-enroll', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--check', action='store_true', help='only report whether the models are in place')
    args = parser.parse_args(argv)
    if args.check:
        gpu = has_nvidia_gpu(None)
        status = model_status(args.root, gpu)
        for name, present in status.items():
            print(f'{"OK     " if present else "MISSING"} {name}')
        print(f'Model folders: {model_dirs(args.root)["ollama"]} and {model_dirs(args.root)["hf"]}')
        return 0 if all(status.values()) else 1
    return run_setup(args.root, args.package, args.skip_models, args.skip_tools, args.skip_enroll, args.dry_run,
                     enrollment=ask_enrollment_in_console)


if __name__ == '__main__':
    sys.exit(main())
