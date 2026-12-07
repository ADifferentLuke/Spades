"""The messages the page shows in a conversation.

Messages are plain dicts because they're saved verbatim in sessions/<id>.json and rendered by
web/app.js. Every message has "id", "role", "text" and "time" (added by the session); the
builders below add the role-specific fields. Keep field names stable: old sessions depend on them.
"""

from __future__ import annotations

from ..brief import Brief
from ..reports import CallReport

YOU, AGENT, NOTE, STATUS, ERROR = "you", "agent", "note", "status", "error"
QUESTIONS, BRIEF, REPORT = "questions", "brief", "report"

HANDOFF_NOTE = ("The agent transferred the call to your phone. The transcript and summary stop "
                "there; anything said after that isn't recorded here.")
NO_SUMMARY = "(No summary came back. Check the Vapi dashboard.)"

CALL_STATUS_TEXT = {
    "queued": "Queued…",
    "ringing": "Ringing…",
    "in-progress": "Connected. The agent is on the call (menus, hold and the conversation happen now).",
    "forwarding": "Being transferred…",
    "ended": "Call ended. Fetching the summary…",
}


def simple(role: str, text: str) -> dict:
    return {"role": role, "text": text}


def call_status(status: str) -> dict:
    return simple(STATUS, CALL_STATUS_TEXT.get(status, f"Status: {status}"))


def questions(message: str, items: list[dict]) -> dict:
    return {"role": QUESTIONS, "text": message, "questions": items}


def handoff_state(brief: Brief, phone: str) -> dict:
    """What the plan card says about handoff, and which way its toggle button goes."""
    allowed = brief.allows_handoff
    if allowed and phone:
        text = f"On: if the rep needs you, the agent will ring {phone}"
    elif allowed:
        text = "Allowed in the plan, but no phone is set. Add yours in Settings."
    else:
        text = "Off: the agent won't bring you into the call"
    return {"on": bool(allowed and phone), "allowed": allowed, "text": text}


def brief_card(note: str, brief: Brief, number: str, source: str, verify: list[str],
               path: str, handoff: dict) -> dict:
    warnings = list(brief.warnings)
    if brief.blanks:
        warnings.append(f"Unfilled blanks: {', '.join(brief.blanks)}")
    return {"role": BRIEF, "text": note, "brief": brief.text, "number": number, "source": source,
            "verify": verify, "warnings": warnings, "path": path, "handoff": handoff}


def report_card(report: CallReport, path: str, test: bool) -> dict:
    return {"role": REPORT,
            "handed_off": report.handed_off,
            "handoff_note": HANDOFF_NOTE if report.handed_off else "",
            "text": report.summary or NO_SUMMARY,
            "outcome": report.outcome,
            "transcript": report.transcript,
            "recording": report.recording_url,
            "ended": report.ended_reason,
            "cost": report.cost,
            "path": path,
            "test": test}
