"""The History sidebar: saved sessions, plus briefs and reports from before sessions were saved.

History entries have three kinds of id:

    2026-12-06_150533                       a saved session (sessions/<id>.json)
    report~2026-12-04_1930_wm-foo_TEST      an older call report, shown with its plan if found
    brief~2026-12-04_wm-foo                 an older plan that was never called
"""

from __future__ import annotations

import glob
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator

from ..config import Paths
from ..reports import TEST_SUFFIX, ReportStore
from ..storage import atomic_write_json, is_file_in, read_json
from . import messages as msg

SAFE_ID = re.compile(r"^[A-Za-z0-9_.~-]+$")
REPORT_PREFIX, BRIEF_PREFIX = "report~", "brief~"
TITLE_LENGTH = 80


# --------------------------------------------------------------------------------------------
# Titles, statuses and names
# --------------------------------------------------------------------------------------------
def session_title(messages: list[dict]) -> str:
    first = next((m["text"] for m in messages if m.get("role") == msg.YOU), "")
    first = " ".join(first.split())
    return (first[:TITLE_LENGTH] + "…") if len(first) > TITLE_LENGTH else (first or "Untitled")


def session_status(messages: list[dict], state: str | None = None) -> str:
    reports = [m for m in messages if m.get("role") == msg.REPORT]
    if state == "calling":
        return "in progress"
    if reports:
        return "test call" if all(r.get("test") for r in reports) else "called"
    if any(m.get("role") == msg.BRIEF for m in messages):
        return "planned"
    return "planning"


def slug_of(stem: str) -> str:
    """'2026-12-04_1930_wm-foo_TEST' or '2026-12-04_wm-foo' -> 'wm-foo'"""
    s = re.sub(r"^\d{4}-\d{2}-\d{2}_(\d{4}_)?", "", stem)
    return re.sub(f"{TEST_SUFFIX}$", "", s)


def pretty(slug: str) -> str:
    """'wm-henrietta-leaf-pickup' -> 'WM henrietta leaf pickup' (short vowel-less words read as acronyms)."""
    words = [w.upper() if len(w) <= 4 and not re.search(r"[aeiouy]", w) else w
             for w in slug.split("-") if w]
    text = " ".join(words)
    return (text[0].upper() + text[1:]) if text else "Untitled"


def created_from_report_stem(stem: str) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})_", stem)
    return f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00" if m else ""


def created_from_mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")


# --------------------------------------------------------------------------------------------
# Saved sessions
# --------------------------------------------------------------------------------------------
class SessionStore:
    """sessions/<id>.json files."""

    def __init__(self, folder: Path):
        self.folder = folder

    def path(self, session_id: str) -> Path:
        return self.folder / f"{session_id}.json"

    def save(self, record: dict) -> None:
        atomic_write_json(self.path(record["id"]), record)

    def load(self, session_id: str) -> dict | None:
        data = read_json(self.path(session_id))
        return data if isinstance(data, dict) else None

    def records(self) -> Iterator[dict]:
        if not self.folder.exists():
            return
        for f in self.folder.glob("*.json"):
            data = read_json(f)
            if isinstance(data, dict) and data.get("id"):
                yield data

    def unused_id(self, base: str) -> str:
        """`base`, or `base-2`, `base-3`... if a session with that id is already saved."""
        candidate, n = base, 1
        while self.path(candidate).exists():
            n += 1
            candidate = f"{base}-{n}"
        return candidate


@dataclass(frozen=True)
class Current:
    """What History needs to know about the session you're working on right now."""

    id: str
    created: str = ""
    state: str = "new"
    messages: tuple = ()
    brief_path: str = ""


