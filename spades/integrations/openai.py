"""The parts of the OpenAI API the planner uses: the Responses API with web search."""

from __future__ import annotations

from ..config import OPENAI_BASE
from .http import JsonHttpClient, KeyProvider

PLANNING_TIMEOUT = 300       # web search can make a single reply take minutes


class OpenAIClient:
    def __init__(self, api_key: KeyProvider, base_url: str = OPENAI_BASE):
        self.http = JsonHttpClient(base_url, api_key)

    def respond(self, model: str, instructions: str, messages: list[dict], web_search: bool = True) -> str:
        """Run one Responses API turn and return the model's text output."""
        body = {"model": model, "instructions": instructions, "input": messages}
        if web_search:
            body["tools"] = [{"type": "web_search"}]
        return self.output_text(self.http.request("POST", "/v1/responses", body, timeout=PLANNING_TIMEOUT))

    @staticmethod
    def output_text(response: dict) -> str:
        return "".join(
            part.get("text", "")
            for item in response.get("output", []) if item.get("type") == "message"
            for part in item.get("content", []) if part.get("type") == "output_text")

    def probe_key(self, api_key: str):
        """(status, body) for listing models with `api_key`; used to check a key before saving it."""
        return self.http.probe("/v1/models", api_key)
