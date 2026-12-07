"""The text that shapes the planner and the voice agent, loaded from the prompts/ folder.

Files are read on every use, so edits take effect on the next plan or call without a restart.

    planner.md            how the planner thinks, asks, refuses, and formats the brief
    call_rules.md         rules for every call (honesty, phone menus, hold, recap, endings)
    handoff_rules.md      added when the brief allows bringing you into the call
    no_handoff_rules.md   added when it doesn't
    emotion_rules.md      added for expressive voices with tone changes turned on
    handoff_screener.md   the short-lived helper that rings you during a handoff
    handoff_summary.md    how that helper briefs you on who's on the line
    call_summary.md       the post-call summary written for you
    outcome_schema.json   the fields extracted into each call report
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

EXAMPLE_PLACEHOLDER = "{example_brief}"

HANDOFF_AVAILABLE = (
    "Handoff is available: the user has set a phone number where the agent can bring them "
    "into the call. Ask whether they'll be able to answer during this call, unless they said.")
HANDOFF_UNAVAILABLE = (
    "Handoff is NOT available: the user hasn't set a handoff phone in Settings. Write "
    "'HANDOFF: not allowed' and don't ask about it. If their request needs them on the call, "
    "mention they can add their phone in Settings to enable handoff.")


class PromptLibrary:
    def __init__(self, folder: Path, example_brief: Path):
        self.folder = folder
        self.example_brief = example_brief

    def text(self, name: str) -> str:
        return (self.folder / name).read_text(encoding="utf-8").strip()

    def planner_instructions(self, today: date, handoff_available: bool) -> str:
        prompt = (self.folder / "planner.md").read_text(encoding="utf-8")
        example = self.example_brief.read_text(encoding="utf-8")
        handoff = HANDOFF_AVAILABLE if handoff_available else HANDOFF_UNAVAILABLE
        return (prompt.replace(EXAMPLE_PLACEHOLDER, example)
                + f"\n\nToday's date is {today:%A, %B %d, %Y}.\n\n{handoff}")

    @property
    def call_rules(self) -> str:
        return self.text("call_rules.md")

    @property
    def handoff_rules(self) -> str:
        return self.text("handoff_rules.md")

    @property
    def no_handoff_rules(self) -> str:
        return self.text("no_handoff_rules.md")

    @property
    def emotion_rules(self) -> str:
        return self.text("emotion_rules.md")

    @property
    def handoff_screener(self) -> str:
        return self.text("handoff_screener.md")

    @property
    def handoff_summary(self) -> str:
        return self.text("handoff_summary.md")

    @property
    def call_summary(self) -> str:
        return self.text("call_summary.md")

    @property
    def outcome_schema(self) -> dict:
        return json.loads(self.text("outcome_schema.json"))
