"""Call reports: what came back from Vapi after a call, and how it's saved.

Each call is saved twice in call_reports/: the raw Vapi record as <date>_<time>_<label>.json and a
readable summary as the matching .md file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .storage import atomic_write_text

TEST_SUFFIX = "_TEST"
HANDED_OFF_REASON = "assistant-forwarded-call"


@dataclass(frozen=True)
class CallReport:
    """A read-only view over a finished Vapi call record."""

    call: dict

    @property
    def _analysis(self) -> dict:
        return self.call.get("analysis") or {}

    @property
    def _artifact(self) -> dict:
        return self.call.get("artifact") or {}

    @property
    def summary(self) -> str:
        return self._analysis.get("summary") or self.call.get("summary") or ""

    @property
    def outcome(self) -> dict:
        return self._analysis.get("structuredData") or {}

    @property
    def transcript(self) -> str:
        return self._artifact.get("transcript") or self.call.get("transcript") or ""

    @property
    def recording_url(self) -> str:
        return self._artifact.get("recordingUrl") or self.call.get("recordingUrl") or ""

    @property
    def ended_reason(self) -> str:
        return self.call.get("endedReason", "") or ""

    @property
    def cost(self):
        return self.call.get("cost")

    @property
    def handed_off(self) -> bool:
        return self.ended_reason == HANDED_OFF_REASON

    def markdown(self, label: str) -> str:
        c = self.call
        return "\n".join([
            f"# Call report: {label}",
            "",
            f"- Started: {c.get('startedAt', '?')}",
            f"- Ended: {c.get('endedAt', '?')}  (reason: {c.get('endedReason', '?')})",
            f"- Cost: ${c.get('cost', '?')}",
            f"- Recording: {self.recording_url or '(none)'}",
            "", "## Summary", "",
            self.summary or "(no summary)",
            "", "## Outcome", "", "```json",
            json.dumps(self.outcome, indent=2),
            "```", "", "## Transcript", "",
            self.transcript or "(no transcript)",
            "",
        ])


def report_label(brief_stem: str, test: bool) -> str:
    return brief_stem + (TEST_SUFFIX if test else "")


class ReportStore:
    def __init__(self, folder: Path):
        self.folder = folder

    def save(self, call: dict, label: str, now: datetime | None = None) -> Path:
        """Save the raw record and the readable report. Returns the .md path."""
        label = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", label)   # the file name already starts with a date
        stem = f"{now or datetime.now():%Y-%m-%d_%H%M}_{label}"
        atomic_write_text(self.folder / f"{stem}.json", json.dumps(call, indent=2))
        md = self.folder / f"{stem}.md"
        atomic_write_text(md, CallReport(call).markdown(label))
        return md

    @staticmethod
    def load(json_path: Path) -> CallReport:
        return CallReport(json.loads(json_path.read_text(encoding="utf-8")))
