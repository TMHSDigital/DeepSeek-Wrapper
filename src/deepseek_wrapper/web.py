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
from deepseek_wrapper.errors import DeepSeekAuthError
from deepseek_wrapper.saved_chats import SavedChats, is_chat_id
from deepseek_wrapper.utils.realtime import get_date_context
import os
from datetime import datetime, timezone
from importlib.util import find_spec
import codecs
import hashlib
import html
import ipaddress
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
from deepseek_wrapper.utils.response_processor import process_model_response
from deepseek_wrapper.utils.safe_markdown import render_markdown
from deepseek_wrapper.config_manager import MAX_TOKENS_LIMIT, get_config_value, update_config, load_config
from dotenv import find_dotenv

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
    return [h.strip() for h in raw.split(",") if h.strip()]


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


# Pages load images only from this site (and data:/blob: URLs).
CONTENT_SECURITY_POLICY = "img-src 'self' data: blob:"


@app.middleware("http")
async def reject_cross_site_requests(request: Request, call_next):
    if request.method not in SAFE_METHODS and is_cross_site(request):
        return JSONResponse({"error": "Cross-site request refused"}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    if request.url.path.startswith("/static/"):
        # Revalidate on every load, so an updated script is never mixed with a stale one.
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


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
        self._lock = threading.Lock()

    def get(self, conversation_id: str) -> list:
        with self._lock:
            history = self._items.get(conversation_id)
            if history is None:
                return []
            self._items.move_to_end(conversation_id)
            return [dict(m) for m in history]

    def save(self, conversation_id: str, history: list) -> None:
        with self._lock:
            self._items[conversation_id] = [dict(m) for m in history[-self.max_messages:]]
            self._items.move_to_end(conversation_id)
            while len(self._items) > self.max_conversations:
                self._items.popitem(last=False)

    def has(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._items

    def forget(self, conversation_id: str) -> None:
        with self._lock:
            self._items.pop(conversation_id, None)


conversations = ConversationStore()
saved_chats = SavedChats(os.getenv("SAVED_CHATS_DIR") or os.path.join(os.getcwd(), "saved_chats"))
saved_chats.remove_leftovers()

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def save_chats_env():
    """SAVE_CHATS as True or False, or None when it is not set (Settings decides then)."""
    value = os.getenv("SAVE_CHATS", "").strip().lower()
    return None if not value else value in ("1", "true", "yes", "on")


# Headers a reverse proxy adds: the visitor may be anywhere, even if the proxy is local.
PROXY_HEADERS = ("forwarded", "via", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip")


def can_use_saved_chats(request: Request) -> bool:
    """Whether this visitor may see the saved chats, which are one list for the whole app.

    There are no user accounts, so by default that is only someone on this
    computer: the app answers to local names only and the request comes from
    a loopback address, not through a proxy. SAVE_CHATS=true opens the list to every visitor.
    """
    if save_chats_env():
        return True
    if not set(allowed_hosts()) <= LOCAL_HOSTS or request.client is None:
        return False
    if any(name in request.headers for name in PROXY_HEADERS):
        return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def is_saving_on(request: Request) -> bool:
    forced = save_chats_env()
    wanted = get_config_value("save_chats") is True if forced is None else forced
    return wanted and can_use_saved_chats(request)


class ChatNotFound(Exception):
    """The chat a page asked for was deleted, or is not kept any more."""


@app.exception_handler(ChatNotFound)
async def chat_not_found(request: Request, exc: ChatNotFound):
    return JSONResponse({"success": False, "error": "This chat was deleted or is no longer open. "
                         "Start a new chat to go on."}, status_code=404)


def chat_exists(request: Request, chat_id: str) -> bool:
    return conversations.has(chat_id) or (can_use_saved_chats(request) and saved_chats.has(chat_id))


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
        return open_conversation(request, current or uuid.uuid4().hex)
    if not is_chat_id(wanted) or not (
            wanted == current or "new" in request.query_params or chat_exists(request, wanted)):
        raise ChatNotFound()
    return open_conversation(request, wanted)


def load_history(request: Request) -> list:
    cid = conversation_id(request)
    if not conversations.has(cid) and can_use_saved_chats(request):
        saved = saved_chats.load(cid)
        if saved:
            conversations.save(cid, saved)
    return conversations.get(cid)


def save_history(request: Request, history: list) -> bool:
    """Keep the history, on disk too while saving is on. False if the disk copy failed."""
    cid = conversation_id(request)
    conversations.save(cid, history)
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


templates = Jinja2Templates(directory=TEMPLATES_DIR)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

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

BUILTIN_TOOL_CLASSES = (DateTimeTool, CalculatorTool)
SETTINGS_TOOL_CLASSES = {cls.name: cls for cls in (WebSearchTool, WeatherTool, WolframAlphaTool, EmailTool)}

# Tools that need no settings (by tool name); always registered and ready.
BUILTIN_TOOLS = {cls.name for cls in BUILTIN_TOOL_CLASSES}

# Tools that need settings: the settings each one reads, and the ones it cannot work without.
TOOL_SETTINGS = {
    name: (set(cls.settings), tuple(key for key, required in cls.settings.items() if required))
    for name, cls in SETTINGS_TOOL_CLASSES.items()
}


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


def masked_api_key(key):
    """Show at most the last four characters of a key, for logs."""
    return "****" + key[-4:] if key and len(key) >= 16 else "****"


NO_API_KEY_MESSAGE = ("No DeepSeek API key is set. Enter it in the box at the top of the page, "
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
    # Log the API configuration (masked for security)
    logger.info(f"DeepSeek API Configuration: URL={client_config.base_url}, "
                f"API Key={masked_api_key(client_config.api_key)}")
    new_client = DeepSeekClient(client_config)

    # Register the tools that need no settings
    for tool_class in BUILTIN_TOOL_CLASSES:
        new_client.register_tool(tool_class())

    # Register tools that require API keys (if configured)
    register_configured_tools(new_client)
    email_tool = new_client._tool_registry.get_tool("email")
    if email_tool:
        logger.info(f"Email tool registered with template directory: {email_tool.template_dir}")
        from deepseek_wrapper.tools.email_tool import is_dry_run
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
        if not is_stored_upload_name(path):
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
SETTABLE_CONFIG_KEYS = {"extract_answer_only": (bool,), "save_chats": (bool,), "temperature": (int, float), "max_tokens": (int,)}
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
    """Why these tool settings cannot be saved, as (status, message), or None when they can.

    A value set outside .env comes back at the next start, and would then meet
    the other values saved here: an old password and a new server, for example.
    """
    def moved(name):
        old = (os.getenv(name) or MAIL_ACCOUNT_DEFAULTS[name]).strip()
        return name in changes and changes[name].lower() != old.lower()

    outside = sorted(set(changes) & SET_OUTSIDE)
    if any(moved(name) for name in MAIL_ACCOUNT_DEFAULTS) and os.getenv("EMAIL_PASSWORD"):
        if "EMAIL_PASSWORD" in SET_OUTSIDE:
            outside = ["EMAIL_PASSWORD"]
        elif "EMAIL_PASSWORD" not in changes:
            return 400, ("Enter the email password again. The saved one belongs to the mail server, port and "
                         "user name it was entered for, and is never sent anywhere else.")
    if outside:
        return 409, f"{', '.join(outside)} is set where the app is started, so it can only be changed there."
    return None


def quote_env_value(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def update_env_file(api_keys):
    """Set keys in the .env file, keeping its other lines (comments included) as they are.

    A key that is already in the file is replaced where it stands; new keys
    are added at the end.
    """
    env_path = ENV_FILE
    new_values = {key: quote_env_value(value) for key, value in api_keys.items()}

    lines = []
    if os.path.exists(env_path):
        with open(env_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()

    written = set()
    output = []
    for line in lines:
        stripped = line.strip()
        key = stripped.split('=', 1)[0].strip() if '=' in stripped and not stripped.startswith('#') else None
        if key in new_values:
            output.append(f"{key}={new_values[key]}\n")
            written.add(key)
        else:
            output.append(line if line.endswith('\n') else line + '\n')
    for key, value in new_values.items():
        if key not in written:
            output.append(f"{key}={value}\n")

    write_file_atomically(env_path, output)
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
        os.replace(tmp, path)
    except BaseException:
        try:
            os.chmod(tmp, stat.S_IWRITE | stat.S_IREAD)
            os.remove(tmp)
        except OSError:
            pass
        raise

@app.post("/save_api_keys")
async def save_api_keys(request: Request):
    try:
        if not is_json_request(request):
            return JSONResponse({"success": False, "error": "Expected application/json"}, status_code=415)
        data = await request.json()
        if not isinstance(data, dict):
            return JSONResponse({"success": False, "error": "Expected a JSON object"}, status_code=400)

        unknown = sorted(k for k in data if k not in SETTABLE_ENV_KEYS)
        if unknown:
            return JSONResponse({"success": False, "error": f"Unsupported setting(s): {', '.join(unknown)}"}, status_code=400)

        # Validate data
        api_keys = {}
        not_text = sorted(k for k, v in data.items() if v is not None and not isinstance(v, str))
        if not_text:
            return JSONResponse({"success": False, "error": f"Setting(s) must be text: {', '.join(not_text)}"},
                                status_code=400)
        for key, value in data.items():
            value = (value or "").strip()
            if value:  # an empty field leaves the setting as it is
                if _CONTROL_CHARS.search(value):
                    return JSONResponse({"success": False, "error": f"Invalid characters in {key}"}, status_code=400)
                if "${" in value:
                    # dotenv readers expand ${NAME}, which would copy another setting into this one.
                    return JSONResponse({"success": False, "error": f"{key} cannot contain '${{'"}, status_code=400)
                if key == "EMAIL_SMTP_PORT" and not is_valid_port(value):
                    return JSONResponse({"success": False, "error": "EMAIL_SMTP_PORT must be a number from 1 to 65535"},
                                        status_code=400)
                api_keys[key] = value

        refused = refuse_settings(api_keys)
        if refused:
            return JSONResponse({"success": False, "error": refused[1]}, status_code=refused[0])

        # Update .env file
        success = update_env_file(api_keys)
        
        if success:
            # Optionally reload environment variables for current process
            for key, value in api_keys.items():
                os.environ[key] = value
                
            # Recreate the tools whose settings changed, so they use the new values
            if client:
                register_configured_tools(client, changed=set(api_keys))
                logger.info(f"Updated API keys and registered tools: {client.list_tools()}")
            return JSONResponse({"success": True, "message": "API keys saved successfully"})
        else:
            return JSONResponse({"success": False, "error": "Failed to update .env file"}, status_code=500)
    except PermissionError as e:
        logger.error("Could not write the .env file: %s", e)
        return JSONResponse({"success": False, "error": "Could not write the .env file: it is read-only "
                             "or open in another program."}, status_code=409)
    except Exception as e:
        logger.error(f"Error saving API keys: {str(e)}", exc_info=True)
        return JSONResponse(
            {"success": False, "error": str(e)}, 
            status_code=500
        )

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
        if get_config_value("extract_answer_only") and not reasoning:
            response = process_model_response(response, client.get_default_model(), True)
    except Exception as e:
        response = ""
        error, hint = explain_error(e)
        logger.error(f"Error in chat: {str(e)}", exc_info=True)
    reply = {"role": "assistant", "content": response, "timestamp": now_str()}
    if left_out:
        reply["left_out"] = left_out
    if error:
        reply.update(stopped=True, error=error, error_hint=hint)
    if reasoning:
        reply["reasoning"] = reasoning
    save_reply(request, user_msg["id"], reply)
    return await chat_page(request, error)

def delete_uploads(history):
    """Delete the stored files that this conversation's upload messages point to."""
    root = os.path.realpath(UPLOAD_DIR)
    for msg in history:
        stored = (msg.get("file") or {}).get("stored_name")
        if not stored or os.path.basename(stored) != stored:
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
            delete_uploads(load_history(request))
        conversations.forget(cid)
    except ChatNotFound:
        pass  # already gone, for example deleted in another tab
    # The address asks for the empty chat, not the session cookie: a late answer to the
    # page being left could write the old chat back into that cookie.
    return RedirectResponse("/?new=1", status_code=303)


def chat_retention_days():
    """Days a saved chat is kept after its last change (CHAT_RETENTION_DAYS); 0, the default, is forever."""
    try:
        return max(0.0, float(os.getenv("CHAT_RETENTION_DAYS", "0")))
    except ValueError:
        logger.warning("CHAT_RETENTION_DAYS is not a number; keeping saved chats")
        return 0.0


def delete_saved_chat(chat_id):
    """Delete a saved chat everywhere: its file, its copy in memory and its uploads."""
    messages = saved_chats.delete(chat_id)
    if messages is None:
        return False
    in_memory = conversations.get(chat_id)
    conversations.forget(chat_id)
    delete_uploads(messages + in_memory)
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
                         "retention_days": chat_retention_days(), "conversations": chats})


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

async def stream_reply_events(messages):
    """Stream the model's reply as events, running registered tools when asked."""
    if client is None:
        raise MissingAPIKeyError(NO_API_KEY_MESSAGE)
    config = load_config()
    options = {"model": client.get_default_model(),
               "temperature": float(config["temperature"]), "max_tokens": int(config["max_tokens"])}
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
                extract_answer_only = get_config_value("extract_answer_only")
                current_model = client.get_default_model()

                processed_content = complete_content
                reasoning = ''.join(collected_reasoning)
                # Answer extraction is a heuristic for models that mix reasoning into
                # the answer; skip it when the model returned its reasoning separately.
                if extract_answer_only and not reasoning and not stopped:
                    processed_content = process_model_response(complete_content, current_model, extract_answer_only)
                    # If the content was processed/changed, send a special message to replace everything
                    if processed_content != complete_content:
                        yield f"data: {json.dumps({'type': 'replace_content', 'content': processed_content})}\n\n"

                complete_msg = {"role": "assistant", "content": processed_content, "timestamp": now_str()}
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
                logger.error("chat_stream: error while streaming the reply: %s", e, exc_info=True)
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
                # The response was cancelled mid-stream (client gone): keep the partial reply.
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
        logger.error("chat_stream: %s", e, exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)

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


def clean_imported_message(raw, index):
    """Rebuild one exported message from the fields the app uses, or raise ConversationImportError.

    Returns None for an upload whose stored file is gone.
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
            if not path or not os.path.isfile(path):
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
    except ValueError:
        return JSONResponse({"success": False, "error": "The file is not valid JSON"}, status_code=400)
    if not isinstance(data, list) or not data:
        return JSONResponse({"success": False, "error": "Expected a conversation exported as JSON (a list of "
                             "messages)"}, status_code=400)
    if len(data) > MAX_IMPORT_MESSAGES:
        return JSONResponse({"success": False, "error": f"At most {MAX_IMPORT_MESSAGES:,} messages can be "
                             "imported"}, status_code=400)
    try:
        cleaned = [clean_imported_message(raw, i) for i, raw in enumerate(data)]
    except ConversationImportError as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=400)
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


@app.post("/api/deepseek-key")
async def set_deepseek_key(request: Request):
    """Save the DeepSeek API key to .env and start the client, when none is set yet.

    A key that is already set is changed in .env (then restart), not here.
    """
    if client is not None:
        return JSONResponse({"success": False, "error": "A DeepSeek API key is already set. "
                             "To change it, edit DEEPSEEK_API_KEY in .env and restart."}, status_code=409)
    if not is_json_request(request):
        return JSONResponse({"success": False, "error": "Expected application/json"}, status_code=415)
    try:
        data = await request.json()
    except ValueError:
        return JSONResponse({"success": False, "error": "Expected a JSON object"}, status_code=400)
    key = data.get("api_key") if isinstance(data, dict) else None
    if not isinstance(key, str) or not key.strip():
        return JSONResponse({"success": False, "error": "Enter an API key"}, status_code=400)
    key = key.strip()
    if len(key) > 512 or _CONTROL_CHARS.search(key) or any(c.isspace() for c in key) or "${" in key:
        return JSONResponse({"success": False, "error": "That does not look like an API key"}, status_code=400)
    try:
        update_env_file({"DEEPSEEK_API_KEY": key})
    except PermissionError as e:
        logger.error("Could not write the .env file: %s", e)
        return JSONResponse({"success": False, "error": "Could not write the .env file: it is read-only "
                             "or open in another program."}, status_code=409)
    os.environ["DEEPSEEK_API_KEY"] = key
    try:
        await asyncio.to_thread(init_client)
    except Exception as e:
        logger.error("Could not start the DeepSeek client with the new key: %s", type(e).__name__)
        return JSONResponse({"success": False, "error": "The key was saved, but the client could not start; "
                             "see the server log."}, status_code=500)
    logger.info("DeepSeek API key saved from the web UI (%s)", masked_api_key(key))
    return JSONResponse({"success": True})


def package_version():
    """The installed deepseek-wrapper version, or "unknown" when running from a source tree."""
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
async def get_api_key_status():
    """Check which API keys are set in the environment variables."""
    status = {
        # For keys and passwords only whether they are set, never the value
        "DEEPSEEK_API_KEY": client is not None,
        "SEARCH_API_KEY": bool(os.getenv("SEARCH_API_KEY")),
        "OPENWEATHERMAP_API_KEY": bool(os.getenv("OPENWEATHERMAP_API_KEY")),
        "SEARCH_ENGINE_ID": os.getenv("SEARCH_ENGINE_ID", ""),
        "EMAIL_SMTP_SERVER": os.getenv("EMAIL_SMTP_SERVER", ""),
        "EMAIL_SMTP_PORT": os.getenv("EMAIL_SMTP_PORT", ""),
        "EMAIL_USERNAME": os.getenv("EMAIL_USERNAME", ""),
        "EMAIL_PASSWORD": bool(os.getenv("EMAIL_PASSWORD")),
        "WOLFRAM_ALPHA_APP_ID": bool(os.getenv("WOLFRAM_ALPHA_APP_ID"))
    }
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
        logger.error(f"Error getting tool status: {str(e)}", exc_info=True)
        return JSONResponse({
            "success": False,
            "error": str(e)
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
        logger.error(f"Error clearing tool caches: {str(e)}", exc_info=True)
        return JSONResponse({
            "success": False,
            "error": str(e)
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
        })
    except Exception as e:
        logger.error(f"Error getting models: {str(e)}", exc_info=True)
        return JSONResponse(
            {"success": False, "error": str(e)},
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
        logger.error(f"Error setting model: {str(e)}", exc_info=True)
        return JSONResponse(
            {"success": False, "error": str(e)},
            status_code=500
        )

@app.get("/api/config")
async def get_config():
    """Get the current configuration settings."""
    try:
        config = load_config()
        # Remove sensitive information
        if "api_key" in config:
            del config["api_key"]
        
        return JSONResponse({
            "success": True,
            "config": config
        })
    except Exception as e:
        logger.error(f"Error getting config: {str(e)}", exc_info=True)
        return JSONResponse(
            {"success": False, "error": str(e)},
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
            kind = {(bool,): "true or false", (int,): "a whole number"}.get(expected_type, "a number")
            return JSONResponse(
                {"success": False, "error": f"Setting '{key}' must be {kind}"},
                status_code=400
            )
        if numeric and not CONFIG_RANGES[key][0] <= value <= CONFIG_RANGES[key][1]:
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
        logger.error(f"Error setting config: {str(e)}", exc_info=True)
        return JSONResponse(
            {"success": False, "error": str(e)},
            status_code=500
        ) 