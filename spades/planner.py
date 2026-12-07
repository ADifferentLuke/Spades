"""The planning half: turns a plain-English request into questions, a refusal, or a call brief.

The planner is a stateless service. Callers own the conversation history (a list of
{"role", "content"} messages) and append each turn's raw reply to it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Union

from .brief import Brief
from .errors import PlannerError
from .integrations.openai import OpenAIClient
from .prompts import PromptLibrary

JSON_RETRY_NUDGE = "That wasn't a single valid JSON object. Reply again with only the JSON."


# --------------------------------------------------------------------------------------------
# Replies
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Questions:
    message: str
    questions: list[dict]          # [{"id", "question", "why"}], as shown on the page


@dataclass(frozen=True)
class Ready:
    title: str
    brief: Brief
    phone_number: str = ""
    phone_number_source: str = ""
    verify: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Decline:
    message: str


@dataclass(frozen=True)
class Unexpected:
    raw: str

    @property
    def message(self) -> str:
        return "The planner sent something unexpected:\n" + self.raw


PlannerReply = Union[Questions, Ready, Decline, Unexpected]


@dataclass(frozen=True)
class PlannerTurn:
    reply: PlannerReply
    raw: str                        # the exact text to append to the history as the assistant turn


def parse_json_object(text: str) -> dict | None:
    """The JSON object in a reply: fenced in ```json, or the outermost {...}."""
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{"): text.rfind("}") + 1]
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def interpret(data: dict, raw: str) -> PlannerReply:
    status = data.get("status")
    if status == "decline":
        return Decline(str(data.get("message") or "I can't set up that call."))
    if status == "questions":
        questions = [q for q in data.get("questions") or [] if isinstance(q, dict) and q.get("question")]
        return Questions(str(data.get("message") or ""), questions)
    if status == "ready" and isinstance(data.get("brief_markdown"), str):
        return Ready(title=str(data.get("title") or "call"),
                     brief=Brief.of(data["brief_markdown"]),
                     phone_number=str(data.get("phone_number") or ""),
                     phone_number_source=str(data.get("phone_number_source") or ""),
                     verify=[str(v) for v in data.get("verify") or []])
    return Unexpected(raw)


# --------------------------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------------------------
class Planner:
    def __init__(self, openai: OpenAIClient, prompts: PromptLibrary,
                 handoff_available: Callable[[], bool], model: str,
                 today: Callable[[], date] = date.today):
        self._openai = openai
        self._prompts = prompts
        self._handoff_available = handoff_available
        self.model = model
        self._today = today

    def ask(self, history: list[dict], model: str | None = None) -> PlannerTurn:
        """One planning turn for `history` (which must end with the user's message).

        If the reply isn't valid JSON, asks once more for just the JSON (that retry isn't added to
        the caller's history). Raises PlannerError if the second reply isn't usable either.
        """
        model = model or self.model
        instructions = self._prompts.planner_instructions(self._today(), self._handoff_available())
        raw = self._openai.respond(model, instructions, history)
        data = parse_json_object(raw)
        if data is None:
            retry = history + [{"role": "assistant", "content": raw},
                               {"role": "user", "content": JSON_RETRY_NUDGE}]
            raw = self._openai.respond(model, instructions, retry)
            data = parse_json_object(raw)
            if data is None:
                raise PlannerError("The planner didn't return usable JSON. Raw reply:\n" + raw)
        return PlannerTurn(interpret(data, raw), raw)
