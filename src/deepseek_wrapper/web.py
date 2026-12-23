from fastapi import FastAPI, Request, Form, UploadFile, File, Query
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response, StreamingResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from deepseek_wrapper import DeepSeekClient, DeepSeekConfig
from deepseek_wrapper.config import SET_OUTSIDE, MissingAPIKeyError
from deepseek_wrapper.client import CACHE_USAGE_FIELDS
from deepseek_wrapper.error_messages import explain_error
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError, without_key
from deepseek_wrapper.local_access import (
    CODE_FILE, PASS_HEADER, LocalAccess, comes_from_here, is_personal, looks_local)
from deepseek_wrapper.saved_chats import SavedChats, is_chat_id, replace_file
from deepseek_wrapper.utils.realtime import get_date_context
import os
from datetime import datetime, timezone
from importlib.util import find_spec
import codecs
import hashlib
import html
import io
import json
import asyncio
import logging
import re
import secrets
import stat
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from typing import Optional
from urllib.parse import quote, urlsplit
from deepseek_wrapper.utils.safe_markdown import render_markdown
from deepseek_wrapper.config_manager import (
    DEFAULT_CONFIG, MAX_TOKENS_LIMIT, REASONING_LEVELS, get_config_value, load_config, update_config)
from dotenv import dotenv_values, find_dotenv
from dotenv.parser import parse_stream

# Logging: the package logs at LOG_LEVEL (default INFO). Message content is never
# logged; DEBUG adds metadata such as message counts and lengths.
_package_logger = logging.getLogger("deepseek_wrapper")
_package_logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
if not logging.getLogger().handlers and not _package_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
    _package_logger.addHandler(_handler)
logger = logging.getLogger(__name__)


# pypdf and python-docx are optional and slow to import, so each is loaded by
# the first upload that needs it. None means the package is not installed.
def _read_pdf(file):
    from pypdf import PdfReader as Reader
    return Reader(file)


def _open_docx(path):
    from docx import Document
    return Document(path)


PdfReader = _read_pdf if find_spec("pypdf") else None
open_docx = _open_docx if find_spec("docx") else None

# Package resources
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

# Example values from older copies of .env.example; never used as a secret.
PLACEHOLDER_SECRETS = {"change_this_to_a_random_strong_secret"}


def session_secret():
    """Return SESSION_SECRET_KEY, or a random per-process secret if it is unset."""
    secret = os.getenv("SESSION_SECRET_KEY")
    if secret in PLACEHOLDER_SECRETS:
        logger.warning("SESSION_SECRET_KEY is still the example value; ignoring it.")
        secret = None
    if secret:
        return secret
    logger.warning(
        "SESSION_SECRET_KEY is not set; using a random secret. "
        "Chat sessions will not survive a restart."
    )
    return secrets.token_urlsafe(32)


def allowed_hosts():
    """Host names the app answers to, from ALLOWED_HOSTS (comma-separated)."""
    raw = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1")
    return [h.strip().lower() for h in raw.split(",") if h.strip()]


# Requests that change state must come from this app's own pages.
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def is_cross_site(request: Request) -> bool:
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site not in ("same-origin", "none")
    origin = request.headers.get("origin")
    if origin is not None:
        return urlsplit(origin).netloc != request.headers.get("host", "")
    return False


app = FastAPI()


def content_security_policy():
    """Scripts only from this app's own files and the exact libraries chat.html names, never from inside the page.

    So a reply that got markup past the filter still could not run anything. Images
    come only from this site, and other sites cannot show the app in a frame.
    """
    with open(os.path.join(TEMPLATES_DIR, "chat.html"), encoding="utf-8") as f:
        libraries = re.findall(r'<script[^>]*\ssrc="(https://[^"]+)"', f.read())
    return "; ".join([f"script-src 'self' {' '.join(libraries)}", "img-src 'self' data: blob:", "object-src 'none'",
                      "base-uri 'none'", "frame-ancestors 'self'"])


CONTENT_SECURITY_POLICY = content_security_policy()
API_DOCS = ("/docs", "/redoc")  # FastAPI's own pages, which bring scripts of their own and show no replies


@app.middleware("http")
async def reject_cross_site_requests(request: Request, call_next):
    if request.method not in SAFE_METHODS and is_cross_site(request):
        return JSONResponse({"error": "Cross-site request refused"}, status_code=403)
    locked = None if is_open_to_all(request) else locked_answer(request)
    response = locked or await call_next(request)
    if locked or not request.url.path.startswith(API_DOCS):
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    if request.url.path.startswith("/static/"):
        # Revalidate on every load, so an updated script is never mixed with a stale one.
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def is_open_to_all(request: Request) -> bool:
    """The few addresses that show nothing private and spend nothing. Everything else is locked, new routes too."""
    path = request.scope["path"]
    return (path.startswith("/static/") or path == "/api/local-access"
            or (path == "/healthz" and "deep" not in request.query_params))


def lock_problem(request: Request) -> Optional[str]:
    """Why the app stays shut for this visitor; None when it is open.

    An app of somebody's own (see is_personal) opens only for a browser that
    showed the access code: with the pass, or with the cookie that came with it.
    "elsewhere" and "code" mean the same as in local_problem. An app served to
    others, or in a container, has no lock: it needs a login in front of it.
    Decided once per request, so that a long reply is saved as it was started.
    """
    if not hasattr(request.state, "lock"):
        request.state.lock = _lock_problem(request)
    return request.state.lock


def _lock_problem(request):
    hosts = allowed_hosts()
    if not is_personal(request, hosts):
        return None
    if looks_local(request, hosts, typed=True):
        if (local_access.is_pass(LOCAL_ACCESS_DIR, request.headers.get(PASS_HEADER))
                or local_access.is_chat_cookie(LOCAL_ACCESS_DIR, request.cookies.get(chat_cookie_name(request)))):
            return None
    elif request.method != "GET" or not comes_from_here(request, hosts):
        return "elsewhere"
    # Also for a link on another site: the page that asks for the code goes on by itself if this browser has shown it.
    local_access.code(LOCAL_ACCESS_DIR)  # makes the file, so that the user finds it
    return "code"


def reached_at(request: Request):
    """The address and port the request arrived at, not the ones it names."""
    return tuple(request.scope.get("server") or (None, None))


def chat_cookie_name(request: Request) -> str:
    return f"ds_chats_{reached_at(request)[1]}"  # two copies of the app on one computer do not share it


def locked_answer(request: Request) -> Optional[Response]:
    """What a visitor gets who has not shown the access code, or None when the app is open to them."""
    problem = lock_problem(request)
    if problem is None:
        return None
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        answer = templates.TemplateResponse(request, "locked.html", {"problem": problem, "code_file": CODE_FILE},
                                            status_code=403)
    else:
        answer = JSONResponse({"success": False, "error": LOCKED if problem == "elsewhere" else CODE_NEEDED,
                               "needs": problem, "access_locked": True}, status_code=403)
    answer.headers["Cache-Control"] = "no-store"
    return answer


def session_cookie_options():
    """Cookie settings for HTTPS deployments: SESSION_COOKIE_SECURE and SESSION_MAX_AGE."""
    secure = os.getenv("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes", "on")
    try:
        max_age = int(os.getenv("SESSION_MAX_AGE", str(14 * 24 * 3600)))
    except ValueError:
        logger.warning("SESSION_MAX_AGE is not a number of seconds; using 14 days")
        max_age = 14 * 24 * 3600
    return {"https_only": secure, "max_age": max(60, max_age)}


app.add_middleware(SessionMiddleware, secret_key=session_secret(), **session_cookie_options())
app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts())


def stored_names(messages):
    """Stored names of the files in these messages."""
    return {m["file"]["stored_name"] for m in messages
            if isinstance(m.get("file"), dict) and isinstance(m["file"].get("stored_name"), str)}


