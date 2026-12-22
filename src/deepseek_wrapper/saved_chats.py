"""Chats kept on disk, one JSON file each, so they survive a restart.

The folder holds private conversations. It gets a ``.gitignore`` of its own
that covers everything in it, files are written atomically, and nothing here
logs a title or a message, only chat ids.
"""
import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import List, Optional

logger = logging.getLogger(__name__)

CHAT_ID = re.compile(r"[0-9a-f]{32}")
_CHAT_FILE = re.compile(r"([0-9a-f]{32})\.json")
_LEFTOVER = re.compile(r"\.[0-9a-f]{32}\..*\.tmp")
FORMAT_VERSION = 1
TITLE_LENGTH = 80


def is_chat_id(value) -> bool:
    return isinstance(value, str) and bool(CHAT_ID.fullmatch(value))


def chat_title(messages: list) -> str:
    """The first question typed in the chat, on one line; else the first file's name."""
    for msg in messages:
        if msg.get("role") == "user" and "file" not in msg and not msg.get("upload_text"):
            text = " ".join((msg.get("content") or "").split())
            if text:
                return text if len(text) <= TITLE_LENGTH else text[:TITLE_LENGTH - 3].rstrip() + "..."
    for msg in messages:
        if msg.get("file"):
            return str(msg["file"].get("filename") or "File")[:TITLE_LENGTH]
    return "Untitled chat"


def replace_file(source: str, target: str) -> None:
    """os.replace, tried again briefly: Windows refuses while another program reads the target."""
    for attempt in range(4):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.02)


class SavedChats:
    """The saved chats in one folder. The folder is created by the first save."""

    def __init__(self, folder: str):
        self.folder = os.path.abspath(folder)
        self._lock = threading.RLock()
        self._summaries = {}  # chat id -> (file stamp, summary), so listing does not re-read every file

    def _path(self, chat_id: str) -> str:
        if not is_chat_id(chat_id):
            raise ValueError("not a chat id")
        return os.path.join(self.folder, chat_id + ".json")

    def _prepare_folder(self) -> None:
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        ignore = os.path.join(self.folder, ".gitignore")
        if not os.path.exists(ignore):
            with open(ignore, "w", encoding="utf-8") as f:
                f.write("# Private chats: never commit anything in this folder.\n*\n")

    def has(self, chat_id: str) -> bool:
        return is_chat_id(chat_id) and os.path.isfile(self._path(chat_id))

    def save(self, chat_id: str, messages: list) -> bool:
        """Write the whole chat. Returns False (and logs why) if it could not be written."""
        path = self._path(chat_id)
        data = {"version": FORMAT_VERSION, "id": chat_id, "title": chat_title(messages),
                "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "messages": messages}
        with self._lock:
            tmp = None
            try:
                self._prepare_folder()
                fd, tmp = tempfile.mkstemp(prefix=f".{chat_id}.", suffix=".tmp", dir=self.folder)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                    f.flush()
                    os.fsync(f.fileno())
                replace_file(tmp, path)
                return True
            except (OSError, ValueError) as e:
                logger.error("Could not save chat %s (%s)", chat_id, type(e).__name__)
                if tmp:
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                return False

    def _read(self, chat_id: str) -> Optional[dict]:
        try:
            with self._lock, open(self._path(chat_id), encoding="utf-8") as f:
                data = json.load(f)
            messages = data["messages"]
            if not isinstance(messages, list) or not all(
                    isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    and isinstance(m.get("content"), str) for m in messages):
                raise ValueError("unexpected contents")
            return data
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning("Saved chat %s could not be read (%s)", chat_id, type(e).__name__)
            return None

    def load(self, chat_id: str) -> Optional[list]:
        """The chat's messages, or None if it is not saved or not readable."""
        data = self._read(chat_id) if is_chat_id(chat_id) else None
        return data["messages"] if data else None

    def ids(self) -> List[str]:
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        return [m.group(1) for m in map(_CHAT_FILE.fullmatch, names) if m]

    def summaries(self) -> List[dict]:
        """Id, title, time of the last change and message count of each chat, newest change first."""
        found = {}
        for chat_id in self.ids():
            try:
                st = os.stat(self._path(chat_id))
            except OSError:
                continue
            stamp = (st.st_mtime_ns, st.st_size)
            cached = self._summaries.get(chat_id)
            if not cached or cached[0] != stamp:
                # An unreadable chat is still listed, so that it can be deleted from the page.
                data = self._read(chat_id) or {"title": "Unreadable chat", "messages": []}
                updated = data.get("updated")
                if not isinstance(updated, str):
                    updated = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")
                cached = (stamp, {"id": chat_id, "title": str(data.get("title") or chat_title(data["messages"])),
                                  "updated": updated, "messages": len(data["messages"])})
            found[chat_id] = cached
        self._summaries = found
        return sorted((dict(summary) for _, summary in found.values()), key=lambda s: s["updated"], reverse=True)

    def older_than(self, days: float) -> List[str]:
        """Ids of the chats not changed for more than ``days`` days."""
        cutoff = time.time() - days * 86400
        old = []
        for chat_id in self.ids():
            try:
                if os.stat(self._path(chat_id)).st_mtime < cutoff:
                    old.append(chat_id)
            except OSError:
                continue
        return old

    def delete(self, chat_id: str) -> Optional[list]:
        """Delete one chat and return its messages ([] if unreadable), or None if it is not saved.

        Raises OSError if the file is there but cannot be deleted.
        """
        with self._lock:
            if not self.has(chat_id):
                return None
            messages = self.load(chat_id) or []
            os.remove(self._path(chat_id))
        return messages

    def remove_leftovers(self) -> None:
        """Delete half-written files that a crash may have left; they hold chat text too."""
        with self._lock:
            try:
                names = os.listdir(self.folder)
            except OSError:
                return
            for name in names:
                if _LEFTOVER.fullmatch(name):
                    try:
                        os.remove(os.path.join(self.folder, name))
                    except OSError as e:
                        logger.warning("Could not delete a leftover file in the saved chats folder (%s)",
                                       type(e).__name__)
