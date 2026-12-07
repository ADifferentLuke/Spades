"""The call brief: the markdown plan the voice agent follows, and where briefs are saved."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .storage import atomic_write_text

_BLANK = re.compile(r"\[\[FILL[^\]]*\]\]")
_HANDOFF_ALLOWED = re.compile(r"^\s*HANDOFF\s*:\s*(allowed|on|yes)\b", re.I | re.M)
_HANDOFF_ANY = re.compile(r"^\s*HANDOFF\s*:.*$", re.I | re.M)
_END_SECTION = re.compile(r"^## When to end the call", re.M)
MAX_TONE_MARKER = "MAXIMUM TONE"


@dataclass(frozen=True)
class Brief:
    text: str

    @classmethod
    def of(cls, text: str) -> "Brief":
        """A brief normalized to end with exactly one newline."""
        return cls(text.rstrip() + "\n")

    @property
    def blanks(self) -> list[str]:
        """Unfilled [[FILL: ...]] placeholders, sorted and de-duplicated."""
        return sorted(set(_BLANK.findall(self.text)))

    @property
    def warnings(self) -> list[str]:
        out = []
        if MAX_TONE_MARKER not in self.text:
            out.append("The brief has no 'MAXIMUM TONE' line, so the agent may escalate fully.")
        return out

    @property
    def allows_handoff(self) -> bool:
        return bool(_HANDOFF_ALLOWED.search(self.text))

    def with_handoff(self, on: bool) -> "Brief":
        """This brief with its HANDOFF line rewritten (or a Handoff section added if it has none)."""
        line = "HANDOFF: allowed" if on else "HANDOFF: not allowed"
        if _HANDOFF_ANY.search(self.text):
            return Brief(_HANDOFF_ANY.sub(line, self.text, count=1))
        section = f"## Handoff\n\n{line}\n"
        if on:
            section += ("- Bring the account holder in if the rep insists on speaking with them or "
                        "needs information you may not share. Use the tone ladder first.\n")
        section += "\n"
        m = _END_SECTION.search(self.text)
        if m:
            return Brief(self.text[:m.start()] + section + self.text[m.start():])
        return Brief(self.text.rstrip() + "\n\n" + section)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "call"


class BriefStore:
    """Briefs are saved as briefs/<date>_<slug>.md so you can read or edit them."""

    def __init__(self, folder: Path):
        self.folder = folder

    def new_path(self, title: str, today: date | None = None) -> Path:
        return self.folder / f"{today or date.today():%Y-%m-%d}_{slugify(title or 'call')}.md"

    def save(self, path: Path, brief: Brief) -> None:
        atomic_write_text(path, brief.text)

    @staticmethod
    def load(path: Path) -> Brief:
        return Brief(path.read_text(encoding="utf-8"))
