"""The parts of the Vapi API used to place and follow calls."""

from __future__ import annotations

import urllib.parse

from ..config import VAPI_BASE
from .http import JsonHttpClient, KeyProvider


class VapiClient:
    def __init__(self, api_key: KeyProvider, base_url: str = VAPI_BASE):
        self.http = JsonHttpClient(base_url, api_key)

    def create_call(self, request: dict) -> dict:
        return self.http.request("POST", "/call", request)

    def get_call(self, call_id: str) -> dict:
        return self.http.request("GET", f"/call/{urllib.parse.quote(call_id, safe='')}")

    def probe_phone_number(self, api_key: str, phone_number_id: str):
        """(status, body) for looking up a phone number with `api_key`; used to check settings."""
        return self.http.probe(f"/phone-number/{urllib.parse.quote(phone_number_id, safe='')}", api_key)
