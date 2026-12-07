"""Terminal version: describe a call; an AI plans it, you approve it, and it's placed.

    python3 callagent.py "My garbage company missed my yard waste pickup..."
    python3 callagent.py --test-to +1YOURNUMBER "..."              # plan the real call, dial yours
    python3 callagent.py --plan-only "..."                         # stop after writing the brief
    python3 callagent.py --brief briefs/x.md --to +18005551234     # call with an existing brief
    python3 callagent.py --brief briefs/x.md --to +1... --dry-run  # print the request, don't dial

Steps:
  1. PLAN    The planner (with web search) reads your request, looks up public facts (phone
             number, rules), and asks you for anything else it needs.
  2. BRIEF   It writes a full call brief, saved to briefs/<name>.md so you can read or edit it.
  3. APPROVE You review the brief and the number. Nothing is dialed until you type "call".
  4. CALL    Vapi places the call with a voice agent following the brief.
  5. REPORT  Summary, outcome, transcript and recording link saved to call_reports/.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .app import App
from .brief import Brief
from .config import DEFAULT_PLANNER_MODEL, DEFAULT_VOICE_MODEL, MAX_PLANNING_ROUNDS, CallOptions
from .credentials import OPENAI_API_KEY, REQUIRED, VAPI_PHONE_NUMBER_ID
from .errors import CallAgentError, ConfigurationError
from .phone import is_e164
from .planner import Decline, Questions, Ready, Unexpected
from .reports import CallReport, report_label

RULE = "=" * 70


class Exit(Exception):
    """Stop the CLI with a message (code 1) or quietly (code 0)."""

    def __init__(self, message: str = "", code: int = 1):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------------------------
# Arguments
# --------------------------------------------------------------------------------------------
def parse_args(argv: list[str] | None, default_voice: str) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Describe a call in plain English; an AI plans and makes it.")
    p.add_argument("request", nargs="?", help="What you want the call to accomplish, in plain English")
    p.add_argument("--brief", help="Skip planning and call with this brief file")
    p.add_argument("--to", help="Number to call (+1XXXXXXXXXX). Required with --brief.")
    p.add_argument("--test-to", help="Plan the real call, but dial this number instead "
                   "(a friend who agreed to play the other side). Report is marked TEST.")
    p.add_argument("--plan-only", action="store_true", help="Write the brief, don't call")
    p.add_argument("--dry-run", action="store_true", help="Build the call request but don't dial")
    p.add_argument("--planner-model", default=DEFAULT_PLANNER_MODEL)
    p.add_argument("--voice-model", default=DEFAULT_VOICE_MODEL)
    p.add_argument("--voice-provider", default="vapi")
    p.add_argument("--voice-id", default=default_voice, help="Defaults to the voice chosen in Settings")
    p.add_argument("--max-minutes", type=int, default=45)
    p.add_argument("--silence-timeout", type=int, default=600)
    return p.parse_args(argv)


# --------------------------------------------------------------------------------------------
# The terminal flow
# --------------------------------------------------------------------------------------------
class Terminal:
    def __init__(self, app: App, args: argparse.Namespace):
        self.app = app
        self.args = args
        self.options: CallOptions = app.call_options(
            planner_model=args.planner_model, voice_model=args.voice_model,
            voice_provider=args.voice_provider, voice_id=args.voice_id,
            max_minutes=args.max_minutes, silence_timeout=args.silence_timeout)

    def run(self) -> None:
        a = self.args
        if a.test_to and not is_e164(a.test_to):
            raise Exit("--test-to must look like +18005551234.")
        if not a.dry_run:
            self.first_run_setup()

        if a.brief:
            number = a.test_to or a.to
            if not is_e164(number):
                raise Exit("With --brief, give --to (or --test-to) as +1XXXXXXXXXX.")
            path = Path(a.brief)
            self.place_call(path, self.app.briefs.load(path), number)
            return

        request = a.request or self.read_request()
        if not request:
            raise Exit("No request given.")
        if not self.app.credentials.get(OPENAI_API_KEY):
            raise ConfigurationError(f"Missing {OPENAI_API_KEY}. Add it in Settings (web page) or run "
                                     "callagent.py in Terminal to set it up.")

        path, ready = self.plan(request)
        number, source = ready.phone_number, ready.phone_number_source
        if a.plan_only:
            print(f"\nBrief written to {path}")
            print(f"Suggested number: {number} ({source or '?'})")
            return
        if a.test_to:
            print(f"\nTEST MODE: the planner suggested {number}, but this call will go to {a.test_to}.")
            number, source = a.test_to, "TEST number (--test-to)"
        number = self.review(path, number, source, ready.verify)
        self.place_call(path, self.app.briefs.load(path), number)

    # -- setup -----------------------------------------------------------------------------
    def first_run_setup(self) -> None:
        """Ask for any missing keys, check them with OpenAI and Vapi, and save them."""
        creds = self.app.credentials
        missing = creds.missing()
        if not missing or not sys.stdin.isatty():
            return
        print(f"First-time setup: I need a few keys. They'll be saved in your {creds.location}.\n")
        values = {}
        for spec in REQUIRED:
            if spec.name in missing:
                print(f"{spec.label}  (find it: {spec.help})")
                ask = input if spec.name == VAPI_PHONE_NUMBER_ID else getpass.getpass
                values[spec.name] = ask("  > ").strip()
        merged = {s.name: values.get(s.name) or creds.get(s.name) for s in REQUIRED}
        print("\nChecking...")
        result = self.app.verifier.verify(*(merged[s.name] for s in REQUIRED))
        for spec in REQUIRED:
            check = result.checks.get(spec.name)
            mark = {True: "OK ", False: "BAD", None: "?  "}[check.ok if check else None]
            print(f"  [{mark}] {spec.label}: {check.message if check else ''}")
        if result.failed(values):
            if input("\nSome keys didn't check out. Save anyway? [y/N] ").strip().lower() != "y":
                raise Exit("Not saved. Run again to retry.")
        print(f"Saved to your {creds.save(values)}.\n")

    @staticmethod
    def read_request() -> str:
        print("Describe the call you want made (finish with an empty line):")
        return "\n".join(iter(input, "")).strip()

    # -- planning --------------------------------------------------------------------------
    def plan(self, request: str) -> tuple[Path, Ready]:
        print("\nPlanning the call (this may take a minute while it looks things up)...")
        history = [{"role": "user", "content": request}]
        for _ in range(MAX_PLANNING_ROUNDS):
            turn = self.app.planner.ask(history, self.options.planner_model)
            history.append({"role": "assistant", "content": turn.raw})
            reply = turn.reply
            if isinstance(reply, Decline):
                raise Exit("\nThe planner won't set up this call: " + reply.message)
            if isinstance(reply, Unexpected):
                raise Exit(reply.message)
            if isinstance(reply, Questions):
                if reply.message:
                    print("\n" + reply.message)
                history.append({"role": "user", "content": self.ask_questions(reply.questions)})
                print("\nUpdating the plan...")
                continue
            assert isinstance(reply, Ready)
            path = self.app.briefs.new_path(reply.title)
            self.app.briefs.save(path, reply.brief)
            return path, reply
        raise Exit("Planning took too many rounds. Try a more detailed request.")

    @staticmethod
    def ask_questions(questions: list[dict]) -> str:
        print()
        answers = []
        for q in questions:
            why = f"  ({q['why']})" if q.get("why") else ""
            print(f"- {q['question']}{why}")
            answer = input("  > ").strip()
            answers.append(f"Q: {q['question']}\nA: {answer or '(skipped / don’t know)'}")
        return "\n\n".join(answers)

    # -- approval --------------------------------------------------------------------------
    def review(self, path: Path, number: str, source: str, verify: list[str]) -> str:
        while True:
            print("\n" + RULE)
            print(path.read_text(encoding="utf-8"))
            print(RULE)
            print(f"Brief saved to: {path}")
            print(f"Number to call: {number or '(none found)'}" + (f"  [source: {source}]" if source else ""))
            if verify:
                print("\nDouble-check before calling:")
                for item in verify:
                    print(f"  - {item}")
            print("\nType: call / edit (opens the brief in your editor) / number (change number) / quit")
            choice = input("> ").strip().lower()
            if choice == "call":
                if is_e164(number):
                    return number
                print("Set a valid number first (format +18005551234).")
            elif choice == "edit":
                self.open_in_editor(path)
            elif choice == "number":
                number = input("Number (+1XXXXXXXXXX): ").strip()
                source = "entered by you"
            elif choice in ("quit", "q", "exit"):
                raise Exit(f"Not calling. The brief is saved at {path}; call later with --brief.")

    @staticmethod
    def open_in_editor(path: Path) -> None:
        editor = os.environ.get("EDITOR")
        if editor:
            subprocess.call([editor, str(path)])
        elif sys.platform == "darwin":
            subprocess.call(["open", "-W", "-t", str(path)])
        elif sys.platform == "win32":
            subprocess.call(["notepad", str(path)])
        else:
            input(f"Edit {path} in any editor, save it, then press Enter...")

    # -- calling ---------------------------------------------------------------------------
    def place_call(self, path: Path, brief: Brief, number: str) -> None:
        if brief.blanks:
            print("The brief still has blanks to fill in:", file=sys.stderr)
            for blank in brief.blanks:
                print("  ", blank, file=sys.stderr)
            raise Exit()
        for warning in brief.warnings:
            print("Warning: " + warning, file=sys.stderr)
        if self.args.dry_run:
            print(json.dumps(self.app.calls.request(brief, number, self.options), indent=2))
            print("\nDry run: request built, nothing dialed.", file=sys.stderr)
            return

        call_id = self.app.calls.start(brief, number, self.options)
        print(f"\nCalling {number} ... (call id {call_id})")
        print("Watch it live in the Vapi dashboard under Call Logs. Ctrl-C stops watching, not the call.")
        try:
            call = self.app.calls.wait(call_id, lambda s: print(f"  {datetime.now():%H:%M:%S}  status: {s}"))
        except KeyboardInterrupt:
            raise Exit(f"\nStopped watching. Call {call_id} keeps going; see Call Logs in the Vapi dashboard.")

        report_path = self.app.reports.save(call, report_label(path.stem, bool(self.args.test_to)))
        report = CallReport(call)
        print(f"\nCall ended ({call.get('endedReason')}). Report: {report_path}\n")
        print(report.summary or "(no summary yet; check the Vapi dashboard)")


def main(argv: list[str] | None = None) -> None:
    app = App.create()
    args = parse_args(argv, default_voice=app.preferences.voice_key)
    try:
        Terminal(app, args).run()
    except Exit as e:
        if str(e):
            print(e, file=sys.stderr)
        sys.exit(e.code)
    except CallAgentError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
