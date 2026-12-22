"""The email password goes only to the server it was entered for, and only over a checked connection.

A small mail server on this computer records what it is sent.
"""
import datetime
import ipaddress
import os
import socket
import ssl
import threading

import pytest

from deepseek_wrapper.tools.email_tool import EmailTool

x509 = pytest.importorskip("cryptography.x509")
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

ACCOUNT = {"EMAIL_SMTP_SERVER": "smtp.example.com", "EMAIL_SMTP_PORT": "587", "EMAIL_USERNAME": "me@example.com",
           "EMAIL_PASSWORD": "made-up"}


def certificate(folder, *names):
    """A self-signed certificate for these names; returns the path of a file with it and its key."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    alt = [x509.IPAddress(ipaddress.ip_address(n)) if n[0].isdigit() else x509.DNSName(n) for n in names]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1)).add_extension(x509.SubjectAlternativeName(alt), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .sign(key, hashes.SHA256()))
    path = folder / "mail.pem"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(path)


class MailServer:
    """Answers one connection. ``lines`` holds every command it could read."""

    def __init__(self, cert, starttls=True, implicit=False):
        self.lines, self.starttls = [], starttls
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(cert)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.implicit = implicit
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            conn, _ = self.sock.accept()
            conn.settimeout(5)
            if self.implicit:
                conn = self.tls.wrap_socket(conn, server_side=True)
            conn.sendall(b"220 test\r\n")
            secure, reader = self.implicit, conn.makefile("rb")
            while line := reader.readline():
                line = line.strip()
                self.lines.append(line)
                verb = line.split(b" ")[0].upper()
                if verb == b"EHLO":
                    extra = b"250-STARTTLS\r\n" if self.starttls and not secure else b""
                    conn.sendall(b"250-test\r\n" + extra + b"250 AUTH PLAIN\r\n")
                elif verb == b"STARTTLS":
                    conn.sendall(b"220 go\r\n")
                    conn, secure = self.tls.wrap_socket(conn, server_side=True), True
                    reader = conn.makefile("rb")
                elif verb == b"AUTH":
                    conn.sendall(b"235 ok\r\n")
                elif verb == b"QUIT":
                    conn.sendall(b"221 bye\r\n")
                elif verb == b"DATA":
                    conn.sendall(b"354 go\r\n")
                    while reader.readline() != b".\r\n":
                        pass
                    conn.sendall(b"250 ok\r\n")
                else:
                    conn.sendall(b"250 ok\r\n")
        except OSError:
            pass

    @property
    def got_password(self):
        self.thread.join(5)
        return any(line.upper().startswith(b"AUTH") for line in self.lines)


def send(server, host="127.0.0.1"):
    tool = EmailTool(smtp_server=host, smtp_port=server.port, smtp_timeout=5, username="me@example.com",
                     password="made-up", template_dir="")
    return tool.run(action="send_email", to="me@example.com", subject="Hi", body="Hello")


@pytest.fixture(autouse=True)
def real_sending(monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)


@pytest.fixture
def account(web_app, monkeypatch):
    """A complete email account, as saved in Settings."""
    for name, value in ACCOUNT.items():
        monkeypatch.setenv(name, value)
    web_app.register_configured_tools(web_app.client, changed=set(ACCOUNT))
    return lambda: web_app.client._tool_registry.get_tool("email")


def test_a_server_with_a_valid_certificate_gets_the_mail(tmp_path, monkeypatch):
    cert = certificate(tmp_path, "127.0.0.1")
    monkeypatch.setenv("SSL_CERT_FILE", cert)
    server = MailServer(cert)
    result = send(server)
    assert result.success, result.error
    assert server.got_password


def test_an_unknown_certificate_stops_before_the_password(tmp_path):
    server = MailServer(certificate(tmp_path, "127.0.0.1"))
    result = send(server)
    assert not server.got_password
    assert not result.success and "could not prove who it is" in result.error and "was not sent" in result.error


def test_a_certificate_for_another_name_stops_before_the_password(tmp_path, monkeypatch):
    cert = certificate(tmp_path, "mail.other.test")
    monkeypatch.setenv("SSL_CERT_FILE", cert)
    server = MailServer(cert)
    result = send(server)
    assert not server.got_password
    assert "could not prove who it is" in result.error


def test_the_certificate_is_also_checked_on_port_465(tmp_path, monkeypatch):
    import smtplib
    server = MailServer(certificate(tmp_path, "127.0.0.1"), implicit=True)
    real = smtplib.SMTP_SSL
    monkeypatch.setattr(smtplib, "SMTP_SSL", lambda host, port, **kw: real(host, server.port, **kw))
    tool = EmailTool(smtp_server="127.0.0.1", smtp_port=465, smtp_timeout=5, username="me@example.com",
                     password="made-up", template_dir="")
    result = tool.run(action="send_email", to="me@example.com", subject="Hi", body="Hello")
    assert not server.got_password
    assert "could not prove who it is" in result.error


def test_a_server_without_encryption_never_gets_the_password(tmp_path):
    server = MailServer(certificate(tmp_path, "127.0.0.1"), starttls=False)
    result = send(server)
    assert not server.got_password
    assert "does not offer an encrypted connection" in result.error


@pytest.mark.parametrize("change", [
    {"EMAIL_SMTP_SERVER": "mail.other.test"}, {"EMAIL_SMTP_PORT": "2525"}, {"EMAIL_USERNAME": "you@example.com"}])
def test_a_changed_account_needs_the_password_again(web_app, local_client, account, change):
    resp = local_client.post("/save_api_keys", json=change)
    assert resp.status_code == 400 and "password again" in resp.json()["error"]
    assert not os.path.exists(web_app.ENV_FILE)
    tool = account()
    assert (tool.smtp_server, tool.smtp_port, tool.username) == ("smtp.example.com", 587, "me@example.com")

    assert local_client.post("/save_api_keys", json={**change, "EMAIL_PASSWORD": "another"}).status_code == 200
    assert account().password == "another"


def test_a_blank_password_does_not_count_as_entered(local_client, account):
    for blank in ("", "   ", None):
        resp = local_client.post("/save_api_keys", json={"EMAIL_SMTP_SERVER": "mail.other.test", "EMAIL_PASSWORD": blank})
        assert resp.status_code == 400, blank
    assert account().smtp_server == "smtp.example.com"


def test_the_default_server_counts_as_the_old_one(local_client, account, monkeypatch):
    monkeypatch.delenv("EMAIL_SMTP_SERVER")
    assert local_client.post("/save_api_keys", json={"EMAIL_SMTP_SERVER": "mail.other.test"}).status_code == 400
    assert local_client.post("/save_api_keys", json={"EMAIL_SMTP_SERVER": "smtp.gmail.com"}).status_code == 200


def test_unchanged_account_details_can_be_saved_without_the_password(local_client, account):
    same = {name: value for name, value in ACCOUNT.items() if name != "EMAIL_PASSWORD"}
    assert local_client.post("/save_api_keys", json=same).status_code == 200


def test_a_password_from_the_environment_cannot_be_paired_with_a_new_server(web_app, local_client, account, monkeypatch):
    """After a restart the environment's password would win over .env and meet the new server."""
    monkeypatch.setattr(web_app, "SET_OUTSIDE", frozenset({"EMAIL_PASSWORD"}))
    for change in ({"EMAIL_SMTP_SERVER": "mail.other.test"},
                   {"EMAIL_SMTP_SERVER": "mail.other.test", "EMAIL_PASSWORD": "another"}):
        resp = local_client.post("/save_api_keys", json=change)
        assert resp.status_code == 409 and "where the app is started" in resp.json()["error"]
    assert not os.path.exists(web_app.ENV_FILE)
