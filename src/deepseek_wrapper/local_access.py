"""Is this visitor at the computer that runs the app?

Keys, passwords and real email may only be changed from there, and an app that
answers to local names only opens nothing without that, chats included. The request
itself cannot prove it: a proxy or tunnel on this computer that adds no
headers looks exactly like a local browser. So besides checking the request,
the app asks for a random code from a file next to .env, which only somebody
at this computer can read. A browser that shows it gets a pass, which works
until the app stops, and a cookie of its own for pages, pictures and downloads,
which cannot send a header. The cookie opens the chats but changes no key: other
programs on this computer can see it, because browsers send the cookies of
"localhost" to every port. The launcher opens the page with a ticket: signed with
the code, good for one address and port, one use, two minutes and this run of the app. So the code itself is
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
_TICKET = re.compile(r"([0-9]{1,16})\.([A-Za-z0-9_-]{16})\.([0-9a-f]{64})")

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


def is_personal(request, allowed_hosts: Iterable[str]) -> bool:
    """Whether this app is somebody's own: it answers to local names only, and was reached from inside this computer.

    A container is not: there every visitor comes from the address of its gateway. The
    address the app was reached at counts too, because uvicorn takes the visitor's
    address from the headers of a proxy on this computer. When one of the two is
    missing (a Unix socket), the answer is yes, and the visitor has to prove more.
    """
    if not set(allowed_hosts) <= LOCAL_HOSTS:
        return False
    reached_at = (request.scope.get("server") or ("",))[0]
    return (request.client is None or not request.client.host or not reached_at
            or is_loopback(request.client.host) or is_loopback(reached_at))


def comes_from_here(request, allowed_hosts: Iterable[str]) -> bool:
    """Whether the names and addresses in the request fit a browser on this computer."""
    return (set(allowed_hosts) <= LOCAL_HOSTS and is_local_host(request.headers.get("host", ""))
            and request.client is not None and is_loopback(request.client.host)
            and not came_through_proxy(request.headers))


def looks_local(request, allowed_hosts: Iterable[str], typed: bool = False) -> bool:
    """Whether everything the request shows fits a browser on this computer, on this app's own page.

    With ``typed``, an address typed by the user or opened from a bookmark fits as well.
    """
    host = request.headers.get("host", "")
    if not comes_from_here(request, allowed_hosts):
        return False
    site = request.headers.get("sec-fetch-site", "same-origin")
    if site != "same-origin" and not (typed and site == "none"):
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return request.method in ("GET", "HEAD")
    return origin in (f"http://{host}", f"https://{host}")


def _now() -> int:
    return int(time.time() * 1000)


def _sign(code: str, *parts) -> str:
    return hmac.new(code.encode(), "|".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()


class LocalAccess:
    """The code in one folder. The file is made when it is first needed; deleting it makes a new code."""

    def __init__(self):
        self._lock = threading.Lock()
        self._used = {}  # tickets that were used -> when they were made
        self._run = secrets.token_urlsafe(24)  # another one at every start of the app
        self._started = _now()

    def code(self, folder: str) -> Optional[str]:
        """The code, or None when the file can be neither read nor written: then nobody gets in."""
        path = os.path.join(folder, CODE_FILE)
        with self._lock:
            try:
                for _ in range(10):
                    found = self._read(path)
                    if found is not None:
                        return found
                    if not os.path.exists(path) and self._make(path):
                        return self._read(path)
                    time.sleep(0.05)  # another program, such as the launcher, may be writing it right now
                os.remove(path)  # emptied or damaged
                self._make(path)
                return self._read(path)
            except OSError as e:
                logger.error("The access code file could not be used (%s)", type(e).__name__)
                return None

    @staticmethod
    def _make(path: str) -> bool:
        """Write a new code; False if somebody else has just made the file."""
        try:
            # Readable by its owner only (on POSIX; on Windows the folder's rights apply).
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(secrets.token_urlsafe(24) + "\n")
        return True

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

    def chat_cookie(self, folder: str) -> Optional[str]:
        """Opens the pages and chats, not the keys. Ends when the pass does."""
        code = self.code(folder)
        return code and _sign(code, "chats", self._run)

    def is_chat_cookie(self, folder: str, given) -> bool:
        right = self.chat_cookie(folder) if isinstance(given, str) and given.isascii() else None
        return right is not None and hmac.compare_digest(given, right)

    def ticket(self, folder: str, port: int, address: str = "127.0.0.1") -> Optional[str]:
        """For the launcher: lets the page it opens at this address ask the app there for a pass.

        Make it when the app is up: a ticket from before its start is refused.
        """
        code = self.code(folder)
        made, once = _now(), secrets.token_urlsafe(12)
        return code and f"{made}.{once}.{_sign(code, 'ticket', address, port, made, once)}"

    def use_ticket(self, folder: str, port: int, ticket, address: str = "127.0.0.1") -> bool:
        """``address`` and ``port`` are where the request really arrived, not what it says.

        So a program that got the ticket because it listens on the same port of another
        address, or before the app was started, cannot use it.
        """
        parts = _TICKET.fullmatch(ticket) if isinstance(ticket, str) else None
        code = self.code(folder) if parts else None
        if code is None or not hmac.compare_digest(parts[3], _sign(code, "ticket", address, port, parts[1], parts[2])):
            return False
        now, made, lasts = _now(), int(parts[1]), TICKET_SECONDS * 1000
        with self._lock:
            self._used = {t: m for t, m in self._used.items() if m + lasts >= now}
            if ticket in self._used or not max(self._started, now - lasts) <= made <= now + 1000:
                return False
            self._used[ticket] = made
        return True


def page_address(url: str, ticket: Optional[str]) -> str:
    """The address the launcher opens. What follows # stays in the browser; it is not sent or logged."""
    return f"{url}#local={ticket}" if ticket else url
