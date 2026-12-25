"""Install, delete and switch the local AI models (standard library only).

Used by the Services App's "AI models" page and by the setup window, which runs
before the app's Python packages exist, so this module must not import them.

Chat and helper models are Ollama models. Speech models are faster-whisper models
kept in the Hugging Face cache. The embedding model is fixed: the documents in
Supabase were indexed with it, so switching it would break search.
"""
import json
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_CHAT_MODEL = 'gemma4:e4b'
DEFAULT_HELPER_MODEL = 'qwen3:8b'
DEFAULT_EMBED_MODEL = 'bge-m3'
DEFAULT_SPEECH_MODEL = 'large-v3'

# (name, approximate download in GB, short note). Any other Ollama name can be typed in.
CHAT_CATALOG = [
    ('gemma4:e4b', 6.6, 'Default. Tested with Boses Bantay.'),
    ('gemma4:e2b', 4.6, 'For computers with less memory.'),
    ('qwen3:8b', 5.2, 'Alibaba Qwen, medium.'),
    ('qwen3:4b', 2.6, 'Alibaba Qwen, small.'),
    ('gemma3:4b', 3.3, 'Google Gemma, small.'),
    ('llama3.2:3b', 2.0, 'Meta Llama, light and fast.'),
    ('phi4-mini', 2.5, 'Microsoft Phi, light.'),
    ('qwen2.5:3b-instruct-q4_K_M', 1.9, 'Smallest choice for weak computers.'),
]
SPEECH_CATALOG = [
    ('tiny', 0.1, 'Fastest, least accurate.'),
    ('base', 0.15, 'Very light.'),
    ('small', 0.5, 'Good for computers without an NVIDIA card.'),
    ('medium', 1.5, 'Balanced.'),
    ('large-v3', 3.1, 'Most accurate. Best with an NVIDIA card.'),
]
SPEECH_SIZES = [name for name, _, _ in SPEECH_CATALOG]
EMBED_SIZE = 1.2
# The features the models serve. The setup window and the AI models page both read this.
FEATURES = {
    'chatbot': {'title': 'Resident chatbot', 'need': 'Required', 'service': 'botv2', 'role': 'chat',
                'about': 'Answers residents in the mobile chat and staff in the Web Admin.'},
    'voice': {'title': 'Voice reports', 'need': 'Required', 'service': 'whisper', 'role': 'speech',
              'about': 'Turns a resident\'s recorded report into text.'},
    'assistant': {'title': 'Report assistant', 'need': 'Optional', 'service': 'whisper', 'role': 'helper',
                  'about': 'Would fill report fields and brief the officer. The mobile app does not use it yet.'},
}


def size_of(name):
    """Approximate download in GB of a listed model, or None."""
    for listed, size, _ in CHAT_CATALOG + SPEECH_CATALOG + [(DEFAULT_EMBED_MODEL, EMBED_SIZE, '')]:
        if listed == name:
            return size
    return None


# Which .env setting each switchable role is saved in.
ROLE_SETTINGS = {'chat': 'BB_BOT_MODEL', 'helper': 'VOICE_LLM_MODEL', 'speech': 'WHISPER_MODEL'}
NAME_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*){0,2}(:[A-Za-z0-9._-]+)?$')


class ModelError(RuntimeError):
    """A readable problem for the person using the app."""


class ModelNetworkError(ModelError):
    """The download broke off; trying again continues where it stopped."""


NETWORK_WORDS = ('dial tcp', 'timeout', 'timed out', 'connection', 'eof', 'no such host', 'tls', 'network', 'reset by peer')


