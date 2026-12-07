"""The web page's working session: request → questions → brief → call → report.

`Workspace` owns the one session you're working on. Requests from the page never block: anything
slow (planning, a call) runs on a background worker, and the page polls `snapshot()` to see
progress. All state changes happen under one lock, and `version` increases on every visible
change so the page knows when to re-render.
"""

from __future__ import annotations

import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable

from ..app import App
from ..brief import Brief
from ..errors import CallAgentError
from ..phone import is_e164, to_e164
from ..planner import Decline, Questions, Ready, Unexpected
from ..reports import CallReport, report_label
from . import commands, messages as msg
from .commands import Dial, SetHandoff, SetNumber
from .history import Current, SessionStore, session_title

ENTERED_BY_YOU = "entered by you"

Runner = Callable[[Callable[[], None]], None]


def run_in_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, daemon=True).start()


class State(str, Enum):
    NEW = "new"
    QUESTIONS = "questions"
    READY = "ready"
    CALLING = "calling"
    DONE = "done"


@dataclass
class Conversation:
    """Everything one session knows. Saved to sessions/<id>.json as it changes."""

    id: str
    created: str
    state: State = State.NEW
    messages: list[dict] = field(default_factory=list)       # what the page shows
    planner_history: list[dict] = field(default_factory=list)  # what the planner sees
    brief: Brief | None = None
    brief_path: Path | None = None
    number: str = ""
    number_source: str = ""
    verify: list[str] = field(default_factory=list)

    @classmethod
    def start(cls, session_id: str, now: datetime) -> "Conversation":
        return cls(id=session_id, created=now.isoformat(timespec="seconds"))


