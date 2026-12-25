"""Starts the Barangay Bot. The first time (or after an update changed requirements.txt) it installs its own Python packages.

Run by the Services App with the app's Python. Standard library only."""
import hashlib
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
WANTED, DONE = HERE / "requirements.txt", VENV / "installed.sha256"


def fingerprint():
    return hashlib.sha256(WANTED.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def ready():
    try:
        return PYTHON.is_file() and DONE.read_text(encoding="ascii").strip() == fingerprint()
    except OSError:
        return False


def install(run=subprocess.run):
    print("Installing the chatbot's Python packages (first start only).", flush=True)
    if not PYTHON.is_file():
        run([sys.executable, "-m", "venv", "--clear", str(VENV)], check=True)
    command = [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "--retries", "5", "--timeout", "60", "-r", str(WANTED)]
    for left in (2, 1, 0):
        if run(command).returncode == 0:
            DONE.write_text(fingerprint(), encoding="ascii")
            return True
        if left:
            time.sleep(5)
    print("The chatbot's Python packages could not be installed. Check the internet connection, then try again.", flush=True)
    return False


def main(arguments):
    if not ready() and not install():
        return 1
    if "--install-only" in arguments:
        return 0
    return subprocess.call([str(PYTHON), str(HERE / "app.py")], cwd=HERE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