class ConversationStore:
    """Chat histories kept on the server, keyed by a random conversation id.

    The session cookie holds only the id, so history no longer has to fit in
    a cookie, and replies saved while a response is streaming are kept.
    Histories live in process memory and are not shared between worker
    processes; SavedChats keeps a copy on disk while saving is on. The
    oldest conversations are dropped past ``max_conversations``, and each
    keeps its last ``max_messages``.
    """

    def __init__(self, max_conversations: int = 1000, max_messages: int = 500):
        self.max_conversations = max_conversations
        self.max_messages = max_messages
        self._items: "OrderedDict[str, list]" = OrderedDict()
        self._shared = set()  # ids of the chats that visitors of an app without a lock wrote
        self._lock = threading.Lock()

    def get(self, conversation_id: str) -> list:
        with self._lock:
            history = self._items.get(conversation_id)
            if history is None:
                return []
            self._items.move_to_end(conversation_id)
            return [dict(m) for m in history]

    def save(self, conversation_id: str, history: list, shared: bool = False) -> None:
        with self._lock:
            if not shared:
                self._shared.discard(conversation_id)
            elif conversation_id not in self._items:  # a private chat never becomes a shared one
                self._shared.add(conversation_id)
            self._items[conversation_id] = [dict(m) for m in history[-self.max_messages:]]
            self._items.move_to_end(conversation_id)
            while len(self._items) > self.max_conversations:
                self._shared.discard(self._items.popitem(last=False)[0])

    def is_shared(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._shared

    def shares_file(self, stored_name: str) -> bool:
        """Whether a file belongs to one of the shared chats."""
        with self._lock:
            return any(stored_name in stored_names(self._items.get(cid, ())) for cid in self._shared)

    def files(self, but_not: str) -> set:
        """Stored names of the files in all chats except one."""
        with self._lock:
            return {name for cid, messages in self._items.items() if cid != but_not for name in stored_names(messages)}

    def has(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._items

    def forget(self, conversation_id: str) -> None:
        with self._lock:
            self._items.pop(conversation_id, None)
            self._shared.discard(conversation_id)


conversations = ConversationStore()
saved_chats = SavedChats(os.getenv("SAVED_CHATS_DIR") or os.path.join(os.getcwd(), "saved_chats"))
saved_chats.remove_leftovers()

def save_chats_env():
    """SAVE_CHATS as True or False, or None when it is not set (Settings decides then)."""
    value = os.getenv("SAVE_CHATS", "").strip().lower()
    return None if not value else value in ("1", "true", "yes", "on")


def can_use_saved_chats(request: Request) -> bool:
    """Whether this visitor may see the saved chats, which are one list for the whole app.

    There are no user accounts, so that is whoever showed the access code. An app
    served to others has no such lock, and there SAVE_CHATS=true opens the list to every visitor.
    """
    if is_personal(request, allowed_hosts()):
        return lock_problem(request) is None
    return save_chats_env() is True


def is_saving_on(request: Request) -> bool:
    forced = save_chats_env()
    wanted = get_config_value("save_chats") is True if forced is None else forced
    return wanted and can_use_saved_chats(request)


def log_failure(what, error):
    """Log an error without its traceback: the text of some errors holds the API key."""
    logger.error("%s: %s: %s", what, type(error).__name__, without_key(str(error)))


local_access = LocalAccess()
LOCAL_ACCESS_DIR = os.getcwd()  # the code is kept where the app was started, like config.json and .env


def local_problem(request: Request) -> Optional[str]:
    """Why this visitor may not touch keys, passwords and real email; None when they may.

    "elsewhere": the request does not come from a page of this app in a
    browser on this computer, or that cannot be told. "code": it looks that
    way, but the code that proves it is missing (see local_access.py).
    """
    if not looks_local(request, allowed_hosts()):
        return "elsewhere"
    if not local_access.is_pass(LOCAL_ACCESS_DIR, request.headers.get(PASS_HEADER)):
        local_access.code(LOCAL_ACCESS_DIR)  # makes the file, so that the user finds it
        return "code"
    return None


class Refused(Exception):
    """A request the app turns down; the message is shown to the user."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.body = status, {"success": False, "error": message, **extra}


@app.exception_handler(Refused)
async def refused(request: Request, exc: Refused):
    return JSONResponse(exc.body, status_code=exc.status)


LOCAL_ONLY = "Keys, passwords and automatic deletion can only be changed on the computer that runs the app."
LOCKED = ("This app opens only in a browser on the computer that runs it. To serve it to others, set ALLOWED_HOSTS "
          "(see the deployment guide).")
CODE_NEEDED = f"Enter the access code first. It is in the file {CODE_FILE}, in the folder the app was started in."
MAX_SETTINGS_BODY = 64 * 1024


def require_local(request: Request):
    problem = local_problem(request)
    if problem:
        raise Refused(403, LOCAL_ONLY if problem == "elsewhere" else CODE_NEEDED, needs=problem)


async def json_object(request: Request) -> dict:
    if not is_json_request(request):
        raise Refused(415, "Expected application/json")
    raw = b""
    async for part in request.stream():
        raw += part
        if len(raw) > MAX_SETTINGS_BODY:
            raise Refused(413, "This is too long.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise Refused(400, "Expected a JSON object")
    return data


class ChatNotFound(Exception):
    """The chat a page asked for was deleted, or is not kept any more."""


@app.exception_handler(ChatNotFound)
async def chat_not_found(request: Request, exc: ChatNotFound):
    return JSONResponse({"success": False, "error": "This chat was deleted or is no longer open. "
                         "Start a new chat to go on."}, status_code=404)


def chat_exists(request: Request, chat_id: str) -> bool:
    if can_use_saved_chats(request):
        return conversations.has(chat_id) or saved_chats.has(chat_id)
    return conversations.is_shared(chat_id)


def may_open_file(request: Request, stored_name: str) -> bool:
    return can_use_saved_chats(request) or conversations.shares_file(stored_name)


def is_someone_elses(request: Request, chat_id: str) -> bool:
    """True for a chat that is there but not for this visitor, even if they know its id."""
    return not chat_exists(request, chat_id) and (conversations.has(chat_id) or saved_chats.has(chat_id))


def open_conversation(request: Request, chat_id: str) -> str:
    """Make ``chat_id`` the conversation of this request and of this browser's next page."""
    request.session["conversation_id"] = request.state.chat_id = chat_id
    return chat_id


def conversation_id(request: Request) -> str:
    """The id of the conversation this request is about, creating one if needed.

    A page names its own chat (``?chat=<id>``), so that two tabs with
    different chats never write into each other's; ``&new=1`` says that the
    page is still empty. Without a name it is the browser session's chat.
    The id is settled once per request: a reply that is still streaming goes
    to the chat it belongs to, whatever is opened meanwhile.
    """
    settled = getattr(request.state, "chat_id", None)
    if settled:
        return settled
    request.session.pop("history", None)  # history used to live in the cookie
    current = request.session.get("conversation_id")
    wanted = request.query_params.get("chat")
    if wanted is None:
        return open_conversation(request, current if current and not is_someone_elses(request, current)
                                 else uuid.uuid4().hex)
    if not is_chat_id(wanted) or is_someone_elses(request, wanted) or not (
            wanted == current or "new" in request.query_params or chat_exists(request, wanted)):
        raise ChatNotFound()
    return open_conversation(request, wanted)


def load_history(request: Request) -> list:
    cid = conversation_id(request)
    if not conversations.has(cid) and can_use_saved_chats(request):
        saved = saved_chats.load(cid)
        if saved:
            conversations.save(cid, saved, shared=not is_personal(request, allowed_hosts()))
    return conversations.get(cid)


def save_history(request: Request, history: list) -> bool:
    """Keep the history, on disk too while saving is on. False if it could not be kept."""
    cid = conversation_id(request)
    if is_someone_elses(request, cid):
        return False  # the owner went on with a visitor's chat while the visitor's reply was still coming
    conversations.save(cid, history, shared=not is_personal(request, allowed_hosts()))
    if history and is_saving_on(request):
        return saved_chats.save(cid, conversations.get(cid))
    return True


def new_user_message(content: str) -> dict:
    """A user message with an id, so its reply can be attached to it later."""
    return {"role": "user", "content": content, "timestamp": now_str(), "id": uuid.uuid4().hex}


def save_reply(request: Request, user_message_id: str, reply: dict) -> bool:
    """Store a reply right after its user message, in the history as it is now.

    The history is read again here rather than reusing the copy taken when
    the request started, so changes made while the model was answering (a
    New Chat, an upload) are kept. If the user message is gone, the
    conversation was reset or edited meanwhile and the reply is dropped.
    """
    history = load_history(request)
    index = next((i for i, m in enumerate(history) if m.get("id") == user_message_id), None)
    if index is None:
        return False
    if index + 1 < len(history) and history[index + 1].get("role") == "assistant":
        history[index + 1] = reply
    else:
        history.insert(index + 1, reply)
    save_history(request, history)
    return True


class AppFiles(StaticFiles):
    """The app's own files, by plain names only.

    On Windows a path with backslashes or a drive names a place outside the
    folder, even another computer, and only looking whether it is allowed would contact it.
    """

    async def get_response(self, path, scope):
        if not re.fullmatch(r"\w[\w.-]*(/\w[\w.-]*)*", path.replace(os.sep, "/"), re.ASCII):
            return JSONResponse({"error": "Not found"}, status_code=404)
        return await super().get_response(path, scope)


templates = Jinja2Templates(directory=TEMPLATES_DIR)
app.mount("/static", AppFiles(directory=STATIC_DIR), name="static")

_static_versions = {}


def static_url(name):
    """URL of a file in static/, with a version taken from its content.

    The version changes whenever the file does, so a browser that cached an
    older copy (from before an update) fetches the new one.
    """
    path = os.path.join(STATIC_DIR, name)
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return f"/static/{name}"
    cached = _static_versions.get(name)
    if not cached or cached[0] != mtime:
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()[:12]
        cached = _static_versions[name] = (mtime, digest)
    return f"/static/{name}?v={cached[1]}"


templates.env.globals["static_url"] = static_url

# Each tool class declares the settings it reads (Tool.settings); everything
# below is derived from those declarations.
from deepseek_wrapper.tools import (  # noqa: E402
    CalculatorTool, DateTimeTool, EmailTool, WeatherTool, WebSearchTool, WolframAlphaTool)
from deepseek_wrapper.tools.base import SettingsRefused, SettingsUnchecked  # noqa: E402
from deepseek_wrapper.tools.email_tool import is_dry_run  # noqa: E402

BUILTIN_TOOL_CLASSES = (DateTimeTool, CalculatorTool)
SETTINGS_TOOL_CLASSES = {cls.name: cls for cls in (WebSearchTool, WeatherTool, WolframAlphaTool, EmailTool)}

# Tools that need no settings (by tool name); always registered and ready.
BUILTIN_TOOLS = {cls.name for cls in BUILTIN_TOOL_CLASSES}

# Tools that need settings: the settings each one reads, and the ones it cannot work without.
TOOL_SETTINGS = {
    name: (set(cls.settings), tuple(key for key, required in cls.settings.items() if required))
    for name, cls in SETTINGS_TOOL_CLASSES.items()
}

# Never sent to the page, only whether they are set.
SECRET_SETTINGS = {"SEARCH_API_KEY", "OPENWEATHERMAP_API_KEY", "WOLFRAM_ALPHA_APP_ID", "EMAIL_PASSWORD"}


def build_tool(kind):
    if kind == "email":
        return EmailTool(template_dir=os.path.abspath(os.getenv("EMAIL_TEMPLATE_DIR") or "./email_templates"))
    return SETTINGS_TOOL_CLASSES[kind]()


def register_configured_tools(client, changed=None):
    """(Re)create each settings-based tool that is configured in the environment.

    With ``changed`` (a set of setting names), only tools that read one of
    them are recreated, so they pick up the new values. Used at startup and
    after Settings saves keys, so both follow the same rules.
    """
    registered = []
    for kind, (reads, required) in TOOL_SETTINGS.items():
        if changed is not None and not (reads & set(changed)):
            continue
        if all(os.getenv(name) for name in required):
            try:
                tool = build_tool(kind)
            except Exception as e:
                # A bad setting disables this tool; it must not stop the app.
                logger.error("Could not set up the %s tool: %s", kind, e)
                continue
            client.register_tool(tool)
            registered.append(kind)
    return registered


NO_API_KEY_MESSAGE = ("No DeepSeek API key is set. Enter it in Settings on the computer that runs the app, "
                      "or set DEEPSEEK_API_KEY and restart.")

# Email runs in dry run mode by default for safety.
# Set EMAIL_DRY_RUN=false to enable actual email sending
os.environ.setdefault("EMAIL_DRY_RUN", "true")


def init_client():
    """Create the DeepSeek client from the current settings and register its tools.

    Raises MissingAPIKeyError when no API key is set.
    """
    global client
    client_config = DeepSeekConfig()
    # Only the host: an address can hold a password, and nothing of a key belongs in a log.
    logger.info("DeepSeek API at %s", urlsplit(client_config.base_url).hostname)
    new_client = DeepSeekClient(client_config)

    # Register the tools that need no settings
    for tool_class in BUILTIN_TOOL_CLASSES:
        new_client.register_tool(tool_class())

    # Register tools that require API keys (if configured)
    register_configured_tools(new_client)
    email_tool = new_client._tool_registry.get_tool("email")
    if email_tool:
        logger.info(f"Email tool registered with template directory: {email_tool.template_dir}")
        logger.info(f"Email tool in dry run mode: {is_dry_run()}")
        logger.info(f"Available email templates: {list(email_tool.templates.keys())}")
    else:
        logger.info("Email tool not registered - missing EMAIL_USERNAME or EMAIL_PASSWORD")

    logger.info(f"Registered tools: {new_client.list_tools()}")
    client = new_client
    return client


# Initialize client with config validation. Without an API key the app still
# starts, and the page asks for the key (see /api/deepseek-key).
client = None
try:
    init_client()
except MissingAPIKeyError:
    logger.warning(NO_API_KEY_MESSAGE)
except Exception as e:
    logger.error(f"Failed to initialize DeepSeek client: {e}")
    raise

def upload_dir():
    """Where uploads are stored: UPLOAD_DIR, or ./uploads in the working directory."""
    return os.path.abspath(os.getenv("UPLOAD_DIR") or os.path.join(os.getcwd(), "uploads"))


def env_file_path():
    """The .env file Settings writes to: the one config.py loads, else ./.env."""
    return find_dotenv(usecwd=True) or os.path.join(os.getcwd(), ".env")


UPLOAD_DIR = upload_dir()
os.makedirs(UPLOAD_DIR, exist_ok=True)


class UploadFiles(StaticFiles):
    """Serve uploads without letting the browser treat them as pages.

    Only files the app stored (see is_stored_upload_name) are served; images
    display inline and everything else is sent as a download.
    """

    async def get_response(self, path, scope):
        request = Request(scope)
        # Also keeps Windows from looking for a file on another computer; see AppFiles.
        if not is_stored_upload_name(path) or not may_open_file(request, path):
            return JSONResponse({"error": "Not found"}, status_code=404)
        response = await super().get_response(path, scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if not is_image(path):
            response.headers["Content-Disposition"] = "attachment"
        return response


app.mount("/uploads", UploadFiles(directory=UPLOAD_DIR), name="uploads")

def upload_max_chars():
    """Most characters of an uploaded file's text sent to the model (UPLOAD_MAX_CHARS)."""
    try:
        value = int(os.getenv("UPLOAD_MAX_CHARS", "20000"))
    except ValueError:
        logger.warning("UPLOAD_MAX_CHARS is not a number; using 20000")
        return 20000
    return max(1, value)


MAX_FILE_CHARS = upload_max_chars()
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Plain-text formats whose text is sent to the model like a .txt file.
TEXT_UPLOAD_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".log",
    ".py", ".ini", ".toml", ".sql",
}
IMAGE_UPLOAD_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
ALLOWED_UPLOAD_EXTENSIONS = TEXT_UPLOAD_EXTENSIONS | IMAGE_UPLOAD_EXTENSIONS | {".pdf", ".doc", ".docx"}


_STORED_UPLOAD_NAME = re.compile(r"[0-9a-f]{32}(\.[a-z]+)")


def is_stored_upload_name(name):
    """True for names /upload gives files (uuid4 hex plus an allowed extension).

    Other files that happen to be in UPLOAD_DIR are never served or deleted.
    """
    match = _STORED_UPLOAD_NAME.fullmatch(name or "")
    return bool(match) and match.group(1) in ALLOWED_UPLOAD_EXTENSIONS


def display_filename(filename):
    """Return only the final path component of a client-supplied filename.

    Used for display. It is never used to build a path on disk.
    """
    name = re.split(r"[\\/]", filename or "")[-1].strip()
    return name[:255] or "upload"


def new_upload_path(filename):
    """Pick a server-generated storage name inside UPLOAD_DIR.

    Returns (stored_name, absolute_path), or None if the extension is not allowed.
    """
    ext = os.path.splitext(display_filename(filename))[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return None
    stored_name = uuid.uuid4().hex + ext
    root = os.path.realpath(UPLOAD_DIR)
    path = os.path.realpath(os.path.join(root, stored_name))
    if os.path.commonpath([root, path]) != root:
        return None
    return stored_name, path

ENV_FILE = env_file_path()

# Settings the web UI may write to .env. Anything else is refused.
SETTABLE_ENV_KEYS = set().union(*(reads for reads, _ in TOOL_SETTINGS.values()))

# Config keys the web UI may change through /api/set-config: their types, and
# the allowed range for numbers.
SETTABLE_CONFIG_KEYS = {"save_chats": (bool,), "temperature": (int, float), "max_tokens": (int, type(None)),
                        "reasoning": (str,)}
CONFIG_RANGES = {"temperature": (0, 2), "max_tokens": (1, MAX_TOKENS_LIMIT)}

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def is_json_request(request: Request) -> bool:
    content_type = request.headers.get("content-type", "")
    return content_type.split(";")[0].strip().lower() == "application/json"


def is_valid_port(value):
    return value.isascii() and value.isdigit() and 1 <= int(value) <= 65535


# Where the email password goes. It was entered for this one place, so a change needs it again.
MAIL_ACCOUNT_DEFAULTS = {"EMAIL_SMTP_SERVER": "smtp.gmail.com", "EMAIL_SMTP_PORT": "587", "EMAIL_USERNAME": ""}


def refuse_settings(changes):
    """Raise Refused when these tool settings cannot be saved. A value of None removes the setting.

    A value set outside .env comes back at the next start, and would then meet
    the other values saved here: an old password and a new server, for example.
    """
    def moved(name):
        default = MAIL_ACCOUNT_DEFAULTS[name]
        old = (os.getenv(name) or default).strip()
        return name in changes and (changes[name] or default).lower() != old.lower()

    outside = sorted(set(changes) & SET_OUTSIDE)
    if any(moved(name) for name in MAIL_ACCOUNT_DEFAULTS) and os.getenv("EMAIL_PASSWORD"):
        if "EMAIL_PASSWORD" in SET_OUTSIDE:
            outside = ["EMAIL_PASSWORD"]
        elif "EMAIL_PASSWORD" not in changes:
            raise Refused(400, "Enter the email password again. The saved one belongs to the mail server, port and "
                               "user name it was entered for, and is never sent anywhere else.",
                          field="EMAIL_PASSWORD")
    if outside:
        raise Refused(409, f"{', '.join(outside)} is set where the app is started, so it can only be changed there.")


def env_line(key, value):
    """The line that stores a value, in a form that reads back as the same value.

    A backslash at the end would hide the closing quote from the parser, which
    then takes the lines after it for a part of the value. Without quotes it is fine.
    """
    quoted = '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    for form in (quoted, value):
        line = f"{key}={form}\n"
        if read_env(line + 'NEXT="x"\n') == {key: value, "NEXT": "x"}:
            return line
    raise UnsafeEnvChange("This value cannot be stored in the .env file. Leave out the backslash at its end.")


class UnsafeEnvChange(ValueError):
    """Writing a setting would change it or another one. The text is shown to the user."""


def read_env(text):
    return dotenv_values(stream=io.StringIO(text), interpolate=False)


def update_env_file(changes):
    """Set settings in the .env file, or remove those whose value is None.

    The other lines, comments included, stay as they are. A setting that is
    already in the file is replaced where it stands; new ones go to the end.
    """
    text = ""
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            text = f.read()
    left = {key: env_line(key, value) for key, value in changes.items() if value is not None}
    output = []
    # The parser that loads the file also splits it, so both agree on what belongs to a setting.
    for line in parse_stream(io.StringIO(text)):
        original = line.original.string
        if line.key not in changes:
            output.append(original if original.endswith("\n") else original + "\n")
            continue
        output.append(original[:len(original) - len(original.lstrip())])  # blank lines above it
        output.append(left.pop(line.key, ""))
    output += left.values()
    wanted = {key: value for key, value in read_env(text).items() if key not in changes}
    wanted.update((key, value) for key, value in changes.items() if value is not None)
    if read_env("".join(output)) != wanted:
        raise UnsafeEnvChange("The .env file has a line that cannot be read, such as one with a missing quote. "
                              "Correct it first; nothing was changed.")
    write_file_atomically(ENV_FILE, output)
    return True


def write_file_atomically(path, lines):
    """Replace ``path`` with ``lines`` so that a crash never leaves it half written.

    The file keeps its permissions; a new file is readable by its owner only,
    since .env holds passwords and keys (on POSIX; Windows does not apply
    these mode bits). The temporary file is always removed on failure.
    """
    path = os.path.realpath(path)
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except FileNotFoundError:
        mode = 0o600
    fd, tmp = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(lines)
            f.flush()
            os.fsync(f.fileno())
        # On Windows a copied read-only bit would make the temp file undeletable.
        os.chmod(tmp, mode | stat.S_IWRITE if os.name == "nt" else mode)
        replace_file(tmp, path)
    except BaseException:
        try:
            os.chmod(tmp, stat.S_IWRITE | stat.S_IREAD)
            os.remove(tmp)
        except OSError:
            pass
        raise

settings_lock = threading.Lock()  # one change at a time to .env, the environment and the client
settings_changes = 0  # counts them, so that a test of older settings does not speak for newer ones
tool_tests = {}  # tool name -> the result of its last test; forgotten when its settings change


def clean_setting(key, value):
    """The text to store for one tool setting ("" when the field is empty), or raise Refused."""
    if value is not None and not isinstance(value, str):
        raise Refused(400, f"Setting(s) must be text: {key}")
    value = (value or "").strip()
    if _CONTROL_CHARS.search(value) or len(value) > 2000 or value != value.encode("utf-8", "ignore").decode():
        raise Refused(400, f"Invalid characters in {key}", field=key)
    if "${" in value:
        # Some dotenv readers expand ${NAME}, which would copy another setting into this one.
        raise Refused(400, f"{key} cannot contain '${{'", field=key)
    if key == "EMAIL_SMTP_PORT" and value and not is_valid_port(value):
        raise Refused(400, "The port must be a number from 1 to 65535.", field=key)
    if key == "EMAIL_ALLOWED_RECIPIENTS":
        entries = [entry.strip() for entry in value.split(",") if entry.strip()]
        wrong = next((e for e in entries if not _RECIPIENT.fullmatch(e)), None)
        if wrong:
            raise Refused(400, f'"{wrong}" is not an email address. Separate several with commas; '
                               "@example.com allows everybody there.", field=key)
        value = ", ".join(entries)
    return value


_RECIPIENT = re.compile(r"[A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def is_configured(kind):
    return all(os.getenv(name) for name in TOOL_SETTINGS[kind][1])


def write_settings(changes):
    """Store tool settings in .env and use them from now on. None removes one. Call it with settings_lock."""
    global settings_changes
    if not changes:
        return
    refuse_settings(changes)
    try:
        update_env_file(changes)
    except OSError as e:
        logger.error("Could not write the .env file (%s)", type(e).__name__)
        raise Refused(409, "Could not write the .env file: it is read-only or open in another program.") from None
    except UnsafeEnvChange as e:
        raise Refused(400, str(e)) from None
    settings_changes += 1
    for key, value in changes.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    for kind, (reads, _) in TOOL_SETTINGS.items():
        if reads & set(changes):
            tool_tests.pop(kind, None)
            if client and client._tool_registry.get_tool(kind) and not is_configured(kind):
                client.unregister_tool(kind)
    if client:
        # Recreate the tools whose settings changed, so they use the new values
        register_configured_tools(client, changed=set(changes))
        logger.info("Tool settings saved. Registered tools: %s", client.list_tools())


@app.post("/save_api_keys")
async def save_api_keys(request: Request):
    """Store tool settings. An empty field leaves the setting as it is."""
    require_local(request)
    data = await json_object(request)
    unknown = sorted(k for k in data if k not in SETTABLE_ENV_KEYS)
    if unknown:
        raise Refused(400, f"Unsupported setting(s): {', '.join(unknown)}")
    changes = {key: clean_setting(key, value) for key, value in data.items()}

    def save():
        with settings_lock:
            write_settings({key: value for key, value in changes.items() if value})

    await asyncio.to_thread(save)
    return JSONResponse({"success": True, "message": "API keys saved successfully"})


def current_tool(kind):
    return (client._tool_registry.get_tool(kind) if client else None) or build_tool(kind)


def test_tool(kind):
    """Ask the tool's service whether its settings work, and remember the answer."""
    tested = None
    try:
        with settings_lock:  # never half old and half new settings, such as an old password with a new server
            tested, tool = settings_changes, current_tool(kind)
        tool.check_settings()
        result = {"state": "works", "message": ""}
    except SettingsRefused as e:
        result = {"state": "refused", "message": str(e)}
    except SettingsUnchecked as e:
        result = {"state": "unchecked", "message": str(e)}
    except Exception as e:
        logger.error("The test of the %s tool failed (%s)", kind, type(e).__name__)
        result = {"state": "unchecked", "message": "The test could not be run."}
    with settings_lock:
        if tested == settings_changes:
            tool_tests[kind] = {**result, "at": time.time()}


def tool_view(kind, details):
    """One tool for Settings: its state, and with ``details`` its settings (of keys only whether they are set)."""
    test = tool_tests.get(kind) or {}
    if not is_configured(kind):
        state = "off"
    elif client and not client._tool_registry.get_tool(kind):
        state, test = "refused", {"message": "One of its settings cannot be used. Check them and save again."}
    else:
        state = test.get("state", "untested")
    view = {"state": state}
    if kind == "email":
        view["sending"] = not is_dry_run()
    if details:
        view.update(message=test.get("message", ""), tested=test.get("at"), fields={
            name: bool(os.getenv(name)) if name in SECRET_SETTINGS else os.getenv(name, "")
            for name in TOOL_SETTINGS[kind][0]})
        view["outside"] = sorted((TOOL_SETTINGS[kind][0] | ({"EMAIL_DRY_RUN"} if kind == "email" else set()))
                                 & SET_OUTSIDE)
    return view


def known_tool(kind):
    if kind not in TOOL_SETTINGS:
        raise Refused(404, "There is no such tool.")
    return kind


@app.post("/api/tools/{kind}")
async def save_and_test_tool(request: Request, kind: str):
    """Store one tool's settings, then ask its service whether they work.

    A key or password left empty stays as it is; any other setting left empty is removed.
    """
    require_local(request)
    reads, required = TOOL_SETTINGS[known_tool(kind)]
    data = await json_object(request)
    if set(data) - reads:
        raise Refused(400, "Unsupported setting(s): " + ", ".join(sorted(set(data) - reads)))
    values = {key: clean_setting(key, value) for key, value in data.items()}

    def save_and_test():
        with settings_lock:
            changes = {key: value or None for key, value in values.items()
                       if (value or key not in SECRET_SETTINGS) and value != os.getenv(key, "")}
            missing = [key for key in required if not (changes[key] if key in changes else os.getenv(key))]
            if missing:
                raise Refused(400, "Something is missing.", field=missing[0])
            write_settings(changes)
        test_tool(kind)
        return tool_view(kind, details=True)

    return JSONResponse({"success": True, "tool": await asyncio.to_thread(save_and_test)})


@app.post("/api/tools/{kind}/test")
async def test_saved_tool(request: Request, kind: str):
    """Ask one tool's service whether the saved settings work."""
    require_local(request)
    if not is_configured(known_tool(kind)):
        raise Refused(409, "This tool is not set up.")
    await asyncio.to_thread(test_tool, kind)
    return JSONResponse({"success": True, "tool": tool_view(kind, details=True)})


@app.delete("/api/tools/{kind}")
async def remove_tool(request: Request, kind: str):
    """Take one tool's keys and other settings out of .env. Email goes back to not sending."""
    require_local(request)
    known_tool(kind)

    def remove():
        with settings_lock:
            changes = {key: None for key in TOOL_SETTINGS[kind][0] if os.getenv(key) is not None}
            if kind == "email" and "EMAIL_DRY_RUN" not in SET_OUTSIDE:
                changes["EMAIL_DRY_RUN"] = "true"
            write_settings(changes)
        return tool_view(kind, details=True)

    return JSONResponse({"success": True, "tool": await asyncio.to_thread(remove)})


@app.post("/api/email-sending")
async def set_email_sending(request: Request):
    """Send the model's emails for real (``{"on": true}``), or only pretend to."""
    require_local(request)
    on = (await json_object(request)).get("on")
    if not isinstance(on, bool):
        raise Refused(400, "on must be true or false")
    if on and not is_configured("email"):
        raise Refused(409, "Set up the email account first.")

    def switch():
        with settings_lock:
            write_settings({"EMAIL_DRY_RUN": "false" if on else "true"})

    await asyncio.to_thread(switch)
    logger.info("Real email sending is now %s", "on" if on else "off")
    return JSONResponse({"success": True, "tool": tool_view("email", details=True)})


@app.post("/api/local-access")
async def prove_local_access(request: Request):
    """Give this browser a pass and a cookie for the access code, the launcher's one-time ticket, or an earlier pass."""
    if not looks_local(request, allowed_hosts()):
        raise Refused(403, LOCAL_ONLY, needs="elsewhere")
    data = await json_object(request)
    if "ticket" in data:
        address, port = reached_at(request)
        if not local_access.use_ticket(LOCAL_ACCESS_DIR, port, data["ticket"], address):
            raise Refused(403, "This link was already used, or is too old. " + CODE_NEEDED, needs="code")
    elif "pass" in data:  # for a new cookie, for example after the browser was closed
        if not local_access.is_pass(LOCAL_ACCESS_DIR, data["pass"]):
            raise Refused(403, CODE_NEEDED, needs="code")
    else:
        code = data.get("code")
        if not local_access.is_code(LOCAL_ACCESS_DIR, code.strip() if isinstance(code, str) else None):
            raise Refused(403, f"That is not the code in {CODE_FILE}.", needs="code")
    given, cookie = local_access.browser_pass(LOCAL_ACCESS_DIR), local_access.chat_cookie(LOCAL_ACCESS_DIR)
    if not given or not cookie:
        raise Refused(500, f"The file {CODE_FILE} cannot be read any more.")
    answer = JSONResponse({"success": True, "pass": given}, headers={"Cache-Control": "no-store"})
    answer.set_cookie(chat_cookie_name(request), cookie, httponly=True, samesite="strict",
                      secure=request.url.scheme == "https")
    return answer


# Create an alias endpoint for compatibility
@app.post("/api/save-api-keys")
async def save_api_keys_compat(request: Request):
    return await save_api_keys(request)

def now_str():
    """The current time as an ISO 8601 UTC timestamp; the page shows it in the reader's time zone."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def is_image(filename):
    return filename.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'))

def render_history(history):
    # Render assistant message content as HTML using markdown
    rendered = []
    for msg in history:
        msg = msg.copy()
        # Ensure all messages have a content field (required by DeepSeek API)
        if "content" not in msg:
            msg["content"] = ""
            
        if msg.get("file"):
            # File upload message
            raw_name = msg["file"]["filename"] or ""
            fname = html.escape(raw_name)
            ctype = html.escape(msg["file"].get("content_type") or "")
            url = html.escape("/uploads/" + quote(msg["file"].get("stored_name") or display_filename(raw_name)))
            stored = msg["file"].get("stored_name")
            if stored and not os.path.isfile(os.path.join(UPLOAD_DIR, os.path.basename(stored))):
                msg["content_html"] = f'{fname} <span class="file-note">(the file is no longer stored)</span>'
            elif is_image(raw_name):
                msg["content_html"] = f'<img src="{url}" alt="{fname}" />'
            else:
                msg["content_html"] = f'<a href="{url}" download>{fname}</a> <span class="file-note">({ctype})</span>'
        elif msg["role"] == "assistant":
            msg["content_html"] = render_markdown(msg["content"])
            if msg.get("reasoning"):
                msg["reasoning_html"] = html.escape(msg["reasoning"])
            msg["notes_html"], msg["usage_html"] = notes_html(msg), usage_html(msg.get("usage"))
        elif msg.get("upload_text"):
            title = html.escape(msg["content"].split("\n", 1)[0].strip("[]").removeprefix("File: "))
            msg["content_html"] = (f'<details class="file-text"><summary>Text of {title} for the model</summary>'
                                   f'<div>{html.escape(msg["content"])}</div></details>')
        else:
            msg["content_html"] = html.escape(msg["content"] or "")
        rendered.append(msg)
    return rendered

# finish_reason values that mean the reply was cut off rather than finished.
TRUNCATED_REASONS = ("length", "content_filter")
TRUNCATED_NOTE = "This reply was cut off before it finished."


def error_html(error, hint=None):
    """The card shown for a failed reply; the page's script makes its button work."""
    return (f'<div class="problem"><strong>{html.escape(error)}</strong>'
            + (f'<p>{html.escape(hint)}</p>' if hint else "")
            + '<button type="button" class="retry-btn">Try again</button></div>')


def notes_html(msg):
    """What is shown under a reply's text: tools used, why it ended early, messages left out."""
    notes = []
    if msg.get("tools"):
        notes.append(tools_used_html(msg["tools"]))
    if msg.get("error"):
        notes.append(error_html(msg["error"], msg.get("error_hint")))
    elif msg.get("stopped"):
        notes.append('<p class="stopped-note">Stopped</p>')
    elif msg.get("truncated"):
        notes.append(f'<p class="stopped-note">{TRUNCATED_NOTE}</p>')
    if msg.get("left_out"):
        notes.append(f'<p class="context-note">{html.escape(context_note(msg["left_out"]))}</p>')
    return "".join(notes)


def tools_used_html(tools):
    """A short "Tools used" line under a reply: each tool, its arguments, and whether it worked."""
    parts = []
    for tool in tools:
        args = ", ".join(f"{k}: {v}" for k, v in (tool.get("arguments") or {}).items())
        mark = {True: "ok", False: "failed"}.get(tool.get("success"), "?")
        parts.append(html.escape(f"{tool.get('name')}({args}) {mark}"))
    return '<p class="tools-used">Tools used: ' + "; ".join(parts) + '</p>'


def usage_text(usage):
    prompt, completion = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
    cached = usage.get("prompt_cache_hit_tokens")
    from_cache = f", {cached:,} from cache" if cached else ""
    return f"{prompt + completion:,} tokens ({prompt:,} in{from_cache}, {completion:,} out)"


def usage_html(usage):
    if not usage:
        return ""
    return '<p class="usage-note">' + html.escape(usage_text(usage)) + '</p>'


def is_upload_message(msg):
    """True for the messages /upload adds: the file itself and its extracted text."""
    return "file" in msg or bool(msg.get("upload_text"))


def max_context_tokens():
    """Rough token budget for the history sent with each request (MAX_CONTEXT_TOKENS)."""
    try:
        return max(1000, int(os.getenv("MAX_CONTEXT_TOKENS", "64000")))
    except ValueError:
        logger.warning("MAX_CONTEXT_TOKENS is not a number; using 64000")
        return 64000


def estimate_tokens(text):
    """A cautious token estimate: about 4 ASCII characters per token, 1 per other character."""
    text = text or ""
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    return (len(text) - non_ascii) // 4 + non_ascii + 4


def valid_time_zone(name):
    """An IANA time zone name from the browser, or None if it is not one."""
    import pytz
    return name if name and name in pytz.all_timezones_set else None


def build_api_messages(history, system_prompt=None, budget=None, user_tz=None):
    """Messages for the API: a system prompt, then the chat history without upload markers.

    Only the newest messages that fit in the token budget (MAX_CONTEXT_TOKENS)
    are sent, so a long conversation does not outgrow the model's context.
    """
    return build_api_messages_counted(history, system_prompt, budget, user_tz)[0]


def build_api_messages_counted(history, system_prompt=None, budget=None, user_tz=None):
    """Like build_api_messages, but also return how many older messages were left out."""
    date_context = get_date_context(user_tz=user_tz) if user_tz else get_date_context()
    if system_prompt:
        system = f"{system_prompt}\n\n{date_context}"
    else:
        system = (
            "You are a helpful AI assistant with real-time awareness. "
            "You can access current date and time information when needed.\n\n"
            f"{date_context}"
        )
    messages = []
    for msg in history:
        # File markers are for display; the extracted text is a separate user message.
        # A reply that failed before any text arrived has nothing to send.
        if msg.get("error") and not msg.get("content"):
            continue
        if "role" in msg and "content" in msg and "file" not in msg:
            messages.append({"role": msg["role"], "content": msg["content"]})
    remaining = (budget or max_context_tokens()) - estimate_tokens(system)
    kept = 0
    for msg in reversed(messages):
        remaining -= estimate_tokens(msg["content"])
        if remaining < 0:
            break
        kept += 1
    left_out = len(messages) - kept
    if left_out:
        logger.info("Leaving out the %d oldest messages to stay within MAX_CONTEXT_TOKENS", left_out)
    return [{"role": "system", "content": system}] + messages[left_out:], left_out


def context_note(left_out):
    """What the page says when older messages were not sent to the model."""
    if left_out == 1:
        return ("The oldest message in this chat was not sent to the model, to stay within its "
                "context limit (MAX_CONTEXT_TOKENS). Start a new chat to begin fresh.")
    return (f"The {left_out:,} oldest messages in this chat were not sent to the model, to stay within "
            "its context limit (MAX_CONTEXT_TOKENS). Start a new chat to begin fresh.")


async def collect_reply(messages):
    """Run a reply to completion (tools included) and return (content, reasoning)."""
    content, reasoning = [], []
    async for event in stream_reply_events(messages):
        if event["type"] == "content":
            content.append(event["text"])
        elif event["type"] == "reasoning":
            reasoning.append(event["text"])
    return "".join(content), "".join(reasoning)


async def chat_page(request: Request, error=None):
    history = load_history(request)
    cid = conversation_id(request)
    rendered = await asyncio.to_thread(render_history, history)
    return templates.TemplateResponse(request, "chat.html", {
        "messages": rendered, "error": error, "needs_api_key": client is None, "chat_id": cid,
        "current_model": client.get_default_model() if client else None,
        "chat_saved": can_use_saved_chats(request) and saved_chats.has(cid)})


@app.get("/", response_class=HTMLResponse)
async def home(request: Request, new: bool = Query(False)):
    """The browser's open chat, or an empty one with ``?new=1``."""
    if new:
        open_conversation(request, uuid.uuid4().hex)
    return await chat_page(request)


@app.get("/c/{chat_id}", response_class=HTMLResponse)
async def open_chat(request: Request, chat_id: str):
    """The page of one chat. The address holds only the chat's random id."""
    if not is_chat_id(chat_id) or not chat_exists(request, chat_id):
        return RedirectResponse("/", status_code=303)
    open_conversation(request, chat_id)
    return await chat_page(request)


@app.post("/chat", response_class=HTMLResponse)
async def chat(request: Request, user_message: str = Form(...)):
    history = load_history(request)
    user_msg = new_user_message(user_message)
    history.append(user_msg)
    save_history(request, history)
    error = hint = None
    reasoning = ""
    left_out = 0
    try:
        # Same messages and model call as /chat/stream, without streaming.
        api_messages, left_out = build_api_messages_counted(history[:-1])
        response, reasoning = await collect_reply(api_messages + [{"role": "user", "content": user_message}])
    except Exception as e:
        response = ""
        error, hint = explain_error(e)
        log_failure("Error in chat", e)
    reply = {"role": "assistant", "content": response, "timestamp": now_str()}
    if left_out:
        reply["left_out"] = left_out
    if error:
        reply.update(stopped=True, error=error, error_hint=hint)
    if reasoning:
        reply["reasoning"] = reasoning
    save_reply(request, user_msg["id"], reply)
    return await chat_page(request, error)

def delete_uploads(history, chat_id=None):
    """Delete the stored files of the chat ``chat_id``, except those another chat shows too (a chat can be imported twice)."""
    root = os.path.realpath(UPLOAD_DIR)
    names = stored_names(history)
    if names:
        names -= conversations.files(but_not=chat_id)
        for other in saved_chats.ids():
            if names and other != chat_id:
                names -= stored_names(saved_chats.load(other) or [])
    for stored in names:
        if os.path.basename(stored) != stored:
            continue
        path = os.path.realpath(os.path.join(root, stored))
        if os.path.commonpath([root, path]) == root:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as e:
                logger.warning("Could not delete upload %s: %s", stored, e)


def purge_old_uploads(now=None):
    """Delete uploads older than UPLOAD_RETENTION_DAYS (default 30; 0 keeps them)."""
    try:
        days = float(os.getenv("UPLOAD_RETENTION_DAYS", "30"))
    except ValueError:
        days = 30.0
    if days <= 0 or not os.path.isdir(UPLOAD_DIR):
        return
    cutoff = (now or datetime.now().timestamp()) - days * 86400
    for entry in os.scandir(UPLOAD_DIR):
        try:
            if is_stored_upload_name(entry.name) and entry.is_file() and entry.stat().st_mtime < cutoff:
                os.remove(entry.path)
        except OSError as e:
            logger.warning("Could not delete old upload %s: %s", entry.name, e)


@app.post("/reset", response_class=HTMLResponse)
async def reset(request: Request):
    """New chat. A saved chat stays saved, with its files; any other is dropped with them."""
    try:
        cid = conversation_id(request)
        if not saved_chats.has(cid):
            delete_uploads(load_history(request), cid)
        conversations.forget(cid)
    except ChatNotFound:
        pass  # already gone, for example deleted in another tab
    # The address asks for the empty chat, not the session cookie: a late answer to the
    # page being left could write the old chat back into that cookie.
    return RedirectResponse("/?new=1", status_code=303)


def chat_retention_env():
    """CHAT_RETENTION_DAYS as a number, or None when it is not set (Settings decides then)."""
    value = os.getenv("CHAT_RETENTION_DAYS", "").strip()
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        logger.warning("CHAT_RETENTION_DAYS is not a number; keeping saved chats")
        return 0.0


def chat_retention_days():
    """Days a saved chat is kept after its last change; 0, the default, is forever."""
    days = chat_retention_env()
    return float(get_config_value("chat_retention_days")) if days is None else days


def delete_saved_chat(chat_id):
    """Delete a saved chat everywhere: its file, its copy in memory and its uploads."""
    messages = saved_chats.delete(chat_id)
    if messages is None:
        return False
    in_memory = conversations.get(chat_id)
    conversations.forget(chat_id)
    delete_uploads(messages + in_memory, chat_id)
    return True


def list_saved_chats():
    days = chat_retention_days()
    for chat_id in saved_chats.older_than(days) if days else []:
        try:
            delete_saved_chat(chat_id)
        except OSError as e:
            logger.warning("Could not delete the expired chat %s (%s)", chat_id, type(e).__name__)
    return saved_chats.summaries()


SAVED_CHATS_REFUSED = "Saved chats can only be used on the computer that runs the app."


@app.get("/api/conversations")
async def list_conversations(request: Request):
    """The saved chats (newest first), whether saving is on, and where they are stored."""
    if not can_use_saved_chats(request):
        return JSONResponse({"success": True, "available": False, "saving": False, "conversations": []})
    chats = await asyncio.to_thread(list_saved_chats)
    return JSONResponse({"success": True, "available": True, "saving": is_saving_on(request),
                         "locked": save_chats_env() is not None, "folder": saved_chats.folder,
                         "retention_days": chat_retention_days(),
                         "retention_locked": chat_retention_env() is not None, "conversations": chats})


RETENTION_CHOICES = (0, 30, 90, 365)


@app.get("/api/chat-retention")
async def preview_chat_retention(request: Request, days: int = Query(...)):
    """How many saved chats would be deleted now if they were kept for this many days."""
    require_local(request)
    if days not in RETENTION_CHOICES:
        raise Refused(400, "Choose one of: " + ", ".join(map(str, RETENTION_CHOICES)))
    old = await asyncio.to_thread(saved_chats.older_than, days) if days else []
    return JSONResponse({"success": True, "would_delete": len(old)})


@app.post("/api/chat-retention")
async def set_chat_retention(request: Request):
    """Delete old chats by themselves from now on, or stop doing so (``{"days": 0}``).

    ``would_delete`` is the number the user agreed to. If more chats have
    become that old since, nothing changes and the new number is returned.
    """
    require_local(request)
    data = await json_object(request)
    days = data.get("days")
    if isinstance(days, bool) or days not in RETENTION_CHOICES:
        raise Refused(400, "Choose one of: " + ", ".join(map(str, RETENTION_CHOICES)))
    if chat_retention_env() is not None:
        raise Refused(409, "CHAT_RETENTION_DAYS is set where the app is started, so it can only be changed there.")

    def switch():
        old = len(saved_chats.older_than(days)) if days else 0
        agreed = data.get("would_delete")
        if old and (isinstance(agreed, bool) or agreed != old):
            raise Refused(409, "The number of old chats has changed. Look again before you switch this on.",
                          would_delete=old)
        if not update_config("chat_retention_days", days):
            raise Refused(500, "The setting could not be saved. Nothing was deleted.")
        before = len(saved_chats.ids())
        list_saved_chats()
        return before - len(saved_chats.ids())

    deleted = await asyncio.to_thread(switch)
    leave_deleted_chat(request)
    return JSONResponse({"success": True, "days": days, "deleted": deleted})


def leave_deleted_chat(request: Request):
    """If this browser's open chat was just deleted, give its next page a new one."""
    current = request.session.get("conversation_id")
    if current and not chat_exists(request, current):
        request.session.pop("conversation_id")


@app.delete("/api/conversations/{chat_id}")
async def delete_conversation(request: Request, chat_id: str):
    """Delete one saved chat and the files uploaded to it."""
    if not can_use_saved_chats(request):
        return JSONResponse({"success": False, "error": SAVED_CHATS_REFUSED}, status_code=403)
    try:
        if not await asyncio.to_thread(delete_saved_chat, chat_id):
            raise ChatNotFound()
    except OSError as e:
        logger.error("Could not delete chat %s (%s)", chat_id, type(e).__name__)
        return JSONResponse({"success": False, "error": "The chat's file could not be deleted. "
                             "Is it open in another program?"}, status_code=409)
    leave_deleted_chat(request)
    return JSONResponse({"success": True})


@app.delete("/api/conversations")
async def delete_all_conversations(request: Request):
    """Delete every saved chat and the files uploaded to them."""
    if not can_use_saved_chats(request):
        return JSONResponse({"success": False, "error": SAVED_CHATS_REFUSED}, status_code=403)

    def delete_all():
        deleted = failed = 0
        for chat_id in saved_chats.ids():
            try:
                deleted += delete_saved_chat(chat_id)
            except OSError as e:
                failed += 1
                logger.error("Could not delete chat %s (%s)", chat_id, type(e).__name__)
        saved_chats.remove_leftovers()
        return deleted, failed

    deleted, failed = await asyncio.to_thread(delete_all)
    leave_deleted_chat(request)
    if failed:
        return JSONResponse({"success": False, "deleted": deleted, "error": f"{failed} of the chats could not be "
                             "deleted. Are their files open in another program?"}, status_code=409)
    return JSONResponse({"success": True, "deleted": deleted})

def extraction_warning(filename):
    """Explain why no text was read from an uploaded document, if it is a known cause."""
    ext = os.path.splitext(filename)[1].lower()
    if (ext == ".pdf" and PdfReader is None) or (ext == ".docx" and open_docx is None):
        return 'Text extraction for this file type is not installed: pip install "deepseek-wrapper[files]"'
    if ext == ".doc":
        return "Text cannot be read from .doc files; save the file as .docx or PDF."
    if ext in IMAGE_UPLOAD_EXTENSIONS:
        return "The model cannot read images; only the file name is shared with it."
    if ext in TEXT_UPLOAD_EXTENSIONS | {".pdf", ".docx"}:
        return ("No text could be read from this file (for example a scanned or protected PDF), "
                "so the model cannot see its contents.")
    return None


_TEXT_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"),
)


def decode_text(data):
    """Decode an uploaded text file: by its BOM, else UTF-8, else Windows-1252.

    Returns (text, note); note says when the fallback was used, since some
    characters may then be wrong.
    """
    for bom, encoding in _TEXT_BOMS:
        if data.startswith(bom):
            return data.decode(encoding, errors="replace").replace("\x00", ""), None
    try:
        return data.decode("utf-8").replace("\x00", ""), None
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace").replace("\x00", "")
        return text, "The file is not UTF-8; it was read as Windows-1252, so some characters may be wrong."


def read_pdf_text(file_path, enough_chars):
    """Text of a PDF's pages, stopping once there is more than enough_chars.

    Returns (text, complete): complete is False when pages were left unread.
    """
    with open(file_path, 'rb') as f:
        reader = PdfReader(f)
        pages, total = [], 0
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ''
            pages.append(text)
            total += len(text) + 1
            if total > enough_chars and number < len(reader.pages):
                return '\n'.join(pages), False
        return '\n'.join(pages), True


def extract_upload(file_path):
    """(text, note, complete) for an uploaded file; complete is False when reading stopped early."""
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext in TEXT_UPLOAD_EXTENSIONS:
            with open(file_path, 'rb') as f:
                return (*decode_text(f.read()), True)
        elif ext == '.pdf' and PdfReader:
            text, complete = read_pdf_text(file_path, MAX_FILE_CHARS)
            return text, None, complete
        elif ext == '.docx' and open_docx:
            doc = open_docx(file_path)
            return '\n'.join(p.text for p in doc.paragraphs), None, True
        else:
            return None, None, True
    except Exception as e:
        logger.error("Failed to extract text from %s: %s", os.path.basename(file_path), e, exc_info=True)
        return None, None, True


def store_upload(data, file_location):
    """Blocking part of /upload, run in a worker thread: clean up, write, extract."""
    purge_old_uploads()
    with open(file_location, "wb") as f:
        f.write(data)
    return extract_upload(file_location)

@app.post("/upload")
async def upload_file(file: UploadFile = File(...), request: Request = None):
    original_name = display_filename(file.filename)
    target = new_upload_path(original_name)
    if target is None:
        return JSONResponse({"error": "File type not allowed"}, status_code=400)
    if request is not None:
        conversation_id(request)  # refuse a deleted chat before storing its file
    stored_name, file_location = target
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse({"error": "File too large"}, status_code=413)
    # Writing and parsing (PDF, DOCX) can take seconds: keep it off the event loop.
    extracted_text, note, complete = await asyncio.to_thread(store_upload, data, file_location)
    warning = note or (extraction_warning(stored_name) if not extracted_text else None)
    truncated = bool(extracted_text) and len(extracted_text) > MAX_FILE_CHARS
    # Add file message to chat history if session is available
    if request is not None:
        history = load_history(request)
        history.append({
            "role": "user",
            "content": "",  # Add empty content field for API compatibility
            "file": {"filename": original_name, "stored_name": stored_name, "content_type": file.content_type},
            "timestamp": now_str()
        })
        # Inject extracted text as a user message if available
        if extracted_text:
            content = f"[File: {original_name}]\n\n{extracted_text[:MAX_FILE_CHARS]}"
            if truncated:
                # Tell the model it has only part of the file.
                if complete:
                    content += (f"\n\n[Truncated: this is the first {MAX_FILE_CHARS:,} of "
                                f"{len(extracted_text):,} characters of the file.]")
                else:
                    content += (f"\n\n[Truncated: this is the first {MAX_FILE_CHARS:,} "
                                "characters of a longer file.]")
            history.append({
                "role": "user",
                "content": content,
                "upload_text": True,  # the file's text, not something the user typed
                "timestamp": now_str()
            })
        save_history(request, history)
    return JSONResponse({
        "filename": original_name,
        "url": f"/uploads/{stored_name}",
        "content_type": file.content_type,
        "extracted": bool(extracted_text),
        "truncated": truncated,
        "warning": warning,
    })

# What each reasoning level adds to a request. "high" is what DeepSeek does by itself, so it adds
# nothing, and other servers that speak the same API are not sent words they may not know.
REASONING_OPTIONS = {
    "off": {"thinking": {"type": "disabled"}},
    "low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "high": {},
    "max": {"thinking": {"type": "enabled"}, "reasoning_effort": "max"},
}


async def stream_reply_events(messages):
    """Stream the model's reply as events, running registered tools when asked."""
    if client is None:
        raise MissingAPIKeyError(NO_API_KEY_MESSAGE)
    config = load_config()
    options = {"model": client.get_default_model(), "temperature": float(config["temperature"]),
               "max_tokens": config["max_tokens"] and int(config["max_tokens"]),
               **REASONING_OPTIONS[config["reasoning"]]}
    if client.list_tools():
        async for event in client.async_chat_completion_stream_with_tools(messages, **options):
            yield event
    else:
        async for event in client.async_chat_completion_stream_events(messages, **options):
            yield event


# Longest message or system prompt the chat stream accepts (the same as an imported message).
MAX_MESSAGE_CHARS = 200_000
# Largest POST /chat/stream body: a message and a system prompt at their limits, JSON-escaped.
MAX_STREAM_BODY_BYTES = 4 * 1024 * 1024


class ChatStreamRequest(BaseModel):
    """JSON body of POST /chat/stream."""

    user_message: Optional[str] = Field(None, max_length=MAX_MESSAGE_CHARS)
    system_prompt: Optional[str] = Field(None, max_length=MAX_MESSAGE_CHARS)
    regenerate: bool = False
    edit: bool = False
    tz: Optional[str] = Field(None, max_length=100)


@app.post("/chat/stream")
async def chat_stream(request: Request):
    """Stream chat responses using Server-Sent Events.

    The message and system prompt arrive in a JSON body, never in the URL,
    so they stay out of access logs, proxy logs and browser history. Only
    ``application/json`` is accepted, which a plain HTML form on another site
    cannot send.
    """
    if not is_json_request(request):
        return JSONResponse({"error": "Expected application/json"}, status_code=415)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_STREAM_BODY_BYTES:
        return JSONResponse({"error": "The message is too long"}, status_code=413)
    raw = await request.body()
    if len(raw) > MAX_STREAM_BODY_BYTES:
        return JSONResponse({"error": "The message is too long"}, status_code=413)
    try:
        body = ChatStreamRequest.model_validate_json(raw or b"{}")
    except ValidationError as exc:
        too_long = any(e.get("type") == "string_too_long" for e in exc.errors())
        error = (f"The message is longer than {MAX_MESSAGE_CHARS:,} characters" if too_long
                 else "Expected a JSON object with user_message, system_prompt, regenerate, edit and tz")
        return JSONResponse({"error": error}, status_code=400)
    return await open_chat_stream(request, body)


async def open_chat_stream(request: Request, body: ChatStreamRequest):
    """Answer ``body`` as a Server-Sent Events stream.

    ``regenerate=true`` drops the last exchange and answers its user message
    again; ``edit=true`` replaces the last user message with ``user_message``
    (dropping the reply to it) and answers that.
    """
    user_message, system_prompt = body.user_message, body.system_prompt
    regenerate, edit, tz = body.regenerate, body.edit, body.tz
    try:
        history = load_history(request)
        if regenerate or edit:
            last_user = next((i for i in range(len(history) - 1, -1, -1)
                              if history[i].get("role") == "user" and not is_upload_message(history[i])), None)
            if last_user is None:
                return JSONResponse({"error": "There is no message to regenerate or edit"}, status_code=400)
            if regenerate:
                user_message = history[last_user]["content"]
            elif not user_message:
                return JSONResponse({"error": "No message provided"}, status_code=400)
            # Drop the exchange being redone, but keep files uploaded after it:
            # the page still shows them and the model should still see them.
            history = history[:last_user] + [m for m in history[last_user + 1:] if is_upload_message(m)]
        elif not user_message:
            if history and history[-1]["role"] == "user":
                # Answer the unanswered message; it is added back below, so drop it here.
                user_message = history[-1]["content"]
                history = history[:-1]
            else:
                return JSONResponse({"error": "No message provided"}, status_code=400)
        
        formatted_history, left_out = build_api_messages_counted(history, system_prompt,
                                                                  user_tz=valid_time_zone(tz))
        logger.debug("chat_stream: sending %d messages to the API", len(formatted_history))
        # Add the current user message
        user_msg = new_user_message(user_message)
        formatted_history.append({"role": "user", "content": user_message})
        # Add to session history with timestamp
        history.append(user_msg)
        saved = save_history(request, history)

        def store_reply(msg):
            """Save the assistant reply after this request's user message."""
            save_reply(request, user_msg["id"], msg)

        received = {"type": "user_msg_received", "message": user_msg}
        if is_saving_on(request):
            received["saved"] = saved

        async def event_generator():
            yield f"data: {json.dumps(received)}\n\n"
            assistant_msg = {"role": "assistant", "content": "", "timestamp": now_str()}
            yield f"data: {json.dumps({'type': 'assistant_msg_start', 'message': assistant_msg})}\n\n"
            if left_out:
                trimmed = {'type': 'context_trimmed', 'left_out': left_out, 'note': context_note(left_out)}
                yield f"data: {json.dumps(trimmed)}\n\n"
            collected_content = []
            collected_reasoning = []
            saved = False
            try:
                stopped = False
                finish_reason = None
                tools_used = []
                usage = {}
                async for event in stream_reply_events(formatted_history):
                    # The browser closed the stream (Stop button, reload): stop asking
                    # the API for more and keep what has arrived so far.
                    if await request.is_disconnected():
                        stopped = True
                        break
                    if event["type"] == "tool_call":
                        tools_used.append({"name": event["name"], "arguments": event.get("arguments") or {},
                                           "success": None})
                        yield f"data: {json.dumps({'type': 'tool_call', 'name': event['name']})}\n\n"
                        continue
                    if event["type"] == "tool_result":
                        for used in reversed(tools_used):
                            if used["name"] == event["name"] and used["success"] is None:
                                used["success"] = bool(event.get("success"))
                                break
                        continue
                    if event["type"] == "reasoning":
                        collected_reasoning.append(event["text"])
                        yield f"data: {json.dumps({'type': 'reasoning_chunk', 'chunk': event['text']})}\n\n"
                        continue
                    if event["type"] == "finish":
                        finish_reason = event["reason"]
                        continue
                    if event["type"] == "usage":
                        # Summed over tool rounds: each round is a separate request.
                        for field in ("prompt_tokens", "completion_tokens", *CACHE_USAGE_FIELDS):
                            if field in event:
                                usage[field] = usage.get(field, 0) + event[field]
                        continue
                    if event["type"] != "content":
                        continue
                    content_chunk = event["text"]
                    collected_content.append(content_chunk)
                    yield f"data: {json.dumps({'type': 'content_chunk', 'chunk': content_chunk})}\n\n"

                complete_content = ''.join(collected_content)
                reasoning = ''.join(collected_reasoning)
                complete_msg = {"role": "assistant", "content": complete_content, "timestamp": now_str()}
                if reasoning:
                    # Kept for display only; chat_stream never sends it back to the API.
                    complete_msg["reasoning"] = reasoning
                if tools_used:
                    complete_msg["tools"] = tools_used
                if usage:
                    complete_msg["usage"] = usage
                if left_out:
                    complete_msg["left_out"] = left_out
                if stopped:
                    complete_msg["stopped"] = True
                elif finish_reason in TRUNCATED_REASONS:
                    # Cut off by the token limit or a content filter, not finished.
                    complete_msg["truncated"] = finish_reason
                    logger.info("chat_stream: reply cut off (finish_reason=%s)", finish_reason)
                logger.debug("chat_stream: reply %s (%d chars, %d reasoning chars)",
                             "stopped" if stopped else "complete", len(complete_msg["content"]), len(reasoning))
                store_reply(complete_msg)
                saved = True
                if not stopped:
                    # Send the server's rendering so the reply looks the same after a reload.
                    content_html = await asyncio.to_thread(render_markdown, complete_msg["content"])
                    done = {"type": "complete", "message": complete_msg, "content_html": content_html,
                            "notes_html": notes_html(complete_msg), "usage_html": usage_html(usage)}
                    yield f"data: {json.dumps(done)}\n\n"
            except Exception as e:
                error, hint = explain_error(e)
                log_failure("chat_stream: error while streaming the reply", e)
                # Keep what arrived before the error; the error is shown, not sent to the model.
                failed = {"role": "assistant", "content": ''.join(collected_content),
                          "timestamp": now_str(), "stopped": True, "error": error, "error_hint": hint}
                if left_out:
                    failed["left_out"] = left_out
                if collected_reasoning:
                    failed["reasoning"] = ''.join(collected_reasoning)
                store_reply(failed)
                saved = True
                yield f"data: {json.dumps({'type': 'error', 'error': error, 'hint': hint})}\n\n"
            finally:
                # The response was canceled mid-stream (client gone): keep the partial reply.
                if not saved and (collected_content or collected_reasoning):
                    partial = {"role": "assistant", "content": ''.join(collected_content),
                               "timestamp": now_str(), "stopped": True}
                    if collected_reasoning:
                        partial["reasoning"] = ''.join(collected_reasoning)
                    store_reply(partial)
        return StreamingResponse(event_generator(), media_type="text/event-stream")
    except ChatNotFound:
        raise
    except Exception as e:
        log_failure("chat_stream", e)
        return JSONResponse({"error": without_key(str(e))}, status_code=500)

def export_markdown(history):
    """The conversation as Markdown: raw message text, reasoning, file names and ISO times."""
    lines = [f"# DeepSeek Wrapper conversation ({now_str()})", ""]
    for msg in history:
        role = "User" if msg.get("role") == "user" else "Assistant"
        if msg.get("upload_text"):
            continue  # the file's text; the file itself is listed below
        heading = f"## {role} ({msg.get('timestamp', '')})"
        if msg.get("file"):
            lines += [heading, "", f"[File: {msg['file'].get('filename', '')}]", "", "---", ""]
            continue
        lines += [heading, ""]
        if msg.get("reasoning"):
            lines += ["<details><summary>Reasoning</summary>", "", msg["reasoning"], "", "</details>", ""]
        lines += [msg.get("content", ""), ""]
        if msg.get("error"):
            lines += [f"*Error: {' '.join(filter(None, (msg['error'], msg.get('error_hint'))))}*", ""]
        lines += ["---", ""]
    return "\n".join(lines)


MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_MESSAGES = 2000
MAX_IMPORT_TEXT = 200_000


class ConversationImportError(ValueError):
    """An imported conversation that cannot be used; its message is shown to the user."""


def _text(value, field, limit=MAX_IMPORT_TEXT, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise ConversationImportError(f"{field} must be text of at most {limit:,} characters")
    return value


def _count(value, field):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConversationImportError(f"{field} must be a whole number")
    return value


def clean_imported_message(raw, index, may_open):
    """Rebuild one exported message from the fields the app uses, or raise ConversationImportError.

    Returns None for an upload whose stored file is gone, or that this visitor
    may not open (``may_open``): naming a file must not be a way to get at it.
    """
    where = f"message {index + 1}"
    if not isinstance(raw, dict):
        raise ConversationImportError(f"{where} is not an object")
    role = raw.get("role")
    if role not in ("user", "assistant"):
        raise ConversationImportError(f"{where}: role must be user or assistant")
    msg = {"role": role, "content": _text(raw.get("content") or "", f"{where} content", required=True)}
    timestamp = _text(raw.get("timestamp"), f"{where} timestamp", limit=64)
    msg["timestamp"] = timestamp or now_str()
    if role == "user":
        msg["id"] = uuid.uuid4().hex
        if raw.get("upload_text") is True:
            msg["upload_text"] = True
        if raw.get("file") is not None:
            file = raw["file"]
            if not isinstance(file, dict):
                raise ConversationImportError(f"{where}: file must be an object")
            stored = file.get("stored_name")
            path = os.path.join(UPLOAD_DIR, stored) if is_stored_upload_name(stored) else None
            if not path or not may_open(stored) or not os.path.isfile(path):
                return None  # the file is not here any more
            msg["file"] = {"filename": display_filename(_text(file.get("filename"), f"{where} filename", 255)),
                           "stored_name": stored,
                           "content_type": _text(file.get("content_type"), f"{where} content type", 255) or ""}
        return msg
    for field in ("reasoning", "error", "error_hint"):
        value = _text(raw.get(field), f"{where} {field}")
        if value:
            msg[field] = value
    if raw.get("stopped") is True:
        msg["stopped"] = True
    if raw.get("truncated") in TRUNCATED_REASONS:
        msg["truncated"] = raw["truncated"]
    if raw.get("left_out") is not None:
        msg["left_out"] = _count(raw["left_out"], f"{where} left_out")
    if raw.get("usage") is not None:
        usage = raw["usage"]
        if not isinstance(usage, dict):
            raise ConversationImportError(f"{where}: usage must be an object")
        msg["usage"] = {k: _count(usage.get(k, 0), f"{where} {k}") for k in ("prompt_tokens", "completion_tokens")}
        for k in CACHE_USAGE_FIELDS:
            if usage.get(k) is not None:
                msg["usage"][k] = _count(usage[k], f"{where} {k}")
    if raw.get("tools") is not None:
        tools = raw["tools"]
        if not isinstance(tools, list) or len(tools) > 50:
            raise ConversationImportError(f"{where}: tools must be a list")
        msg["tools"] = []
        for tool in tools:
            if not isinstance(tool, dict):
                raise ConversationImportError(f"{where}: each tool must be an object")
            args = tool.get("arguments") or {}
            if not isinstance(args, dict) or not all(
                    isinstance(k, str) and isinstance(v, (str, int, float, bool)) for k, v in args.items()):
                raise ConversationImportError(f"{where}: tool arguments must be simple values")
            msg["tools"].append({"name": _text(tool.get("name"), f"{where} tool name", 100, required=True),
                                 "arguments": {k: (_text(v, f"{where} tool argument", 2000) if isinstance(v, str)
                                                   else v) for k, v in args.items()},
                                 "success": tool.get("success") if isinstance(tool.get("success"), bool) else None})
    return msg


@app.post("/api/import")
async def import_conversation(request: Request):
    """Open a conversation exported as JSON (GET /api/export?format=json).

    It replaces the open chat, unless that one is saved: then it becomes a chat of its own.
    """
    if not is_json_request(request):
        return JSONResponse({"success": False, "error": "Expected application/json"}, status_code=415)
    body = await request.body()
    if len(body) > MAX_IMPORT_BYTES:
        return JSONResponse({"success": False, "error": "The file is larger than 5 MB"}, status_code=413)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return JSONResponse({"success": False, "error": "The file is not valid JSON"}, status_code=400)
    if not isinstance(data, list) or not data:
        return JSONResponse({"success": False, "error": "Expected a conversation exported as JSON (a list of "
                             "messages)"}, status_code=400)
    if len(data) > MAX_IMPORT_MESSAGES:
        return JSONResponse({"success": False, "error": f"At most {MAX_IMPORT_MESSAGES:,} messages can be "
                             "imported"}, status_code=400)
    try:
        cleaned = [clean_imported_message(raw, i, lambda name: may_open_file(request, name))
                   for i, raw in enumerate(data)]
    except ConversationImportError as e:
        return JSONResponse({"success": False, "error": without_key(str(e))}, status_code=400)
    history = [m for m in cleaned if m is not None]
    if saved_chats.has(conversation_id(request)):
        open_conversation(request, uuid.uuid4().hex)
    save_history(request, history)
    return JSONResponse({"success": True, "messages": len(history),
                         "missing_files": sum(1 for m in cleaned if m is None)})


@app.get("/api/export")
async def export_conversation(request: Request, format: str = Query("md")):
    """Download this browser's conversation as Markdown (format=md) or JSON (format=json)."""
    history = load_history(request)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H-%M-%S")
    if format == "json":
        body, media, ext = json.dumps(history, ensure_ascii=False, indent=2), "application/json", "json"
    elif format == "md":
        body, media, ext = export_markdown(history), "text/markdown; charset=utf-8", "md"
    else:
        return JSONResponse({"success": False, "error": "format must be md or json"}, status_code=400)
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="deepseek-wrapper-export-{stamp}.{ext}"'})


def no_api_key_response():
    """The answer of routes that need the DeepSeek client while no API key is set."""
    return JSONResponse({"success": False, "error": NO_API_KEY_MESSAGE, "needs_api_key": True}, status_code=503)


key_check = {}  # what is known of the key in use: state, and after a check its balance and when


def ask_about_key(deepseek):
    """What DeepSeek says about a client's key: "works", "refused" or "unchecked", and the balance.

    Asks for the model list and the balance. Neither is a model call.
    """
    try:
        deepseek._fetch_models()
    except DeepSeekAPIError as e:
        refused = isinstance(e, DeepSeekAuthError) or e.status_code in (401, 403)
        return {"state": "refused" if refused else "unchecked", "balance": None, "at": time.time()}
    except Exception as e:  # no connection
        logger.warning("The key could not be checked (%s)", type(e).__name__)
        return {"state": "unchecked", "balance": None, "at": time.time()}
    balance = None
    try:
        info = deepseek.account_balance()
        if info:
            balance = " and ".join(f"{float(b['total_balance']):,.2f} {str(b['currency'])[:3]}"
                                   for b in info["balance_infos"])
    except (DeepSeekAPIError, KeyError, TypeError, ValueError, AttributeError):
        pass  # other servers may not have this address
    except Exception as e:
        logger.warning("The balance could not be read (%s)", type(e).__name__)
    return {"state": "works", "balance": balance or None, "at": time.time()}


def key_source():
    """Where the key in use comes from: "outside" the app, "env_file", "config" or None."""
    if client is None:
        return None
    if "DEEPSEEK_API_KEY" in SET_OUTSIDE:
        return "outside"
    return "env_file" if os.getenv("DEEPSEEK_API_KEY") else "config"


def key_view(details):
    if client is None:
        return {"state": "none"}
    # Loading the model list already showed whether DeepSeek takes the key.
    learned = "refused" if client.key_refused else "works" if client.models_from_api else None
    known = key_check if key_check.get("state") in ("works", "refused") and learned in (None, key_check["state"]) else {
        "state": learned or key_check.get("state", "untested")}
    if not details:
        return {"state": known["state"]}
    return {**known, "source": key_source()}


@app.post("/api/deepseek-key/check")
async def check_deepseek_key(request: Request):
    """Ask DeepSeek whether the key in use works and what is left on the account."""
    require_local(request)
    if client is None:
        return no_api_key_response()
    asked = client
    result = await asyncio.to_thread(ask_about_key, asked)
    if asked is client:  # otherwise the key was replaced meanwhile, and that one was tested
        if result["state"] != "unchecked":
            client.key_refused = result["state"] == "refused"
        key_check.clear()
        key_check.update(result)
    return JSONResponse({"success": True, "key": key_view(details=True)})


@app.post("/api/deepseek-key")
async def set_deepseek_key(request: Request):
    """Test a DeepSeek API key, and use it only when DeepSeek accepts it.

    Until then, and when anything goes wrong, the key in use stays.
    """
    require_local(request)
    data = await json_object(request)
    if "DEEPSEEK_API_KEY" in SET_OUTSIDE:
        raise Refused(409, "DEEPSEEK_API_KEY is set where the app is started, so it can only be changed there.")
    key = data.get("api_key")
    if not isinstance(key, str) or not key.strip():
        raise Refused(400, "Enter an API key")
    key = key.strip()
    if len(key) > 512 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key) or "${" in key:
        raise Refused(400, "That does not look like an API key")

    def test_and_replace():
        with settings_lock:
            kept = " The key you had is still in use." if client else ""
            with DeepSeekClient(DeepSeekConfig(api_key=key)) as candidate:
                result = ask_about_key(candidate)
            if result["state"] == "refused":
                raise Refused(400, "DeepSeek refused this key, so it was not saved. It may be incomplete or "
                                   "revoked." + kept)
            if result["state"] == "unchecked":
                raise Refused(502, "DeepSeek could not be asked about this key, so it was not saved. "
                                   "Try again." + kept)
            use_deepseek_key(key)
            key_check.clear()
            key_check.update(result)

    await asyncio.to_thread(test_and_replace)
    logger.info("DeepSeek API key saved from Settings")
    return JSONResponse({"success": True, "key": key_view(details=True)})


def use_deepseek_key(key):
    """Start a client with the key and store it in .env. If either fails, everything is as before."""
    global client
    before, variable = client, os.environ.get("DEEPSEEK_API_KEY")
    try:
        os.environ["DEEPSEEK_API_KEY"] = key
        init_client()
        update_env_file({"DEEPSEEK_API_KEY": key})
    except Exception as e:
        client = before
        if variable is None:
            os.environ.pop("DEEPSEEK_API_KEY", None)
        else:
            os.environ["DEEPSEEK_API_KEY"] = variable
        logger.error("The new DeepSeek key could not be put to use (%s)", type(e).__name__)
        if isinstance(e, UnsafeEnvChange):
            raise Refused(400, str(e)) from None
        if isinstance(e, OSError):
            raise Refused(409, "Could not write the .env file: it is read-only or open in another program. "
                               "The key was not changed.") from None
        raise Refused(500, "The key could not be put to use, so it was not changed.") from None


@app.get("/api/settings")
async def get_settings(request: Request):
    """What the Settings page shows. Keys and passwords are never part of it."""
    problem = local_problem(request)
    config = load_config()
    return JSONResponse({
        "success": True, "version": package_version(), "needs": problem,
        "config": {key: config[key] for key in ("temperature", "max_tokens", "reasoning")},
        "defaults": {key: DEFAULT_CONFIG[key] for key in ("temperature", "max_tokens", "reasoning")},
        "default_model": DeepSeekConfig.DEFAULT_MODEL,
        "key": key_view(details=problem is None),
        "tools": {kind: tool_view(kind, details=problem is None) for kind in TOOL_SETTINGS},
    }, headers={"Cache-Control": "no-store"})


def package_version():
    """The deepseek-wrapper version, or "unknown"."""
    # A source tree knows its own version; what an earlier install left behind may be older.
    setup = os.path.join(os.path.dirname(__file__), "..", "..", "setup.py")
    try:
        with open(setup, encoding="utf-8") as f:
            found = re.search(r'name="deepseek-wrapper",\s*version="([^"]+)"', f.read())
        if found:
            return found.group(1)
    except OSError:
        pass
    try:
        from importlib.metadata import PackageNotFoundError, version
        return version("deepseek-wrapper")
    except PackageNotFoundError:
        return "unknown"


HEALTH_DEEP_TTL = 30.0  # seconds a deep check result is reused
_health_deep = {"at": None, "result": None}
_health_lock = threading.Lock()


def check_api():
    """Ask the DeepSeek API for its model list: "ok", "rejected" (key refused) or "unreachable"."""
    if client is None:
        return "no_api_key"
    try:
        client._fetch_models()
        return "ok"
    except DeepSeekAuthError:
        return "rejected"
    except Exception as e:
        logger.warning("Health check: the DeepSeek API could not be reached (%s)", type(e).__name__)
        return "unreachable"


@app.get("/healthz")
async def healthz(deep: bool = Query(False)):
    """Liveness for containers and load balancers; ``?deep=1`` also checks the DeepSeek API.

    Never reads the session, and the deep result is cached for HEALTH_DEEP_TTL
    seconds so the endpoint cannot be used to flood the API.
    """
    body = {"status": "ok", "version": package_version(), "api_key_set": client is not None}
    if not deep:
        return JSONResponse(body)
    now = time.monotonic()
    with _health_lock:
        fresh = _health_deep["at"] is not None and now - _health_deep["at"] < HEALTH_DEEP_TTL
        result = _health_deep["result"] if fresh else None
    if result is None:
        result = await asyncio.to_thread(check_api)
        with _health_lock:
            _health_deep.update(at=time.monotonic(), result=result)
    body["api"] = result
    if result != "ok":
        body["status"] = "degraded"
        return JSONResponse(body, status_code=503)
    return JSONResponse(body)


@app.get("/api/key-status")
async def get_api_key_status(request: Request):
    """Which API keys are set. The values of the other settings are only for the computer that runs the app."""
    local = local_problem(request) is None
    status = {name: bool(os.getenv(name)) if name in SECRET_SETTINGS or not local else os.getenv(name, "")
              for name in sorted(SETTABLE_ENV_KEYS)}
    status["DEEPSEEK_API_KEY"] = client is not None
    return JSONResponse(status)

@app.get("/api/tool-status")
async def get_tool_status():
    """Get information about available tools and their status.
    
    Returns:
        JSON response with tool information including:
        - Available tools
        - For each tool: cache size, last used, etc.
    """
    if not client:
        return no_api_key_response()
    
    try:
        # Get detailed status for each tool using the new get_status method
        tool_info = client._tool_registry.get_tools_status()
        
        # Add additional information that might be useful for the UI
        for tool_status in tool_info:
            # Format last_used as relative time (e.g. "5 minutes ago")
            if "last_used_seconds_ago" in tool_status:
                seconds_ago = tool_status["last_used_seconds_ago"]
                if seconds_ago < 60:
                    tool_status["last_used_relative"] = f"{seconds_ago} seconds ago"
                elif seconds_ago < 3600:
                    tool_status["last_used_relative"] = f"{seconds_ago // 60} minutes ago"
                elif seconds_ago < 86400:
                    tool_status["last_used_relative"] = f"{seconds_ago // 3600} hours ago"
                else:
                    tool_status["last_used_relative"] = f"{seconds_ago // 86400} days ago"
            
            # Add a summary status field for UI display
            if "has_valid_credentials" in tool_status and tool_status["has_valid_credentials"]:
                tool_status["status"] = "ready"
            elif "api_key_valid" in tool_status and tool_status["api_key_valid"]:
                tool_status["status"] = "ready"
            elif "has_api_key" in tool_status and tool_status["has_api_key"]:
                tool_status["status"] = "error"
            elif "configured" in tool_status:
                tool_status["status"] = "ready" if tool_status["configured"] else "not_configured"
            elif tool_status["name"] in BUILTIN_TOOLS:
                # Tools that don't need API keys
                tool_status["status"] = "ready"
            else:
                tool_status["status"] = "not_configured"
        
        # Categorize tools by status
        ready_tools = [t for t in tool_info if t.get("status") == "ready"]
        error_tools = [t for t in tool_info if t.get("status") == "error"]
        not_configured_tools = [t for t in tool_info if t.get("status") == "not_configured"]
        
        # Calculate cache statistics across all tools
        total_cache_entries = sum(tool.get("cache_size", 0) for tool in tool_info)
        total_cache_hits = sum(tool.get("cache_stats", {}).get("hits", 0) for tool in tool_info)
        total_cache_misses = sum(tool.get("cache_stats", {}).get("misses", 0) for tool in tool_info)
        
        # Calculate hit ratio if there are any cache accesses
        cache_hit_ratio = 0
        if total_cache_hits + total_cache_misses > 0:
            cache_hit_ratio = total_cache_hits / (total_cache_hits + total_cache_misses)
        
        return JSONResponse({
            "success": True,
            "tools": tool_info,
            "total_tools": len(tool_info),
            "summary": {
                "ready": len(ready_tools),
                "error": len(error_tools),
                "not_configured": len(not_configured_tools)
            },
            "cache_stats": {
                "total_entries": total_cache_entries,
                "total_hits": total_cache_hits,
                "total_misses": total_cache_misses,
                "hit_ratio": cache_hit_ratio
            }
        })
    except Exception as e:
        log_failure("Error getting tool status", e)
        return JSONResponse({
            "success": False,
            "error": without_key(str(e))
        }, status_code=500)

@app.post("/api/clear-caches")
async def clear_tool_caches(request: Request, tool_name: Optional[str] = None):
    """Clear caches for tools to ensure fresh results.
    
    Args:
        tool_name: Optional specific tool name to clear cache for.
                  If not provided, all tool caches will be cleared.
    
    Returns:
        JSON response indicating success and which tools were affected
    """
    if not client:
        return no_api_key_response()
    
    try:
        if tool_name:
            # Clear cache for a specific tool
            success = client.clear_tool_cache(tool_name)
            if success:
                return JSONResponse({
                    "success": True, 
                    "message": f"Cache cleared for tool: {tool_name}"
                })
            else:
                return JSONResponse({
                    "success": False, 
                    "error": f"Tool not found: {tool_name}",
                    "available_tools": client.list_tools()
                }, status_code=404)
        else:
            # Clear all caches
            client.clear_tool_caches()
            return JSONResponse({
                "success": True,
                "message": "All tool caches cleared",
                "tools_affected": client.list_tools()
            })
    except Exception as e:
        log_failure("Error clearing tool caches", e)
        return JSONResponse({
            "success": False,
            "error": without_key(str(e))
        }, status_code=500)

@app.get("/api/models")
async def get_models(refresh: bool = Query(False)):
    """Get available models and current default model; ``?refresh=1`` asks DeepSeek for its list again."""
    if not client:
        return no_api_key_response()
    
    try:
        # Asks the API for its model list; keep that request off the event loop.
        available_models = await asyncio.to_thread(client.get_available_models, refresh)
        current_model = client.get_default_model()
        
        return JSONResponse({
            "success": True,
            "models": available_models,
            "current_model": current_model,
            # False when DeepSeek could not be asked and this is the built-in list
            "from_api": client.models_from_api,
            # The environment wins again at the next start, over a model chosen in the page
            "set_outside": bool(os.getenv("DEEPSEEK_DEFAULT_MODEL")),
            "key_state": key_view(details=False)["state"],
        })
    except Exception as e:
        log_failure("Error getting models", e)
        return JSONResponse(
            {"success": False, "error": without_key(str(e))},
            status_code=500
        )

@app.post("/api/set-model")
async def set_model(request: Request):
    """Set the default model."""
    if not client:
        return no_api_key_response()
    
    try:
        if not is_json_request(request):
            return JSONResponse({"success": False, "error": "Expected application/json"}, status_code=415)
        data = await request.json()
        if not isinstance(data, dict):
            return JSONResponse({"success": False, "error": "Expected a JSON object"}, status_code=400)
        model_name = data.get("model")
        
        if not model_name:
            return JSONResponse(
                {"success": False, "error": "Model name is required"},
                status_code=400
            )
        
        success = await asyncio.to_thread(client.set_default_model, model_name)
        
        if success:
            return JSONResponse({
                "success": True,
                "model": model_name
            })
        else:
            return JSONResponse(
                {"success": False, "error": f"Model '{model_name}' is not supported"},
                status_code=400
            )
    except Exception as e:
        log_failure("Error setting model", e)
        return JSONResponse(
            {"success": False, "error": without_key(str(e))},
            status_code=500
        )

@app.get("/api/config")
async def get_config():
    """Get the current configuration settings."""
    try:
        config = load_config()
        # Only settings the app knows: the file may hold others, and a key.
        config = {key: config[key] for key in DEFAULT_CONFIG if key != "api_key"}
        address = urlsplit(str(config.get("base_url") or ""))  # it may hold a user name, password or key
        config["base_url"] = f"{address.scheme}://{address.netloc.rpartition('@')[2]}{address.path}"

        return JSONResponse({
            "success": True,
            "config": config
        })
    except Exception as e:
        log_failure("Error getting config", e)
        return JSONResponse(
            {"success": False, "error": without_key(str(e))},
            status_code=500
        )

@app.post("/api/set-config")
async def set_config(request: Request):
    """Set a specific configuration value."""
    try:
        if not is_json_request(request):
            return JSONResponse({"success": False, "error": "Expected application/json"}, status_code=415)
        data = await request.json()
        if not isinstance(data, dict):
            return JSONResponse({"success": False, "error": "Expected a JSON object"}, status_code=400)
        key = data.get("key")
        value = data.get("value")

        if not key:
            return JSONResponse(
                {"success": False, "error": "Key is required"},
                status_code=400
            )

        expected_type = SETTABLE_CONFIG_KEYS.get(key)
        if expected_type is None:
            return JSONResponse(
                {"success": False, "error": f"Setting '{key}' cannot be changed here"},
                status_code=400
            )
        numeric = key in CONFIG_RANGES
        if not isinstance(value, expected_type) or (numeric and isinstance(value, bool)):
            kind = {(bool,): "true or false", (int, type(None)): "a whole number, or null for no limit",
                    (str,): "text"}.get(expected_type, "a number")
            return JSONResponse(
                {"success": False, "error": f"Setting '{key}' must be {kind}"},
                status_code=400
            )
        if key == "reasoning" and value not in REASONING_LEVELS:
            return JSONResponse({"success": False, "error": "Setting 'reasoning' must be one of: "
                                 + ", ".join(REASONING_LEVELS)}, status_code=400)
        if numeric and value is not None and not CONFIG_RANGES[key][0] <= value <= CONFIG_RANGES[key][1]:
            low, high = CONFIG_RANGES[key]
            return JSONResponse(
                {"success": False, "error": f"Setting '{key}' must be between {low} and {high}"},
                status_code=400
            )

        if key == "save_chats" and not can_use_saved_chats(request):
            return JSONResponse({"success": False, "error": SAVED_CHATS_REFUSED}, status_code=403)
        if key == "save_chats" and save_chats_env() is not None:
            return JSONResponse({"success": False, "error": "SAVE_CHATS is set where the app is started, so it "
                                 "can only be changed there."}, status_code=409)

        success = update_config(key, value)
        
        if success:
            return JSONResponse({
                "success": True,
                "key": key,
                "value": value
            })
        else:
            return JSONResponse(
                {"success": False, "error": "Failed to update configuration"},
                status_code=500
            )
    except Exception as e:
        log_failure("Error setting config", e)
        return JSONResponse(
            {"success": False, "error": without_key(str(e))},
            status_code=500
        ) 