"""Downloads models in a process of its own, so closing the Services App does not stop them.

The app writes the job to .private/download.json and starts this file. The worker keeps that
file up to date (the app only reads it), and holds a lock so there is never a second download.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import model_manager as models

NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
CANCELLED = 'Download cancelled. Installing it again continues where it stopped.'
SPEECH_CANCELLED = 'Download cancelled. A speech model starts over next time.'
# The speech downloader cannot pick up a file it left behind, so only a long silence restarts it.
STALL_SECONDS = 5 * 60
START_GRACE = 20  # seconds a new worker has to take the lock


def state_path(private):
    return Path(private) / 'download.json'


def cancel_path(private):
    return Path(private) / 'download.cancel'


def read_state(private):
    try:
        return json.loads(state_path(private).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def write_state(private, state):
    state['updated'] = time.time()
    temporary = state_path(private).with_suffix('.partial')
    temporary.write_text(json.dumps(state), encoding='utf-8')
    for _ in range(20):
        try:
            os.replace(temporary, state_path(private))
            return
        except PermissionError:  # the app is reading it this instant
            time.sleep(0.05)


def take_lock(private):
    """The open lock file, or None while another worker holds it."""
    handle = open(Path(private) / 'download.lock', 'a')
    if os.name == 'nt':
        import msvcrt
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            return None
    return handle


def status(private):
    """The saved job: {} or with state running, done, error, cancelled or interrupted."""
    state = read_state(private)
    if state.get('state') == 'running' and time.time() - state.get('updated', 0) > START_GRACE:
        handle = take_lock(private)
        if handle:  # nobody is working on it: the computer restarted or the worker was ended
            handle.close()
            state['state'] = 'interrupted'
    return state


def start_job(private, items):
    """items = [(kind, name)]. False when a download is already running."""
    Path(private).mkdir(parents=True, exist_ok=True)
    if status(private).get('state') == 'running':
        return False
    cancel_path(private).unlink(missing_ok=True)
    write_state(private, {'state': 'running', 'items': [list(item) for item in items], 'index': 0,
                          'fraction': None, 'detail': 'Preparing...', 'message': ''})
    launch(private)
    return True


def launch(private):
    flags = NOWIN | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(private)], cwd=str(Path(__file__).resolve().parent),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)


def request_cancel(private):
    cancel_path(private).write_text('cancel', encoding='utf-8')


def dismiss(private):
    state = read_state(private)
    if state.get('state') != 'running':
        state_path(private).unlink(missing_ok=True)


class Cancel:
    """Looks like a threading.Event; set by the app through a file."""

    def __init__(self, private):
        self.path = cancel_path(private)

    def is_set(self):
        return self.path.exists()

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            time.sleep(min(0.25, seconds))
        return self.is_set()


class Worker:
    def __init__(self, private, controller):
        self.private, self.controller = Path(private), controller
        self.cancel = Cancel(private)
        self.state = read_state(private)
        self.saved = 0

    def report(self, status_words, fraction, force=False):
        words = {'verifying sha256 digest': 'Checking the download...', 'writing manifest': 'Finishing...',
                 'success': 'Finishing...', 'pulling manifest': 'Connecting...'}.get(status_words, status_words)
        self.state.update(detail=words, fraction=fraction)
        if force or time.monotonic() - self.saved >= 0.5:
            self.saved = time.monotonic()
            write_state(self.private, self.state)

    def attempts(self, download):
        """Runs a download, continuing by itself when the connection drops."""
        for attempt in (1, 2, 3):
            try:
                return download()
            except models.ModelNetworkError:
                if attempt == 3:
                    raise
                self.report(f'Connection lost. Trying again ({attempt + 1} of 3)...', None, force=True)
                if self.cancel.wait(5 * attempt):
                    raise models.ModelError(CANCELLED)

    def host(self):
        return (self.controller.settings().get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')

    def language(self, name):
        if models.list_models(self.host()) is None:
            self.report('Starting Ollama...', None, force=True)
            self.controller.start('ollama')
            for _ in range(60):
                if models.list_models(self.host()) is not None:
                    break
                if self.cancel.wait(1):
                    raise models.ModelError(CANCELLED)
            else:
                raise models.ModelError('Ollama did not start. See Logs for details.')
        self.attempts(lambda: models.pull_model(self.host(), name, self.report, self.cancel))

    def speech(self, size):
        self.attempts(lambda: self.speech_once(size))

    def others_downloading(self, size):
        """A download of this model started elsewhere (for example by an older version of the app)."""
        try:
            processes = self.controller.snapshot().get('processes') or []
        except Exception:
            return False
        return any('download_model' in (p.get('command') or '') and f' {size} ' in (p.get('command') or '')
                   for p in processes)

    def stop(self, process):
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, creationflags=NOWIN)

    def speech_once(self, size):
        from start_all import voice_settings
        settings = self.controller.settings()
        _, python = voice_settings(settings)
        hub = models.speech_hub(settings)
        folder, total = models.speech_folder(hub, size), (models.size_of(size) or 0) * 1e9
        meter = models.Meter()

        grown = [0, time.monotonic()]  # bytes seen, and when they last went up

        def measure():
            try:  # the downloader reports nothing, so measure what has arrived
                done = sum(os.stat(path).st_size for path in folder.rglob('*') if path.is_file())
            except OSError:
                return
            if done > grown[0]:
                grown[:] = done, time.monotonic()
            if total and done:
                self.report(meter.text(min(done, total), total), min(done / total, 0.99))

        while self.others_downloading(size):  # never download the same model twice
            measure()
            if self.cancel.wait(3):
                raise models.ModelError(CANCELLED)
        if models.speech_installed(hub, size):
            return
        for leftover in folder.rglob('*.incomplete'):  # never reused, only wasted space
            leftover.unlink(missing_ok=True)
        grown[:] = 0, time.monotonic()
        environment = dict(os.environ, HF_HUB_OFFLINE='0', HF_HUB_DISABLE_PROGRESS_BARS='1')
        log_path = self.private / 'model-download.log'
        with log_path.open('w', encoding='utf-8', errors='replace') as log:
            process = subprocess.Popen(models.speech_download_command(python, hub, size), env=environment,
                                       stdout=log, stderr=log, creationflags=NOWIN)
            while process.poll() is None:
                if self.cancel.wait(0.5):
                    self.stop(process)
                    raise models.ModelError(SPEECH_CANCELLED)
                measure()
                if time.monotonic() - grown[1] > STALL_SECONDS:
                    self.stop(process)
                    raise models.ModelNetworkError('The speech model download stopped receiving data.')
        if process.returncode or not models.speech_installed(hub, size):
            said = log_path.read_text(encoding='utf-8', errors='replace').lower()
            if 'no space' in said or 'errno 28' in said:
                raise models.ModelError('The disk is full. Free some space, then try again.')
            raise models.ModelNetworkError('The speech model could not be downloaded. Check the internet connection.')

    def run(self):
        try:
            for index, (kind, name) in enumerate(self.state.get('items') or []):
                if self.cancel.is_set():
                    raise models.ModelError(CANCELLED)
                self.state['index'] = index
                self.report('Preparing...', None, force=True)
                (self.language if kind == 'language' else self.speech)(name)
            self.state.update(state='done', message='')
        except Exception as error:
            self.state.update(state='cancelled' if self.cancel.is_set() else 'error', message=str(error))
        write_state(self.private, self.state)
        cancel_path(self.private).unlink(missing_ok=True)


def main(private):
    lock = take_lock(private)
    if not lock:
        return 0  # another worker is already downloading
    try:
        from service_controller import ServiceController
        Worker(private, ServiceController()).run()
    finally:
        lock.close()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
