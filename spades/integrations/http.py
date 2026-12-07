"""A small JSON-over-HTTPS client (standard library only) shared by the OpenAI and Vapi clients."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

from ..config import USER_AGENT
from ..errors import ApiError, NetworkError

KeyProvider = Callable[[], str]


class JsonHttpClient:
    """Bearer-authenticated JSON requests against one base URL.

    The API key is fetched on every request, so a key changed in Settings applies immediately.
    """

    def __init__(self, base_url: str, api_key: KeyProvider, timeout: float = 60):
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None, timeout: float | None = None,
                api_key: str | None = None) -> dict:
        """Send a request and return the parsed JSON reply. Raises ApiError or NetworkError."""
        url = self.base_url + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers=self._headers(api_key, json_body=data is not None))
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            raise ApiError(method, url, e.code, e.read().decode(errors="replace")) from None
        except urllib.error.URLError as e:
            raise NetworkError(method, url, str(e.reason)) from None
        except OSError as e:                     # timeouts and dropped connections
            raise NetworkError(method, url, str(e) or type(e).__name__) from None
        try:
            return json.loads(raw or "{}")
        except json.JSONDecodeError:
            raise ApiError(method, url, None, "The reply wasn't JSON:\n" + raw[:500]) from None

    def probe(self, path: str, api_key: str, timeout: float = 20) -> tuple[int | None, Any]:
        """GET `path` with a specific key, never raising.

        Returns (HTTP status or None if unreachable, parsed JSON or raw text or error reason).
        """
        url = self.base_url + path
        req = urllib.request.Request(url, headers=self._headers(api_key, json_body=False))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status, raw = resp.status, resp.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read().decode(errors="replace")
        except (urllib.error.URLError, OSError) as e:
            return None, str(getattr(e, "reason", e))
        try:
            return status, json.loads(raw)
        except json.JSONDecodeError:
            return status, raw

    def _headers(self, api_key: str | None, json_body: bool) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {api_key if api_key is not None else self._api_key()}",
                   "Accept": "application/json", "User-Agent": USER_AGENT}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers
