"""Placing calls through Vapi and following them until they end."""

from __future__ import annotations

import time
from typing import Callable

from .. import voices
from ..brief import Brief
from ..config import CallOptions
from ..credentials import VAPI_API_KEY, VAPI_PHONE_NUMBER_ID, CredentialStore
from ..errors import ApiError, BriefError, CallAgentError, ConfigurationError, NetworkError
from ..integrations.vapi import VapiClient
from .assistant import AssistantFactory

StatusCallback = Callable[[str], None]

ENDED = "ended"
PHONE_ID_PLACEHOLDER = "<VAPI_PHONE_NUMBER_ID>"
SUMMARY_WAIT_ATTEMPTS = 6        # the summary can land a few seconds after the call ends
SUMMARY_WAIT_SECONDS = 5
MAX_CONSECUTIVE_POLL_FAILURES = 6


class CallService:
    def __init__(self, vapi: VapiClient, assistants: AssistantFactory, credentials: CredentialStore,
                 sleep: Callable[[float], None] = time.sleep):
        self._vapi = vapi
        self._assistants = assistants
        self._credentials = credentials
        self._sleep = sleep

    # -- building ----------------------------------------------------------------------------
    def request(self, brief: Brief, number: str, options: CallOptions) -> dict:
        """The full Vapi request for a call (also what --dry-run prints)."""
        return {
            "assistant": self._assistants.call_agent(brief, options, self._credentials.handoff_phone),
            "phoneNumberId": self._credentials.get(VAPI_PHONE_NUMBER_ID) or PHONE_ID_PLACEHOLDER,
            "customer": {"number": number},
        }

    def handoff_active(self, brief: Brief) -> bool:
        """True if this call would be able to bring you in: the brief allows it and your phone is set."""
        return brief.allows_handoff and bool(self._credentials.handoff_phone)

    # -- dialing -----------------------------------------------------------------------------
    def start(self, brief: Brief, number: str, options: CallOptions) -> str:
        """Dial. Returns the Vapi call id. Refuses briefs with unfilled blanks."""
        if brief.blanks:
            raise BriefError("The brief still has blanks to fill in: " + ", ".join(brief.blanks))
        self._require_calling_keys()
        return self._dial(self.request(brief, number, options))

    def preview_voice(self, voice_key: str, number: str, emotion_tags: bool, voice_model: str) -> str:
        """Ring `number` so you can hear a voice; it hangs up on its own. Returns the call id."""
        voice = voices.get(voice_key)
        if not voice:
            raise ValueError(f"Unknown voice: {voice_key}")
        self._require_calling_keys()
        return self._dial({
            "assistant": self._assistants.voice_preview(voice, emotion_tags, voice_model),
            "phoneNumberId": self._credentials.get(VAPI_PHONE_NUMBER_ID),
            "customer": {"number": number},
        })

    def _dial(self, request: dict) -> str:
        call_id = self._vapi.create_call(request).get("id")
        if not call_id:
            raise CallAgentError("Vapi accepted the call but didn't return a call id. "
                                 "Check Call Logs in the Vapi dashboard.")
        return call_id

    def _require_calling_keys(self) -> None:
        missing = [n for n in (VAPI_API_KEY, VAPI_PHONE_NUMBER_ID) if not self._credentials.get(n)]
        if missing:
            raise ConfigurationError(
                f"Missing {', '.join(missing)}. Add it in Settings (web page) or run "
                "callagent.py in Terminal to set it up.")

    # -- following ---------------------------------------------------------------------------
    def wait(self, call_id: str, on_status: StatusCallback, poll_seconds: float = 10) -> dict:
        """Poll until the call ends, reporting each status change. Returns the final call record.

        Brief network or server hiccups are retried; the call keeps running in the cloud either way.
        """
        last = None
        while True:
            self._sleep(poll_seconds)
            call = self._get_call_tolerantly(call_id, poll_seconds)
            if call.get("status") != last:
                last = call.get("status")
                on_status(last)
            if last == ENDED:
                break
        for _ in range(SUMMARY_WAIT_ATTEMPTS):
            if (call.get("analysis") or {}).get("summary"):
                break
            self._sleep(SUMMARY_WAIT_SECONDS)
            call = self._get_call_tolerantly(call_id, SUMMARY_WAIT_SECONDS)
        return call

    def _get_call_tolerantly(self, call_id: str, backoff: float) -> dict:
        failures = 0
        while True:
            try:
                return self._vapi.get_call(call_id)
            except (ApiError, NetworkError) as e:
                failures += 1
                if not e.transient or failures >= MAX_CONSECUTIVE_POLL_FAILURES:
                    raise CallAgentError(
                        f"Lost track of call {call_id}: {e}\nThe call itself may still be running; "
                        "check Call Logs in the Vapi dashboard.") from e
                self._sleep(backoff)
