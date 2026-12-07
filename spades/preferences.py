"""Non-secret preferences, saved in settings.json."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from . import voices
from .config import DEFAULT_VOICE
from .storage import atomic_write_text, read_json


class Preferences:
    VOICE = "voice_id"
    EMOTION_TAGS = "emotion_tags"

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def _load(self) -> dict:
        data = read_json(self.path, {})
        return data if isinstance(data, dict) else {}

    @property
    def voice_key(self) -> str:
        return self._load().get(self.VOICE) or DEFAULT_VOICE

    @property
    def emotion_tags(self) -> bool:
        """Change tone of voice as the call escalates (expressive voices only). On by default."""
        return self._load().get(self.EMOTION_TAGS, True) is not False

    def set_voice(self, key: str, emotion_tags: bool | None = None) -> None:
        if not voices.exists(key):
            raise ValueError(f"Unknown voice: {key}")
        updates: dict = {self.VOICE: key}
        if emotion_tags is not None:
            updates[self.EMOTION_TAGS] = bool(emotion_tags)
        self._update(updates)

    def _update(self, updates: dict) -> None:
        with self._lock:
            data = self._load()
            data.update(updates)
            atomic_write_text(self.path, json.dumps(data, indent=2) + "\n")
