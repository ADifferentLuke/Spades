"""Checking keys with OpenAI and Vapi before they're saved."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .credentials import OPENAI_API_KEY, VAPI_API_KEY, VAPI_PHONE_NUMBER_ID
from .integrations.openai import OpenAIClient
from .integrations.vapi import VapiClient

CLOUDFLARE_BLOCK = "1010"     # Cloudflare's "browser signature banned" code, not a bad key


@dataclass(frozen=True)
class Check:
    ok: bool | None           # None: couldn't tell (network trouble, unexpected reply)
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class VerificationResult:
    checks: dict[str, Check]
    from_number: str = ""     # the number your calls will come from, when Vapi found it

    def failed(self, names) -> list[str]:
        return [n for n in names if n in self.checks and self.checks[n].ok is False]

    def to_dict(self) -> dict:
        out: dict = {name: check.to_dict() for name, check in self.checks.items()}
        if self.from_number:
            out["from_number"] = self.from_number
        return out


class KeyVerifier:
    def __init__(self, openai: OpenAIClient, vapi: VapiClient):
        self._openai = openai
        self._vapi = vapi

    def verify(self, openai_key: str, vapi_key: str, phone_number_id: str) -> VerificationResult:
        checks = {OPENAI_API_KEY: self._check_openai(openai_key)}
        vapi_checks, from_number = self._check_vapi(vapi_key, phone_number_id)
        checks.update(vapi_checks)
        return VerificationResult(checks, from_number)

    def _check_openai(self, key: str) -> Check:
        status, body = self._openai.probe_key(key)
        if status == 200:
            return Check(True, "OpenAI accepted the key.")
        if status in (401, 403):
            return Check(False, "OpenAI rejected this key. Check you copied all of it.")
        return Check(None, f"Couldn't check with OpenAI ({status or body}).")

    def _check_vapi(self, key: str, phone_number_id: str) -> tuple[dict[str, Check], str]:
        status, body = self._vapi.probe_phone_number(key, phone_number_id)
        if status == 200 and isinstance(body, dict):
            number = body.get("number", "")
            provider = f" ({body['provider']})" if body.get("provider") else ""
            return {VAPI_API_KEY: Check(True, "Vapi accepted the key."),
                    VAPI_PHONE_NUMBER_ID: Check(True, f"Found your number: {number or '?'}{provider}")}, number
        if status in (401, 403) and CLOUDFLARE_BLOCK not in str(body):
            return {VAPI_API_KEY: Check(False, "Vapi rejected this key. Use the Private key, not the Public one."),
                    VAPI_PHONE_NUMBER_ID: Check(None, "Can't check the number until the Vapi key works.")}, ""
        if status in (400, 404):
            return {VAPI_API_KEY: Check(True, "Vapi accepted the key."),
                    VAPI_PHONE_NUMBER_ID: Check(False, "Vapi has no phone number with this ID. "
                                                       "Copy the ID, not the phone number itself.")}, ""
        unknown = Check(None, f"Couldn't check with Vapi ({status or body}).")
        return {VAPI_API_KEY: unknown, VAPI_PHONE_NUMBER_ID: unknown}, ""
