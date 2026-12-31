"""Shared desktop playback queue and paired local control API."""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from typing import Callable


@dataclass(frozen=True)
class QueueItem:
    id: str
    url: str
    title: str
    artist: str = ""


class Playlist:
    """Thread-safe queue shared by desktop UI and paired controllers."""

    def __init__(self, path: str | None = None):
        self._path = path
        self._lock = threading.RLock()
        self._items: list[QueueItem] = []
        self._current_id: str | None = None
        self._listeners: list[Callable[[], None]] = []
        self._load()

    def add(self, url: str, title: str = "", artist: str = "") -> QueueItem:
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("URL must use HTTP or HTTPS")
        item = QueueItem(secrets.token_hex(8), url, title.strip() or url.rsplit("/", 1)[-1], artist.strip())
        with self._lock:
            self._items.append(item)
            if self._current_id is None:
                self._current_id = item.id
        self._save()
        self._notify()
        return item

    def remove(self, item_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [item for item in self._items if item.id != item_id]
            if len(self._items) == before:
                return False
            if self._current_id == item_id:
                self._current_id = self._items[0].id if self._items else None
        self._save()
        self._notify()
        return True

    def move(self, item_id: str, index: int) -> bool:
        with self._lock:
            source = next((i for i, item in enumerate(self._items) if item.id == item_id), None)
            if source is None or not self._items:
                return False
            item = self._items.pop(source)
            self._items.insert(max(0, min(index, len(self._items))), item)
        self._save()
        self._notify()
        return True

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._current_id = None
        self._save()
        self._notify()

    def select(self, item_id: str) -> QueueItem | None:
        with self._lock:
            item = next((item for item in self._items if item.id == item_id), None)
            if item is None:
                return None
            self._current_id = item.id
        self._save()
        self._notify()
        return item

    def current(self) -> QueueItem | None:
        with self._lock:
            return next((item for item in self._items if item.id == self._current_id), None)

    def next(self) -> QueueItem | None:
        with self._lock:
            if not self._items:
                return None
            current = next((i for i, item in enumerate(self._items) if item.id == self._current_id), -1)
            item = self._items[(current + 1) % len(self._items)]
            self._current_id = item.id
        self._notify()
        return item

    def snapshot(self) -> dict:
        with self._lock:
            return {"current_id": self._current_id, "items": [asdict(item) for item in self._items]}

    def _load(self) -> None:
        if not self._path or not os.path.isfile(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as file:
                data = json.load(file)
            self._items = [QueueItem(**row) for row in data.get("items", [])]
            current_id = data.get("current_id")
            self._current_id = current_id if any(item.id == current_id for item in self._items) else (self._items[0].id if self._items else None)
        except (OSError, ValueError, TypeError):
            self._items = []
            self._current_id = None

    def _save(self) -> None:
        if not self._path:
            return
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            temp = self._path + ".tmp"
            with open(temp, "w", encoding="utf-8") as file:
                json.dump(self.snapshot(), file, ensure_ascii=False, indent=2)
            os.replace(temp, self._path)
        except OSError:
            pass

    def add_listener(self, callback: Callable[[], None]) -> None:
        with self._lock:
            self._listeners.append(callback)

    def _notify(self) -> None:
        with self._lock:
            listeners = tuple(self._listeners)
        for callback in listeners:
            try:
                callback()
            except Exception:
                pass


class PairingControl:
    """In-memory six-digit pairing and bearer-token authorization."""

    def __init__(self, playlist: Playlist, command: Callable[[str, dict], dict]):
        self.playlist = playlist
        self.command = command
        self._lock = threading.Lock()
        self._code = f"{secrets.randbelow(1_000_000):06d}"
        self._code_expires = time.monotonic() + 900
        self._tokens: set[str] = set()
        self._failed_attempts = 0
        self._locked_until = 0.0

    @property
    def pairing_code(self) -> str:
        return self._code

    def pair(self, code: str) -> str | None:
        with self._lock:
            now = time.monotonic()
            if now < self._locked_until:
                return None
            if now > self._code_expires or not secrets.compare_digest(code or "", self._code):
                self._failed_attempts += 1
                if self._failed_attempts >= 10:
                    self._locked_until = now + 60
                    self._failed_attempts = 0
                return None
            self._failed_attempts = 0
            token = secrets.token_urlsafe(32)
            self._tokens.add(token)
            return token

    def authorized(self, token: str) -> bool:
        with self._lock:
            return token in self._tokens

    def revoke_all(self) -> None:
        with self._lock:
            self._tokens.clear()
            self._failed_attempts = 0
            self._locked_until = 0.0
            self._code = f"{secrets.randbelow(1_000_000):06d}"
            self._code_expires = time.monotonic() + 900
