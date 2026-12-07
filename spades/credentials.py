"""API keys and other private settings.

Values live in the operating system's encrypted credential store through the `keyring` library
(Mac Keychain, Windows Credential Manager, Linux Secret Service). Where there's no such store, or
keyring isn't installed, they go in a `.env` file in the project folder, readable only by you.

Lookup order: real environment variables, then the credential store, then `.env`. Whenever a
credential store is available, keys found in `.env` are moved into it and removed from the file.
"""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, MutableMapping

from .phone import to_e164
from .storage import atomic_write_text

OPENAI_API_KEY = "OPENAI_API_KEY"
VAPI_API_KEY = "VAPI_API_KEY"
VAPI_PHONE_NUMBER_ID = "VAPI_PHONE_NUMBER_ID"
HANDOFF_PHONE = "HANDOFF_PHONE"

ENV_FILE_LABEL = ".env file"


@dataclass(frozen=True)
class CredentialSpec:
    name: str
    label: str
    help: str
    required: bool = True
    secret: bool = True          # shown masked on the page and asked for without echo in Terminal


REQUIRED = (
    CredentialSpec(OPENAI_API_KEY, "OpenAI API key",
                   "platform.openai.com → API keys → Create new secret key"),
    CredentialSpec(VAPI_API_KEY, "Vapi private API key",
                   "Vapi dashboard → API Keys → copy the Private key"),
    CredentialSpec(VAPI_PHONE_NUMBER_ID, "Vapi phone number ID",
                   "Vapi dashboard → Phone Numbers → your Twilio number → copy its ID"),
)
OPTIONAL = (
    CredentialSpec(HANDOFF_PHONE, "Your phone, for handoffs (optional)",
                   "The number to ring when a rep needs you on the line. Leave blank to turn handoffs off.",
                   required=False, secret=False),
)
ALL = REQUIRED + OPTIONAL
NAMES = frozenset(spec.name for spec in ALL)


# --------------------------------------------------------------------------------------------
# Backends
# --------------------------------------------------------------------------------------------
class KeyringBackend:
    """The OS credential store, if `keyring` is installed and this system has a real one."""

    def __init__(self, service: str):
        self.service = service
        self._keyring = self._load()

    @staticmethod
    def _load():
        try:
            import keyring
            backend = keyring.get_keyring()
        except Exception:
            return None
        kind = f"{type(backend).__module__}.{type(backend).__name__}".lower()
        return None if "fail" in kind or "null" in kind else keyring

    @property
    def available(self) -> bool:
        return self._keyring is not None

    @property
    def label(self) -> str:
        """Plain-English name of the store."""
        return {"darwin": "Mac Keychain", "win32": "Windows Credential Manager"}.get(
            sys.platform, "system keyring")

    def get(self, name: str) -> str | None:
        if not self._keyring:
            return None
        try:
            return self._keyring.get_password(self.service, name) or None
        except Exception:
            return None

    def set(self, name: str, value: str) -> bool:
        """Save and read back. True only if the store really kept the value."""
        if not self._keyring:
            return False
        try:
            self._keyring.set_password(self.service, name, value)
            return self._keyring.get_password(self.service, name) == value
        except Exception:
            return False

    def delete(self, name: str) -> None:
        if not self._keyring:
            return
        try:
            self._keyring.delete_password(self.service, name)
        except Exception:
            pass


