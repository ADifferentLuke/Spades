"""Test doubles for the outside world: OpenAI, Vapi, the OS keyring, and a project folder."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from spades.app import App
from spades.config import PROJECT_ROOT, Paths
from spades.credentials import CredentialStore, EnvFile


class FakeKeyring:
    label = "Fake Keychain"

    def __init__(self, available: bool = True):
        self.available = available
        self.values: dict[str, str] = {}

    def get(self, name):
        return self.values.get(name) if self.available else None

    def set(self, name, value):
        if not self.available:
            return False
        self.values[name] = value
        return True

    def delete(self, name):
        self.values.pop(name, None)


class FakeOpenAI:
    """Replies with queued planner outputs (dicts are sent as JSON text)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.probe_status = 200

    def queue(self, *replies):
        self.replies += replies

    def respond(self, model, instructions, messages, web_search=True):
        self.calls.append({"model": model, "instructions": instructions, "messages": list(messages)})
        reply = self.replies.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)

    def probe_key(self, api_key):
        return self.probe_status, {}


class FakeVapi:
    """Accepts calls and plays back a scripted list of call states for get_call."""

    def __init__(self, states=None, final=None):
        self.created: list[dict] = []
        self.states = list(states or ["ringing", "in-progress", "ended"])
        self.final = final or {"status": "ended", "endedReason": "customer-ended-call",
                               "analysis": {"summary": "All sorted.", "structuredData": {"reached_human": True}},
                               "artifact": {"transcript": "AI: hi", "recordingUrl": "https://rec"}, "cost": 0.42}
        self.errors: list[Exception] = []
        self.phone_probe = (200, {"number": "+15550001111", "provider": "twilio"})

    def create_call(self, request):
        self.created.append(request)
        return {"id": f"call-{len(self.created)}"}

    def get_call(self, call_id):
        if self.errors:
            raise self.errors.pop(0)
        status = self.states.pop(0) if self.states else "ended"
        return self.final if status == "ended" else {"status": status}

    def probe_phone_number(self, api_key, phone_number_id):
        return self.phone_probe


def make_project() -> Path:
    """A throwaway project folder with the real prompts, example and web assets."""
    root = Path(tempfile.mkdtemp(prefix="spades-test-"))
    for folder in ("prompts", "examples", "web"):
        shutil.copytree(PROJECT_ROOT / folder, root / folder)
    return root


def make_app(root: Path | None = None, keys: dict | None = None, openai=None, vapi=None,
             keyring: FakeKeyring | None = None) -> App:
    root = root or make_project()
    paths = Paths(root)
    env = {"OPENAI_API_KEY": "sk-test-0000000000", "VAPI_API_KEY": "vapi-0000000000",
           "VAPI_PHONE_NUMBER_ID": "pn-1"} if keys is None else dict(keys)
    creds = CredentialStore(keyring or FakeKeyring(), EnvFile(paths.env_file), environ=env).load()
    app = App.create(paths, credentials=creds, openai=openai or FakeOpenAI(), vapi=vapi or FakeVapi())
    app.calls._sleep = lambda seconds: None
    return app


READY_BRIEF = """# Call brief: test
## Facts
- Account holder: Pat
## Tone ladder
MAXIMUM TONE FOR THIS CALL: firm
## Handoff
HANDOFF: not allowed
## When to end the call
- After a reference number.
"""


def ready_reply(**overrides) -> dict:
    reply = {"status": "ready", "title": "test-call", "phone_number": "+18005551234",
             "phone_number_source": "official site", "brief_markdown": READY_BRIEF,
             "verify": ["Check the hours"]}
    reply.update(overrides)
    return reply
