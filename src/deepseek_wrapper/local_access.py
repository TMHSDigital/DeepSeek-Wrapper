"""Is this visitor at the computer that runs the app?

Keys, passwords and real email may only be changed from there. The request
itself cannot prove it: a proxy or tunnel on this computer that adds no
headers looks exactly like a local browser. So besides checking the request,
the app asks for a random code from a file next to .env, which only somebody
at this computer can read. A browser that shows it gets a pass, which works
until the app stops. The launcher opens the page with a ticket: signed with
the code, good for one port, one use and two minutes. So the code itself is
never sent to whatever program answers on that port, and never in an address.
"""
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import threading
import time
from typing import Iterable, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
CODE_FILE = "local-access-code.txt"
PASS_HEADER = "x-local-access"
TICKET_SECONDS = 120
_CODE = re.compile(r"[A-Za-z0-9_-]{22,128}")
_TICKET = re.compile(r"([0-9]{1,12})\.([A-Za-z0-9_-]{16})\.([0-9a-f]{64})")

# Headers a reverse proxy or tunnel adds: the visitor may be anywhere, even if the proxy is local.
PROXY_HEADERS = {"forwarded", "via", "x-real-ip", "x-client-ip", "x-cluster-client-ip", "x-original-host",
                 "true-client-ip", "client-ip", "cdn-loop"}
PROXY_PREFIXES = ("x-forwarded-", "x-original-forwarded-", "cf-", "tailscale-", "fly-", "x-envoy-")


def came_through_proxy(headers) -> bool:
    return any(name.lower() in PROXY_HEADERS or name.lower().startswith(PROXY_PREFIXES) for name in headers.keys())


def is_loopback(address: Optional[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def is_local_host(netloc: str) -> bool:
    """True for "localhost:8000" and the like, not for a name that only starts that way."""
    try:
        parts = urlsplit("//" + netloc)
        port_is_valid = parts.port is None or parts.port > 0
    except ValueError:
        return False
    return port_is_valid and parts.netloc == netloc and parts.username is None and parts.hostname in LOCAL_HOSTS


def looks_local(request, allowed_hosts: Iterable[str]) -> bool:
    """Whether everything the request shows fits a browser on this computer, on this app's own page."""
    host = request.headers.get("host", "")
    if not set(allowed_hosts) <= LOCAL_HOSTS or not is_local_host(host):
        return False
    if request.client is None or not is_loopback(request.client.host) or came_through_proxy(request.headers):
        return False
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return request.method in ("GET", "HEAD")
    return origin in (f"http://{host}", f"https://{host}")


def _sign(code: str, *parts) -> str:
    return hmac.new(code.encode(), "|".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()


class LocalAccess:
    """The code in one folder. The file is made when it is first needed; deleting it makes a new code."""

    def __init__(self):
        self._lock = threading.Lock()
        self._used = {}  # tickets that were used -> when they end
        self._run = secrets.token_urlsafe(24)  # another one at every start of the app

    def code(self, folder: str) -> Optional[str]:
        """The code, or None when the file can be neither read nor written: then nobody gets in."""
        path = os.path.join(folder, CODE_FILE)
        with self._lock:
            try:
                found = self._read(path)
                if found is None:
                    if os.path.exists(path):
                        os.remove(path)  # emptied or damaged
                    # Readable by its owner only (on POSIX; on Windows the folder's rights apply).
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="ascii") as f:
                        f.write(secrets.token_urlsafe(24) + "\n")
                    found = self._read(path)
                return found
            except OSError as e:
                logger.error("The access code file could not be used (%s)", type(e).__name__)
                return None

    @staticmethod
    def _read(path: str) -> Optional[str]:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read(200).strip().lstrip("\ufeff")
        except FileNotFoundError:
            return None
        return text if _CODE.fullmatch(text) else None

    def is_code(self, folder: str, given) -> bool:
        if not isinstance(given, str) or not _CODE.fullmatch(given):
            return False
        code = self.code(folder)
        return code is not None and secrets.compare_digest(given, code)

    def browser_pass(self, folder: str) -> Optional[str]:
        """What a browser that showed the code sends from then on. Of no use once the app stops, or the file is deleted."""
        code = self.code(folder)
        return code and _sign(code, "pass", self._run)

    def is_pass(self, folder: str, given) -> bool:
        right = self.browser_pass(folder) if isinstance(given, str) and given.isascii() else None
        return right is not None and hmac.compare_digest(given, right)

    def ticket(self, folder: str, port: int) -> Optional[str]:
        """For the launcher: lets the page it opens ask the app on this port for a pass."""
        code = self.code(folder)
        end, once = int(time.time()) + TICKET_SECONDS, secrets.token_urlsafe(12)
        return code and f"{end}.{once}.{_sign(code, 'ticket', port, end, once)}"

    def use_ticket(self, folder: str, port: int, ticket) -> bool:
        parts = _TICKET.fullmatch(ticket) if isinstance(ticket, str) else None
        code = self.code(folder) if parts else None
        if code is None or not hmac.compare_digest(parts[3], _sign(code, "ticket", port, parts[1], parts[2])):
            return False
        now, end = time.time(), int(parts[1])
        with self._lock:
            self._used = {t: e for t, e in self._used.items() if e >= now}
            if ticket in self._used or not now <= end <= now + TICKET_SECONDS + 1:
                return False
            self._used[ticket] = end
        return True


def page_address(url: str, ticket: Optional[str]) -> str:
    """The address the launcher opens. What follows # stays in the browser; it is not sent or logged."""
    return f"{url}#local={ticket}" if ticket else url