class Meter:
    """'1.2 of 2.4 GB · 12 MB/s · 2 min left' for a download."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.samples = clock, []

    def text(self, done, total):
        now = self.clock()
        self.samples = [(t, d) for t, d in self.samples if now - t <= 8] + [(now, done)]
        unit, size = ('GB', 1e9) if total >= 1e9 else ('MB', 1e6)
        parts = [f'{done / size:.1f} of {total / size:.1f} {unit}']
        began, first = self.samples[0]
        if now - began >= 4 and done <= first:
            parts.append('waiting for data')
        elif now - began >= 1 and done > first:
            speed = (done - first) / (now - began)
            left = (total - done) / speed
            parts.append(f'{speed / 1e6:.1f} MB/s')
            parts.append(f'{left / 60:.0f} min left' if left >= 90 else f'{max(left, 1):.0f} s left')
        return '  \u00b7  '.join(parts)


def valid_name(name):
    return bool(name) and len(name) <= 200 and bool(NAME_PATTERN.match(name))


def same_model(a, b):
    """Ollama treats "name" and "name:latest" as the same model."""
    full = lambda value: value if ':' in value.rsplit('/', 1)[-1] else value + ':latest'
    return full(a) == full(b)


def active_models(settings):
    """The models the services use right now, from the runtime settings."""
    return {
        'chat': settings.get('BOT_MODEL') or DEFAULT_CHAT_MODEL,
        'helper': settings.get('VOICE_LLM_MODEL') or DEFAULT_HELPER_MODEL,
        'speech': settings.get('WHISPER_MODEL') or DEFAULT_SPEECH_MODEL,
        'embedding': DEFAULT_EMBED_MODEL,
    }


def roles_of(name, active):
    """Which jobs an installed Ollama model is doing."""
    return [role for role in ('chat', 'helper', 'embedding') if same_model(name, active[role])]


# ------------------------------------------------------------------- Ollama
def list_models(host, timeout=4):
    """[{'name':..., 'size': bytes}] or None when Ollama is not reachable."""
    try:
        with urllib.request.urlopen(host.rstrip('/') + '/api/tags', timeout=timeout) as response:
            data = json.load(response)
        return sorted(({'name': m['name'], 'size': int(m.get('size') or 0)} for m in data.get('models', [])),
                      key=lambda m: m['name'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _request(host, path, body, method, timeout):
    return urllib.request.urlopen(urllib.request.Request(
        host.rstrip('/') + path, data=json.dumps(body).encode(), method=method,
        headers={'Content-Type': 'application/json'}), timeout=timeout)


def pull_model(host, name, progress=None, cancel=None):
    """Download a model through Ollama. progress(status, fraction or None).
    With a fraction, status is the amount, speed and time left for the whole model."""
    if not valid_name(name):
        raise ModelError('That is not a valid model name. Use a name such as gemma4:e4b.')
    layers, meter = {}, Meter()  # a model is several files; show them as one download
    try:
        with _request(host, '/api/pull', {'model': name, 'stream': True}, 'POST', 120) as response:
            last = ''
            for line in response:
                if cancel is not None and cancel.is_set():
                    raise ModelError('Download cancelled. Installing it again continues where it stopped.')
                event = json.loads(line)
                if event.get('error'):
                    problem = str(event['error'])
                    if 'no space' in problem.lower():
                        raise ModelError('The disk is full. Free some space, then try again.')
                    if any(word in problem.lower() for word in NETWORK_WORDS):
                        raise ModelNetworkError(f'The internet connection failed while downloading {name}.')
                    raise ModelError(f'Ollama could not download {name}: {problem}')
                last = str(event.get('status') or '')
                total, done = event.get('total'), event.get('completed')
                if not progress:
                    continue
                if not total:
                    progress(last, None)
                    continue
                layers[event.get('digest') or last] = (done or 0, total)
                done, total = (sum(values) for values in zip(*layers.values()))
                progress(meter.text(done, total), done / total)
    except (OSError, ValueError):
        raise ModelNetworkError(f'The download of {name} was interrupted. Check the internet connection.') from None
    if last != 'success':
        raise ModelNetworkError(f'The download of {name} did not finish.')


def delete_model(host, name, active, force=False):
    """force=True deletes a model that is in use; the caller has warned the person."""
    roles = roles_of(name, active)
    if roles and not force:
        raise ModelError(f'{name} is in use ({", ".join(roles)}). Switch to another model first.')
    try:
        with _request(host, '/api/delete', {'model': name}, 'DELETE', 30):
            pass
    except (OSError, urllib.error.URLError) as error:
        raise ModelError(f'{name} could not be deleted: {error}') from None


# ------------------------------------------------------------------- speech
def speech_hub(settings):
    """The Hugging Face cache the Whisper worker reads."""
    home = settings.get('HF_HOME')
    return (Path(home) if home else Path.home() / '.cache' / 'huggingface') / 'hub'


def speech_folder(hub, size):
    if size not in SPEECH_SIZES:
        raise ModelError('Unknown speech model.')
    return Path(hub) / f'models--Systran--faster-whisper-{size}'


def speech_installed(hub, size):
    snapshots = speech_folder(hub, size) / 'snapshots'
    return snapshots.is_dir() and any((snap / 'model.bin').is_file() for snap in snapshots.iterdir())


def speech_download_command(python, hub, size):
    speech_folder(hub, size)  # rejects unknown names before anything runs
    code = 'import sys; from faster_whisper.utils import download_model; download_model(sys.argv[1], cache_dir=sys.argv[2])'
    return [str(python), '-c', code, size, str(hub)]


def delete_speech(hub, size, active, force=False):
    if size == active['speech'] and not force:
        raise ModelError(f'The {size} speech model is in use. Switch to another one first.')
    shutil.rmtree(speech_folder(hub, size), ignore_errors=False)


# ----------------------------------------------------------------- settings
def save_setting(env_path, name, value):
    """Set one line in the shared .env, leaving every other line exactly as it was."""
    if not re.fullmatch(r'[A-Z][A-Z0-9_]*', name) or not re.fullmatch(r'[A-Za-z0-9._:/-]+', value):
        raise ModelError('That setting cannot be saved.')
    path = Path(env_path)
    text = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
    line = f'{name}={value}'
    pattern = re.compile(rf'^[ \t]*(export[ \t]+)?{name}[ \t]*=[^\r\n]*', re.M)
    if pattern.search(text):
        text = pattern.sub(lambda _: line, text)
    else:
        text = text + ('' if not text or text.endswith('\n') else '\n') + line + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
