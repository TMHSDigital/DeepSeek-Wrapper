"""Starts the chat page for "DeepSeek Chat.cmd" and opens it in the default browser.

If the chat is already running it is opened instead of starting a second copy.
Otherwise the first free port from 8000 on is used, on this computer only.

Exit codes: 0 done, 1 failed (a message was printed), 3 this Python cannot run
the chat, so the .cmd file tries the next one.
"""
import argparse
import http.client
import json
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor

HOST = "127.0.0.1"
FIRST_PORT = 8000
PORTS_TO_TRY = 20
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANNOT_RUN = 3


def port_state(port, wait=8):
    """"free", "chat" (this app answers there) or "taken" (another program does)."""
    try:
        socket.create_connection((HOST, port), timeout=0.5).close()
    except OSError:
        return "free"
    # A copy that is still starting accepts the connection first and answers a little later.
    connection = http.client.HTTPConnection(HOST, port, timeout=wait)
    try:
        connection.request("GET", "/healthz")
        body = json.loads(connection.getresponse().read(10000))
        if isinstance(body, dict) and {"status", "version", "api_key_set"} <= set(body):
            return "chat"
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return "taken"


def listen(port):
    """A listening socket on this computer only, or None when the port cannot be had."""
    sock = socket.socket()
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows would otherwise share the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        sock.listen(128)
        return sock
    except OSError:
        sock.close()
        return None


def find_chat_or_port(first):
    """(port of the running chat, None), or (port, socket) for a new one."""
    ports = range(first, first + PORTS_TO_TRY)
    for _ in range(3):
        with ThreadPoolExecutor(PORTS_TO_TRY) as pool:
            states = dict(zip(ports, pool.map(port_state, ports)))
        for port in ports:
            if states[port] == "chat":
                return port, None
        free = next((port for port in ports if states[port] == "free"), 0)
        sock = listen(free)
        if sock:
            return sock.getsockname()[1], sock
        # Somebody took it in the meantime, perhaps a second click: look again.
    sock = listen(0)
    return (sock.getsockname()[1], sock) if sock else (None, None)


def folder_text():
    """This folder's path in characters that every console can show."""
    return ascii(ROOT)[1:-1].replace("\\\\", "\\")


def with_ticket(url, port):
    """The address with a ticket that shows the page is opened on this computer.

    The page asks for that before it opens. The ticket is made here, from the
    code in this folder, so nothing is sent to the program that answers on the port.
    """
    try:
        from deepseek_wrapper.local_access import LocalAccess, page_address
        return page_address(url, LocalAccess().ticket(ROOT, port))
    except ImportError:
        return url


def open_when_ready(url, port, server):
    while not server.should_exit:
        if server.started and port_state(port) == "chat":
            print("The chat is running at " + url)
            print()
            print("Keep this window open while you use it.")
            print("Closing this window stops the chat.", flush=True)
            if not webbrowser.open(with_ticket(url, port)):
                print("Your browser did not open. Open the address above yourself.")
                print("The page asks for a code. It is in the file local-access-code.txt in this folder:")
                print("  " + folder_text(), flush=True)
            return
        time.sleep(0.1)


def main():
    parser = argparse.ArgumentParser(description="Start the chat page and open it in the browser")
    parser.add_argument("--port", type=int, default=FIRST_PORT, help="first port to try (default: 8000)")
    first = parser.parse_args().port

    os.chdir(ROOT)  # .env, config.json, uploads and saved chats are in this folder
    # Only a browser on this computer can reach the page, whatever .env allows elsewhere.
    os.environ["ALLOWED_HOSTS"] = "127.0.0.1,localhost"
    os.environ.setdefault("LOG_LEVEL", "ERROR")
    sys.path.insert(0, os.path.join(ROOT, "src"))

    port, sock = find_chat_or_port(first)
    url = "http://{}:{}/".format(HOST, port)
    if port and not sock:
        print("The chat is already running. Opening " + url, flush=True)
        webbrowser.open(with_ticket(url, port))
        return 0
    if not sock:
        print("No free port was found on this computer. Restart it and try again.")
        return 1

    try:
        import uvicorn

        from deepseek_wrapper import web
    except ImportError:
        return CANNOT_RUN

    logging.getLogger("uvicorn.error").setLevel(logging.ERROR)
    server = uvicorn.Server(uvicorn.Config(web.app, log_level="error", access_log=False,
                                           timeout_graceful_shutdown=2))
    threading.Thread(target=open_when_ready, args=(url, port, server), daemon=True).start()
    server.run(sockets=[sock])
    if not server.started:
        print("The chat could not start.")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as error:
        # Only the kind of error: its text could hold a value from .env.
        print("The chat stopped because of an error ({}).".format(type(error).__name__))
        print("Check the settings in .env and config.json in this folder:")
        print("  " + folder_text())
        sys.exit(1)