# --------------------------------------------------------------------------------------------
# History
# --------------------------------------------------------------------------------------------
class History:
    def __init__(self, paths: Paths, store: SessionStore):
        self.paths = paths
        self.store = store

    # -- listing ---------------------------------------------------------------------------
    def list(self, current: Current) -> list[dict]:
        items: list[dict] = []
        used_reports: set[str] = set()
        used_briefs: set[str] = set()

        for d in self.store.records():
            msgs = d.get("messages", [])
            live = d["id"] == current.id
            used_reports |= {m.get("path") for m in msgs if m.get("role") == msg.REPORT}
            used_briefs |= {m.get("path") for m in msgs if m.get("role") == msg.BRIEF} | {d.get("brief_path")}
            items.append({"id": d["id"], "title": d.get("title") or session_title(msgs),
                          "created": d.get("created", ""), "current": live,
                          "status": session_status(msgs, current.state if live else d.get("state"))})

        # Older calls and plans made before sessions were saved.
        for f in self._sorted(self.paths.reports, "*.json"):
            if self._rel(f.with_suffix(".md")) in used_reports:
                continue
            slug = slug_of(f.stem)
            used_briefs |= {self._rel(b) for b in self._briefs_for(slug)}
            items.append({"id": REPORT_PREFIX + f.stem, "title": pretty(slug),
                          "created": created_from_report_stem(f.stem), "current": False, "older": True,
                          "status": "test call" if f.stem.endswith(TEST_SUFFIX) else "called"})
        for f in self._sorted(self.paths.briefs, "*.md"):
            if self._rel(f) in used_briefs:
                continue
            items.append({"id": BRIEF_PREFIX + f.stem, "title": pretty(slug_of(f.stem)),
                          "created": created_from_mtime(f), "status": "planned", "current": False, "older": True})

        if current.messages and not any(i["current"] for i in items):
            items.append({"id": current.id, "title": session_title(list(current.messages)),
                          "created": current.created, "status": session_status(list(current.messages), current.state),
                          "current": True})
        return sorted(items, key=lambda i: i["created"], reverse=True)

    # -- viewing ---------------------------------------------------------------------------
    def load(self, sid: str) -> dict | None:
        """A history entry's messages, for the read-only view."""
        if not SAFE_ID.match(sid or ""):
            return None
        if sid.startswith(REPORT_PREFIX):
            return self._load_older_report(sid[len(REPORT_PREFIX):])
        if sid.startswith(BRIEF_PREFIX):
            f = self.paths.briefs / f"{sid[len(BRIEF_PREFIX):]}.md"
            if not f.exists():
                return None
            return {"id": sid, "title": pretty(slug_of(f.stem)), "created": created_from_mtime(f),
                    "messages": [self._older_brief_message(f)], "older": True}
        d = self.store.load(sid)
        if d is None:
            return None
        return {"id": sid, "title": d.get("title", ""), "created": d.get("created", ""),
                "messages": d.get("messages", [])}

    def _load_older_report(self, stem: str) -> dict | None:
        f = self.paths.reports / f"{stem}.json"
        if not f.exists():
            return None
        messages = []
        briefs = self._briefs_for(slug_of(stem))
        if briefs:
            messages.append(self._older_brief_message(briefs[-1]))
        card = msg.report_card(ReportStore.load(f), self._rel(f.with_suffix(".md")), stem.endswith(TEST_SUFFIX))
        messages.append({"id": len(messages), "time": "", **card})
        return {"id": REPORT_PREFIX + stem, "title": pretty(slug_of(stem)),
                "created": created_from_report_stem(stem), "messages": messages, "older": True}

    def _older_brief_message(self, path: Path) -> dict:
        return {"id": 0, "role": msg.BRIEF, "text": "", "brief": path.read_text(encoding="utf-8"),
                "number": "(not recorded)", "source": "", "verify": [], "warnings": [],
                "path": self._rel(path), "time": ""}

    # -- deleting --------------------------------------------------------------------------
    def files_of(self, sid: str, current: Current) -> list[Path]:
        """Every file that makes up a history entry: the session record, its plan(s) and report(s)."""
        if not SAFE_ID.match(sid or ""):
            return []
        briefs, reports = self.paths.briefs, self.paths.reports
        files: list[Path] = []
        if sid.startswith(REPORT_PREFIX):
            stem = sid[len(REPORT_PREFIX):]
            files += [reports / f"{stem}.json", reports / f"{stem}.md"]
            # Its plan is found by name; never take a plan that belongs to a saved session.
            owned = {d.get("brief_path") for d in self.store.records()} | {current.brief_path}
            files += [b for b in self._briefs_for(slug_of(stem)) if self._rel(b) not in owned]
        elif sid.startswith(BRIEF_PREFIX):
            files.append(briefs / f"{sid[len(BRIEF_PREFIX):]}.md")
        else:
            files.append(self.store.path(sid))
            d = self.store.load(sid) or {}
            msgs = list(current.messages) if sid == current.id else d.get("messages", [])
            paths = {d.get("brief_path")} | {m.get("path") for m in msgs
                                             if m.get("role") in (msg.BRIEF, msg.REPORT)}
            for rel in filter(None, paths):
                p = self.paths.root / rel
                files.append(p)
                if p.parent.name == reports.name:
                    files.append(p.with_suffix(".json"))
        allowed = (self.store.folder, briefs, reports)
        return [p for p in dict.fromkeys(files) if any(is_file_in(p, a) for a in allowed)]

    def delete(self, sid: str, current: Current) -> list[str]:
        """Permanently delete a history entry's files. Returns what was removed."""
        removed = []
        for p in self.files_of(sid, current):
            try:
                p.unlink()
                removed.append(self._rel(p))
            except OSError:
                pass
        return removed

    # -- helpers ---------------------------------------------------------------------------
    def _briefs_for(self, slug: str) -> list[Path]:
        return self._sorted(self.paths.briefs, f"*_{glob.escape(slug)}.md")

    @staticmethod
    def _sorted(folder: Path, pattern: str) -> list[Path]:
        return sorted(folder.glob(pattern)) if folder.exists() else []

    def _rel(self, path: Path) -> str:
        return self.paths.relative(path)
