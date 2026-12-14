"""Boses Bantay host computer setup (Phase 4). Windows 10/11, standard library only.

Turns a fresh computer into an approved Boses Bantay host:

  1. installs the tools (Python is already present if you are reading this):
     Ollama, Ngrok and FFmpeg, using winget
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
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from base64 import urlsafe_b64decode
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHAT_MODEL = 'qwen3:4b'
EMBED_MODEL = 'nomic-embed-text'
OLLAMA_PORT = 11435  # this install's own Ollama (the system-wide one keeps 11434)
OLLAMA_URL = f'http://127.0.0.1:{OLLAMA_PORT}'
WINGET_TOOLS = [  # (label, winget id, how to find it afterwards)
    ('Ollama (runs the AI models)', 'Ollama.Ollama', 'ollama'),
    ('Ngrok (the shared public address)', 'Ngrok.Ngrok', 'ngrok'),
    ('FFmpeg (reads voice recordings)', 'Gyan.FFmpeg', 'ffmpeg'),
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


def build_settings(public, root, gpu, local_key=None, chat_model=None, speech_model=None):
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
        'BB_CHAT_MODEL': chat_model or CHAT_MODEL,
        'VOICE_LLM_MODEL': chat_model or CHAT_MODEL,  # reuse the chat model for the report helpers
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
class Runner:
    """Runs commands. With detail= set (the window), output is streamed line by line to it
    instead of going to a console, and cancel (a threading.Event) stops the current command."""

    def __init__(self, dry_run=False, log_path=None, say=print, detail=None, cancel=None):
        self.dry_run, self.say, self.log_path = dry_run, say, log_path
        self.detail, self.cancel, self.process = detail, cancel, None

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

    def run(self, command, check=True, capture=False, timeout=None, env=None):
        self.check_cancelled()
        shown = ' '.join(str(part) for part in command)
        self.log('$ ' + shown)
        if self.dry_run:
            self.say('   [dry run] ' + shown)
            return subprocess.CompletedProcess(command, 0, '', '')
        args = [str(part) for part in command]
        if self.detail is not None and not capture:
            result = self._stream(args, env)
        else:
            result = subprocess.run(args, capture_output=capture, text=True, timeout=timeout, env=env,
                                    creationflags=NOWIN if self.detail is not None else 0)
            if capture:
                self.log((result.stdout or '') + (result.stderr or ''))
        if check and result.returncode != 0:
            raise SetupError(f'A step failed (exit {result.returncode}): {Path(str(command[0])).name} {" ".join(str(p) for p in command[1:3])}')
        return result

    def _stream(self, args, env):
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   text=True, encoding='utf-8', errors='replace', env=env, creationflags=NOWIN)
        self.process = process
        try:
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    self.log(line)
                    self.detail(line)
                if self.cancel is not None and self.cancel.is_set():
                    process.terminate()
                    break
            process.wait()
        finally:
            process.stdout.close()
            self.process = None
        self.check_cancelled()
        return subprocess.CompletedProcess(args, process.returncode, '', '')


def find_tool(name):
    """A tool on PATH or in the usual per-user install folders (PATH is stale right after winget)."""
    found = shutil.which(name)
    if found:
        return found
    local = Path(os.environ.get('LOCALAPPDATA', ''))
    program_files = [Path(os.environ.get(k, '')) for k in ('ProgramFiles', 'ProgramFiles(x86)')]
    candidates = {
        'ollama': [local / 'Programs/Ollama/ollama.exe'],
        'ngrok': [local / 'Microsoft/WinGet/Links/ngrok.exe', local / 'Programs/ngrok/ngrok.exe'],
        'ffmpeg': [local / 'Microsoft/WinGet/Links/ffmpeg.exe'] + [p / 'ffmpeg/bin/ffmpeg.exe' for p in program_files],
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


# -------------------------------------------------------------------- steps
def install_tools(runner):
    if not shutil.which('winget') and not runner.dry_run:
        raise SetupError('Windows Package Manager (winget) was not found. Install "App Installer" from the Microsoft Store, then run setup again.')
    for label, winget_id, tool in WINGET_TOOLS:
        present = ngrok_installed() if tool == 'ngrok' else bool(find_tool(tool))
        if present:
            runner.say(f'   {label}: already installed')
            continue
        runner.say(f'   installing {label}...')
        runner.run(['winget', 'install', '-e', '--id', winget_id, '--silent',
                    '--accept-package-agreements', '--accept-source-agreements'], check=False)
        if not runner.dry_run and not (ngrok_installed() if tool == 'ngrok' else find_tool(tool)):
            raise SetupError(f'{label} could not be installed automatically. Install it from its website, then run setup again.')


def make_environments(runner, root, gpu):
    app = Path(root) / 'boses-bantay-mobile' / 'services' / 'chatbot' / 'rag-bot'
    whisper = Path(root) / 'whisper-server'
    for folder, venv_name in ((app, '.venv'), (whisper, 'venv')):
        python = folder / venv_name / 'Scripts' / 'python.exe'
        if not python.is_file():
            runner.say(f'   creating the {folder.name} Python environment...')
            runner.run([sys.executable, '-m', 'venv', folder / venv_name])
        requirements = folder / 'requirements.txt'
        if not gpu and folder is whisper and requirements.is_file() and not runner.dry_run:
            # CPU-only computers do not need the large NVIDIA GPU libraries.
            lines = [line for line in requirements.read_text(encoding='utf-8').splitlines()
                     if not line.strip().lower().startswith('nvidia-')]
            requirements = folder / 'requirements-cpu.txt'
            requirements.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        runner.say(f'   installing {folder.name} requirements (a few minutes)...')
        runner.run([python, '-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', requirements])


def write_settings(runner, root, public, gpu, chat_model=None, speech_model=None):
    env_path = Path(root) / '.env'
    existing = env_path.read_text(encoding='utf-8') if env_path.is_file() else ''
    merged = merge_env_text(existing, build_settings(public, root, gpu, chat_model=chat_model, speech_model=speech_model))
    if chat_model:  # picked in the setup window, so it replaces an earlier choice
        for name in ('BB_CHAT_MODEL', 'VOICE_LLM_MODEL'):
            merged = re.sub(rf'(?m)^{name}=.*$', lambda _: f'{name}={chat_model}', merged)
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
def required_ollama_models(chat_model=None):
    return [chat_model or CHAT_MODEL, EMBED_MODEL]


def chosen_models(root):
    """The chat and speech models saved in this install's settings ({} before setup wrote them)."""
    try:
        values = parse_env((Path(root) / '.env').read_text(encoding='utf-8-sig'))
    except OSError:
        return {}
    return {key: values[name] for key, name in (('chat', 'BB_CHAT_MODEL'), ('speech', 'WHISPER_MODEL')) if values.get(name)}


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
            python = Path(root) / 'whisper-server' / 'venv' / 'Scripts' / 'python.exe'
            code = ('from faster_whisper.utils import download_model; '
                    f'download_model("{size}", cache_dir=r"{dirs["hf"] / "hub"}")')
            runner.run([python, '-c', code])

    # Ollama models
    say('   Resident chatbot')
    names = required_ollama_models(chosen.get('chat'))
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
        for name in names:
            # Finishes instantly when the model is complete; downloads only what is missing.
            runner.run([ollama, 'pull', name], env=env)
    finally:
        if server is not None:
            server.terminate()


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


