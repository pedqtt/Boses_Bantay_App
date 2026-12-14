"""One Services App per computer: opening it again brings back the window that is already running."""
import socket
import threading

ADDRESS = ('127.0.0.1', 8505)


def send(command, address=ADDRESS):
    """True when a running app took the command ('show' or 'quit')."""
    try:
        with socket.create_connection(address, timeout=2) as link:
            link.sendall(command.encode())
            return link.recv(16) == b'boses'
    except OSError:
        return False


def listen(handle, address=ADDRESS):
    """Pass later commands to handle(command). None when the port is already taken."""
    server = socket.socket()
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind(address)
        server.listen(2)
    except OSError:
        server.close()
        return None

    def serve():
        while True:
            try:
                link, _ = server.accept()
            except OSError:
                return
            try:
                with link:
                    link.settimeout(2)
                    command = link.recv(16).decode('ascii', 'ignore')
                    if command in ('show', 'quit'):
                        link.sendall(b'boses')
                        handle(command)
            except (OSError, RuntimeError):
                pass

    threading.Thread(target=serve, daemon=True).start()
    return server
