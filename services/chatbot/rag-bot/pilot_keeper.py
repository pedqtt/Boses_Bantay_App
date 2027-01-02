"""Pilot mode: starts what a resident's question needs, then starts again whatever stops.

Runs beside the Services App. "Stop all" there ends this too, so nothing is started again behind the operator's back.
A service is started again only after it was found stopped twice in a row, so a restart made in the app is left alone."""
import socket
import sys
import time

from service_controller import ServiceController

SERVICES = ('ollama', 'whisper', 'botv2', 'api', 'ngrok')  # in the order they need each other
EVERY = 60
PORT = 8506  # one keeper per computer


def say(text):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), text, flush=True)


def running(controller):
    snapshot = controller.snapshot()
    return {s.id: controller.status(s, snapshot)['running'] for s in controller.services() if s.id in SERVICES}


def start(controller, service_id):
    try:
        ok, message = controller.start_ready(service_id)
        say(f'{service_id}: {"started" if ok else "not started. " + message}')
    except Exception as error:
        say(f'{service_id}: not started. {error}')


def check(controller, missed):
    """One look. missed: the services found stopped at the last look."""
    found = running(controller)
    stopped = {key for key in SERVICES if not found.get(key)}
    for key in SERVICES:
        if key in stopped and key in missed:
            start(controller, key)
    return stopped - missed  # what was just started gets two new looks before another try


def main():
    guard = socket.socket()
    try:
        guard.bind(('127.0.0.1', PORT))
        guard.listen(1)
    except OSError:
        return say('Pilot mode is already running.')
    controller = ServiceController()
    say('Pilot mode: starting the services.')
    for key in SERVICES:
        start(controller, key)
    missed = set()
    while True:
        time.sleep(EVERY)
        try:
            missed = check(controller, missed)
        except Exception as error:
            say(f'Could not look at the services: {error}')


if __name__ == '__main__':
    sys.exit(main())