class Workspace:
    def __init__(self, app: App, store: SessionStore, runner: Runner = run_in_thread,
                 clock: Callable[[], datetime] = datetime.now, poll_seconds: float = 5):
        self.app = app
        self.store = store
        self._run = runner
        self._clock = clock
        self._poll_seconds = poll_seconds
        self._lock = threading.RLock()
        self._version = 0
        self.busy = False
        self.conv = self._new_conversation()

    # ===========================================================================================
    # Read side
    # ===========================================================================================
    def snapshot(self) -> dict:
        with self._lock:
            c = self.conv
            return {"id": c.id, "state": c.state.value, "busy": self.busy, "version": self._version,
                    "messages": list(c.messages), "number": c.number,
                    "brief": c.brief.text if c.brief else ""}

    @property
    def current_id(self) -> str:
        with self._lock:
            return self.conv.id

    @property
    def occupied(self) -> bool:
        """True while planning or a call is in progress (nothing may reset or delete it)."""
        with self._lock:
            return self.busy or self.conv.state is State.CALLING

    def current(self) -> Current:
        """What History needs to know about this session."""
        with self._lock:
            c = self.conv
            return Current(id=c.id, created=c.created, state=c.state.value,
                           messages=tuple(c.messages), brief_path=self._rel(c.brief_path))

    # ===========================================================================================
    # Commands from the page
    # ===========================================================================================
    def submit(self, text: str) -> None:
        """Handle what you typed (or a button sent). Slow work continues in the background."""
        text = text.strip()
        if not text:
            return
        # Check and claim the session in one step, so two requests arriving together
        # (a double-click, two tabs) can't both start work and place two calls.
        with self._lock:
            if self.busy:
                return
            if self.conv.state is State.CALLING:
                self._add(msg.simple(msg.NOTE, "A call is in progress. You'll see the result here when it ends."))
                return
            if self.conv.state is State.DONE:
                self._replace_conversation()
            self.busy = True
            self._add(msg.simple(msg.YOU, text))
        self._run(lambda: self._work(text))

    def save_edit(self, text: str) -> None:
        """Replace the brief with your hand-edited version."""
        with self._lock:
            if self.conv.state is not State.READY or self.busy:
                return
            self._set_brief(Brief.of(text))
            self._tell_planner("I edited the brief by hand. This is now the current version:\n\n"
                               + self.conv.brief.text, "using your edited brief")
            self._show_brief("Saved your edits.")

    def reset(self) -> None:
        """Start a new session (the old one stays in History). Ignored while busy or calling."""
        with self._lock:
            if not self.occupied:
                self._replace_conversation()

    def forget_current(self) -> None:
        """The current session's files were deleted: start fresh."""
        with self._lock:
            self._replace_conversation()

    # ===========================================================================================
    # Background work
    # ===========================================================================================
    def _work(self, text: str) -> None:
        try:
            with self._lock:
                command = commands.parse(text) if self.conv.state is State.READY else None
            if isinstance(command, Dial):
                self._dial(command)
            elif isinstance(command, SetHandoff):
                self._set_handoff(command.on)
            elif isinstance(command, SetNumber):
                self._set_number(command.text)
            else:
                self._plan(text)
        except CallAgentError as e:
            self._add(msg.simple(msg.ERROR, str(e)))
        except Exception as e:   # keep the page usable whatever happens; details go to Terminal
            traceback.print_exc()
            self._add(msg.simple(msg.ERROR, f"{type(e).__name__}: {e}"))
        finally:
            with self._lock:
                self.busy = False
                self._touch()

    # -- planning --------------------------------------------------------------------------
    def _plan(self, text: str) -> None:
        with self._lock:
            self.conv.planner_history.append({"role": "user", "content": text})
            history = list(self.conv.planner_history)
        turn = self.app.planner.ask(history)

        with self._lock:
            c = self.conv
            c.planner_history.append({"role": "assistant", "content": turn.raw})
            reply = turn.reply
            if isinstance(reply, Decline):
                c.state = State.READY if c.brief else State.NEW
                self._add(msg.simple(msg.AGENT, reply.message))
            elif isinstance(reply, Questions):
                c.state = State.QUESTIONS
                self._add(msg.questions(reply.message, reply.questions))
            elif isinstance(reply, Ready):
                self._accept_plan(reply)
            elif isinstance(reply, Unexpected):
                self._add(msg.simple(msg.ERROR, reply.message))

    def _accept_plan(self, reply: Ready) -> None:
        c = self.conv
        c.state = State.READY
        if not c.brief_path:
            c.brief_path = self.app.briefs.new_path(reply.title, self._clock().date())
        self._set_brief(reply.brief)
        if reply.phone_number and c.number_source != ENTERED_BY_YOU:
            c.number, c.number_source = reply.phone_number, reply.phone_number_source
        c.verify = reply.verify
        self._show_brief()

    # -- plan adjustments ------------------------------------------------------------------
    def _set_number(self, text: str) -> None:
        number = to_e164(text)
        with self._lock:
            if not number:
                self._add(msg.simple(msg.NOTE, "That doesn't look like a US number. Try: number 800 555 1234"))
                return
            self.conv.number, self.conv.number_source = number, ENTERED_BY_YOU
            self._show_brief(f"Number changed to {number}.")

    def _set_handoff(self, on: bool) -> None:
        with self._lock:
            self._set_brief(self.conv.brief.with_handoff(on))
            self._tell_planner(f"I turned handoff {'on' if on else 'off'}. Current brief:\n\n"
                               + self.conv.brief.text, "handoff updated")
            note = "Handoff turned on." if on else "Handoff turned off."
            if on and not self.app.credentials.handoff_phone:
                note += " Add your phone in Settings so the agent has a number to ring."
            self._show_brief(note)

    # -- calling ---------------------------------------------------------------------------
    def _dial(self, command: Dial) -> None:
        with self._lock:
            c = self.conv
            number = c.number
            if command.test:
                number = to_e164(command.test_number_text)
                if not number:
                    self._add(msg.simple(msg.NOTE, "That doesn't look like a US number. "
                                                   "Try Test call… again, e.g. 212 555 0199"))
                    return
            if not is_e164(number):
                self._add(msg.simple(msg.NOTE, "There's no number to call yet. Type: number 800 555 1234"))
                return
            brief = c.brief
            if brief.blanks:
                self._add(msg.simple(msg.NOTE, "The brief still has blanks to fill in: " + ", ".join(brief.blanks)))
                return
            if (command.test and self.app.calls.handoff_active(brief)
                    and number == self.app.credentials.handoff_phone):
                self._add(msg.simple(msg.NOTE,
                    "Heads up: handoff is on and rings this same phone, which will be busy with the "
                    "test call, so a handoff will fall back to the agent. To test handoff itself, "
                    "have a friend play the rep."))
            c.state = State.CALLING
            self._touch()
            stem = c.brief_path.stem if c.brief_path else "call"

        try:
            call_id = self.app.calls.start(brief, number, self.app.call_options())
        except BaseException:
            with self._lock:
                self.conv.state = State.READY          # nothing was dialed: back to the plan
            raise

        label = ("TEST call to " if command.test else "Calling ") + number
        self._add(msg.simple(msg.STATUS, f"{label}. The call is running in the cloud. You can close this tab; "
                                         "results also appear in the Vapi dashboard under Call Logs."))
        try:
            call = self.app.calls.wait(call_id, lambda s: self._add(msg.call_status(s)), self._poll_seconds)
        except BaseException:
            with self._lock:
                self.conv.state = State.READY          # lost track; the plan stays usable
            raise

        report_path = self.app.reports.save(call, report_label(stem, command.test))
        with self._lock:
            self.conv.state = State.DONE
            self._add(msg.report_card(CallReport(call), self._rel(report_path), command.test))

    # ===========================================================================================
    # Internals (call with the lock held)
    # ===========================================================================================
    def _new_conversation(self) -> Conversation:
        now = self._clock()
        return Conversation.start(self.store.unused_id(now.strftime("%Y-%m-%d_%H%M%S")), now)

    def _replace_conversation(self) -> None:
        self.conv = self._new_conversation()
        self._touch()

    def _touch(self) -> None:
        self._version += 1

    def _add(self, message: dict) -> None:
        with self._lock:
            c = self.conv
            c.messages.append({"id": len(c.messages), "time": self._clock().strftime("%H:%M"),
                               "text": "", **message})
            self._touch()
            self._save()

    def _save(self) -> None:
        c = self.conv
        if not c.messages:
            return
        self.store.save({"id": c.id, "created": c.created, "state": c.state.value,
                         "title": session_title(c.messages), "messages": c.messages,
                         "brief_path": self._rel(c.brief_path), "number": c.number,
                         "planner_history": c.planner_history})

    def _set_brief(self, brief: Brief) -> None:
        self.conv.brief = brief
        self.app.briefs.save(self.conv.brief_path, brief)

    def _tell_planner(self, user_text: str, note: str) -> None:
        """Record a change made outside the planner, so its next reply builds on the current brief."""
        self.conv.planner_history += [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": f'{{"status":"ready","note":"{note}"}}'},
        ]

    def _show_brief(self, note: str = "") -> None:
        c = self.conv
        self._add(msg.brief_card(note, c.brief, c.number, c.number_source, c.verify, self._rel(c.brief_path),
                                 msg.handoff_state(c.brief, self.app.credentials.handoff_phone)))

    def _rel(self, path: Path | None) -> str:
        return self.app.paths.relative(path) if path else ""
