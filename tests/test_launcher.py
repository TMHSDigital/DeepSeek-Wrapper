"""The double-click launcher: "DeepSeek Chat.cmd" and scripts/launch_chat.py."""
import http.server
import importlib.util
import os
import subprocess
import threading
from contextlib import contextmanager

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAT = b'{"status": "ok", "version": "1.0", "api_key_set": true}'

spec = importlib.util.spec_from_file_location("launch_chat", os.path.join(ROOT, "scripts", "launch_chat.py"))
launch_chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch_chat)


@contextmanager
def server(port, body):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def first_port():
    """The first of a few neighbouring ports that are all free."""
    for port in range(21000, 30000, 50):
        if all(launch_chat.port_state(p) == "free" for p in range(port, port + 3)):
            return port
    pytest.skip("no free ports")


def test_a_running_chat_is_found_and_other_programs_are_not_mistaken_for_it(first_port):
    with server(first_port, b"<html>something else</html>"), server(first_port + 1, b'{"status": "ok"}'):
        assert launch_chat.port_state(first_port) == "taken"
        assert launch_chat.port_state(first_port + 1) == "taken"
        with server(first_port + 2, CHAT):
            assert launch_chat.find_chat_or_port(first_port) == (first_port + 2, None)


def test_a_taken_port_is_skipped_and_only_this_computer_can_connect(first_port):
    with server(first_port, b"something else"):
        port, sock = launch_chat.find_chat_or_port(first_port)
        try:
            assert port == first_port + 1
            assert sock.getsockname()[0] == "127.0.0.1"
            assert launch_chat.listen(port) is None  # nobody else can take it now
        finally:
            sock.close()


def test_a_chat_that_is_still_starting_is_waited_for(first_port):
    """A second double-click while the first copy starts must not start another one."""
    sock = launch_chat.listen(first_port)

    def answer():
        client, _ = sock.accept()  # the check whether anything listens
        client.close()
        client, _ = sock.accept()
        client.recv(1000)
        threading.Event().wait(0.7)
        client.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + CHAT)
        client.close()

    threading.Thread(target=answer, daemon=True).start()
    try:
        assert launch_chat.port_state(first_port) == "chat"
    finally:
        sock.close()


def test_the_batch_file_has_windows_line_endings_and_no_personal_paths():
    with open(os.path.join(ROOT, "DeepSeek Chat.cmd"), "rb") as f:
        text = f.read()
    assert text.count(b"\n") == text.count(b"\r\n")  # cmd.exe can miss labels otherwise
    assert text.isascii()
    assert b":\\" not in text


@pytest.mark.parametrize("path", [
    ".env", ".env.local", ".env.bak", "prod.env", "config.json", "conversations/a.json", "uploads/a.pdf",
    "saved_chats/a.json", "local-access-code.txt", "server.log", "logs/a.txt", ".venv/x", "venv/x", ".venv-chat/x", "htmlcov/index.html",
    ".coverage", "coverage.xml", "dist/x.whl", "build/x", ".claude-reports/x.md", ".claude/x.json",
    "src/deepseek_wrapper/__pycache__/x.pyc",
])
def test_private_and_generated_files_cannot_be_committed(path):
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        pytest.skip("not a git checkout")
    rule = subprocess.run(["git", "check-ignore", "-v", "--no-index", path], cwd=ROOT, capture_output=True, text=True)
    assert rule.stdout.startswith(".gitignore:"), path


def test_the_env_example_can_be_committed():
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        pytest.skip("not a git checkout")
    for path in (".env.example", "config.example.json", "DeepSeek Chat.cmd"):
        assert subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT).returncode == 1, path
