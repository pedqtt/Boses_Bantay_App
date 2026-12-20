"""Update this computer's Services App with one button.

The new version is the same host setup package the installer uses, published as a GitHub release
(tag `host-latest`) together with a SHA-256 fingerprint. Nothing is installed unless the download
matches its fingerprint. Only program files are replaced: settings, keys, models, logs and the
computer's enrolment are never touched, and every replaced file is first saved in a backup zip.
"""
import hashlib
import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

RELEASE_BASE = 'https://github.com/pedqtt/Boses_Bantay_App/releases/download/host-latest/'
PACKAGE_NAME = 'BosesBantay-Host-Setup.zip'
MAX_PACKAGE_BYTES = 40 * 1024 * 1024
COPY_TREES = [('app/boses-bantay-mobile', 'boses-bantay-mobile'), ('app/whisper-server', 'whisper-server')]
KEEP = {'.venv', 'venv', '.private', 'recordings', 'transcripts', '__pycache__', 'models', '.git', 'node_modules'}
KEEP_FILES = {'.env'}
REQUIRED = 'app/boses-bantay-mobile/services/chatbot/rag-bot/mobile_api.py'
MARKER = '.private/install-complete.json'


class UpdateError(Exception):
    """A problem worded for the person using the app."""


class NothingPublished(UpdateError):
    """No newer version exists yet. Not a problem: the computer is simply on the latest one."""


def install_root():
    # .../BosesBantay/boses-bantay-mobile/services/chatbot/rag-bot/app_update.py -> .../BosesBantay
    return Path(__file__).resolve().parents[4]


def available():
    """True only inside a real install (not a developer's repo folder), so the button never appears where it cannot work."""
    return (install_root() / 'boses-bantay-mobile' / 'services' / 'chatbot' / 'rag-bot' / 'app_update.py').is_file() and (install_root() / MARKER).parent.is_dir()


def installed_version(root=None):
    try:
        return str(json.loads(((root or install_root()) / MARKER).read_text(encoding='utf-8')).get('package_version') or '')
    except (OSError, ValueError, AttributeError):
        return ''


def _get(url, limit, opener=urlopen):
    try:
        with opener(Request(url, headers={'User-Agent': 'BosesBantay-ServicesApp'}), timeout=30) as response:
            data = response.read(limit + 1)
    except HTTPError as error:
        if error.code == 404:
            raise NothingPublished("You're on the latest version.") from error
        raise UpdateError(f'The update server answered with an error ({error.code}). Try again later.') from error
    except Exception as error:
        raise UpdateError('Could not reach the update server. Check the internet connection and try again.') from error
    if len(data) > limit:
        raise UpdateError('The update file is larger than expected, so it was not used.')
    return data


def fetch(opener=urlopen, base=RELEASE_BASE):
    """Download the package and its fingerprint, and return (zip_bytes, version). Raises UpdateError if anything is off."""
    package = _get(base + PACKAGE_NAME, MAX_PACKAGE_BYTES, opener)
    wanted = _get(base + PACKAGE_NAME + '.sha256', 1024, opener).decode('ascii', 'ignore').strip().split()
    if not wanted or not re.fullmatch(r'[0-9a-fA-F]{64}', wanted[0]):
        raise UpdateError('The update has no valid fingerprint, so it was not installed.')
    if hashlib.sha256(package).hexdigest().lower() != wanted[0].lower():
        raise UpdateError('The update did not match its fingerprint, so it was not installed.')
    return package, package_version(package)


def package_version(package_bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(package_bytes)) as archive:
            return str(json.loads(archive.read('public-config.json').decode('utf-8-sig')).get('package_version') or '')
    except (KeyError, ValueError, zipfile.BadZipFile) as error:
        raise UpdateError('The update file is not a valid Boses Bantay package.') from error


def check(opener=urlopen, root=None, base=RELEASE_BASE):
    """{'state': 'current'|'available', 'installed': str, 'latest': str}. The package is downloaded again when applying."""
    package, latest = fetch(opener, base)
    installed = installed_version(root)
    return {'state': 'available' if latest and latest != installed else 'current', 'installed': installed, 'latest': latest, 'package': package}


def _safe_members(archive):
    for info in archive.infolist():
        name = info.filename.replace('\\', '/')
        if name.startswith('/') or re.match(r'^[A-Za-z]:', name) or '..' in name.split('/'):
            raise UpdateError('The update contains an unsafe file path, so it was not installed.')
        yield info, name


def apply(package, root=None, say=lambda text: None):
    """Install a verified package. Returns the number of files replaced."""
    root = Path(root or install_root())
    version = package_version(package)
    if not version:
        raise UpdateError('The update has no version number, so it was not installed.')
    with zipfile.ZipFile(io.BytesIO(package)) as archive, tempfile.TemporaryDirectory() as scratch:
        members = list(_safe_members(archive))
        if REQUIRED not in {name for _, name in members}:
            raise UpdateError('The update is incomplete, so it was not installed.')
        say('Preparing the update')
        archive.extractall(scratch)
        plan = []
        for source_name, target_name in COPY_TREES:
            source = Path(scratch) / source_name
            if not source.is_dir():
                continue
            for path in source.rglob('*'):
                relative = path.relative_to(source)
                if not path.is_file() or KEEP.intersection(relative.parts) or relative.name in KEEP_FILES:
                    continue
                plan.append((path, root / target_name / relative))
        backup_dir = root / '.private' / 'update-backups'
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / (time.strftime('%Y%m%d-%H%M%S') + '.zip')
        say('Saving a backup of the current files')
        with zipfile.ZipFile(backup, 'w', zipfile.ZIP_DEFLATED) as saved:
            for _, destination in plan:
                if destination.is_file():
                    saved.write(destination, destination.relative_to(root).as_posix())
        say('Installing the update')
        copied = 0
        try:
            for source, destination in plan:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                copied += 1
        except OSError as error:
            restore(backup, root)
            raise UpdateError('Could not replace some files, so the previous version was put back. Close other programs and try again.') from error
    marker = root / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({'package_version': version, 'installed_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'via': 'update-button'}), encoding='utf-8')
    for old in sorted(backup_dir.glob('*.zip'))[:-5]:  # keep the last five backups
        old.unlink(missing_ok=True)
    return copied


def restore(backup, root=None):
    root = Path(root or install_root())
    with zipfile.ZipFile(backup) as saved:
        for info, name in _safe_members(saved):
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with saved.open(info) as source, open(target, 'wb') as out:
                shutil.copyfileobj(source, out)