class EnvFile:
    """KEY=VALUE lines in a private file. Comments and unrelated lines are preserved on write."""

    def __init__(self, path: Path):
        self.path = path

    def read(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if not self.path.exists():
            return out
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            out[self._key(key)] = value.strip().strip('"').strip("'")
        return out

    def update(self, set_values: Mapping[str, str] | None = None, remove: Iterable[str] = ()) -> None:
        set_values, remove = dict(set_values or {}), set(remove)
        lines = self.path.read_text(encoding="utf-8").splitlines() if self.path.exists() else []
        kept, done = [], set()
        for line in lines:
            is_pair = "=" in line and not line.lstrip().startswith("#")
            key = self._key(line.split("=", 1)[0])
            if is_pair and key in remove:
                continue
            if is_pair and key in set_values:
                line = f"{key}={set_values[key]}"
                done.add(key)
            kept.append(line)
        kept += [f"{k}={v}" for k, v in set_values.items() if k not in done]
        if not self.path.exists() and not kept:
            return
        atomic_write_text(self.path, "\n".join(kept).strip() + "\n")

    @staticmethod
    def _key(raw: str) -> str:
        return raw.strip().removeprefix("export ").strip()


# --------------------------------------------------------------------------------------------
# The store the rest of the app uses
# --------------------------------------------------------------------------------------------
class CredentialStore:
    """Resolved credentials for this process, plus saving and clearing them.

    Values are resolved once at startup (environment > credential store > .env) and then kept in
    memory, so a key saved from Settings takes effect immediately, even over an environment variable.
    """

    def __init__(self, keyring: KeyringBackend, env_file: EnvFile,
                 environ: MutableMapping[str, str] | None = None):
        self._keyring = keyring
        self._env_file = env_file
        self._environ = os.environ if environ is None else environ
        self._values: dict[str, str] = {}
        self._lock = threading.Lock()
        self.migrated: list[str] = []

    # -- startup ---------------------------------------------------------------------------
    def load(self) -> "CredentialStore":
        self.migrated = self._migrate_env_file_to_keyring()
        file_values = self._env_file.read()
        # Unrelated settings kept in .env still load into the environment, as they always have.
        for key, value in file_values.items():
            if key not in NAMES:
                self._environ.setdefault(key, value)
        with self._lock:
            for name in NAMES:
                value = (self._environ.get(name, "").strip()
                         or self._keyring.get(name) or file_values.get(name) or "")
                if value:
                    self._values[name] = value
        return self

    def _migrate_env_file_to_keyring(self) -> list[str]:
        """Move keys sitting in plain text in .env into the credential store. Returns names moved."""
        if not self._keyring.available:
            return []
        plain = {k: v for k, v in self._env_file.read().items() if k in NAMES and v}
        moved = [k for k, v in plain.items() if self._keyring.set(k, v)]
        if moved:
            self._env_file.update(remove=moved)
        return moved

    # -- reading ---------------------------------------------------------------------------
    def get(self, name: str) -> str:
        with self._lock:
            return self._values.get(name, "").strip()

    def missing(self) -> list[str]:
        return [spec.name for spec in REQUIRED if not self.get(spec.name)]

    @property
    def configured(self) -> bool:
        return not self.missing()

    @property
    def location(self) -> str:
        """Where saved keys go, in plain English."""
        return self._keyring.label if self._keyring.available else ENV_FILE_LABEL

    @property
    def handoff_phone(self) -> str:
        """Your number for handoffs as +1XXXXXXXXXX, or '' if not set."""
        return to_e164(self.get(HANDOFF_PHONE)) or ""

    # -- writing ---------------------------------------------------------------------------
    def save(self, updates: Mapping[str, str]) -> str:
        """Save non-empty values (credential store first, .env as fallback) and apply them now.

        Returns where they were stored.
        """
        updates = {k: v for k, v in updates.items() if v}
        stored = {k for k, v in updates.items() if self._keyring.set(k, v)}
        leftover = {k: v for k, v in updates.items() if k not in stored}
        if stored:
            self._env_file.update(remove=stored)       # don't leave an old plain-text copy behind
        if leftover:
            self._env_file.update(set_values=leftover)
        with self._lock:
            self._values.update(updates)
        if not leftover:
            return self.location
        return ENV_FILE_LABEL if not stored else f"{self.location} and {ENV_FILE_LABEL}"

    def clear(self, name: str) -> None:
        self._keyring.delete(name)
        self._env_file.update(remove={name})
        with self._lock:
            self._values.pop(name, None)