def launch_services_app(root):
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
              say=print, detail=None, cancel=None, step=None, enrollment=None, chat_model=None, speech_model=None):
    """The whole setup. Used by the command line and by the window (setup_gui.py).

    step(n)        called as each of the 6 steps begins (n = 1..6), and with 7 when finished
    enrollment(error) returns (code, name) to enroll now, or None to skip; called again with the
                   error text if enrolling failed
    Returns 0 on success, 1 on failure (the reason has been said)."""
    root = Path(root)
    log = root / '.private' / 'setup.log'
    if not dry_run:
        log.parent.mkdir(parents=True, exist_ok=True)
    runner = Runner(dry_run, log if not dry_run else None, say=say, detail=detail, cancel=cancel)
    mark = step or (lambda n: None)
    try:
        if os.name != 'nt' and not dry_run:
            raise SetupError('This setup is for Windows computers.')
        if not dry_run and not (3, 10) <= sys.version_info[:2] <= (3, 12):
            raise SetupError(f'Python {sys.version_info[0]}.{sys.version_info[1]} is not supported; setup needs Python 3.10 to 3.12.')
        if not dry_run and len(str(root)) > MAX_ROOT:  # some Python packages nest very deeply
            raise SetupError('The install folder path is too long for Windows. Choose a shorter one, such as C:\\BosesBantay.')
        public = read_public_config(package)
        say('\nBoses Bantay host setup')
        say(f'Install folder: {root}\n')
        mark(1)
        gpu = has_nvidia_gpu(runner)
        say(f'1/6 Checking this computer ... {"NVIDIA graphics card found (best speech quality)" if gpu else "no NVIDIA graphics card (a lighter speech model will be used)"}')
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
        write_settings(runner, root, public, gpu, chat_model, speech_model)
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
