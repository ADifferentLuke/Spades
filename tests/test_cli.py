import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

from spades.cli import Exit, Terminal, parse_args

from .fakes import FakeOpenAI, FakeVapi, make_app, ready_reply


class CliTests(unittest.TestCase):
    def run_cli(self, argv, inputs, openai=None, vapi=None):
        app = make_app(openai=openai, vapi=vapi)
        args = parse_args(argv, default_voice=app.preferences.voice_key)
        out = io.StringIO()
        with mock.patch("builtins.input", side_effect=list(inputs)), redirect_stdout(out):
            Terminal(app, args).run()
        return app, out.getvalue()

    def test_plan_only_asks_questions_then_writes_brief(self):
        openai = FakeOpenAI({"status": "questions", "message": "Found it.",
                             "questions": [{"id": "q1", "question": "Order number?", "why": "lookup"}]},
                            ready_reply())
        app, out = self.run_cli(["--plan-only", "call walmart"], ["", ], openai=openai)
        self.assertIn("Order number?  (lookup)", out)
        self.assertIn("Suggested number: +18005551234 (official site)", out)
        self.assertIn("A: (skipped / don’t know)", openai.calls[1]["messages"][-1]["content"])
        self.assertEqual(len(list(app.paths.briefs.glob("*_test-call.md"))), 1)

    def test_review_then_test_call_saves_report(self):
        vapi = FakeVapi()
        app, out = self.run_cli(["--test-to", "+13155550100", "call walmart"], ["call"],
                                openai=FakeOpenAI(ready_reply()), vapi=vapi)
        self.assertEqual(vapi.created[0]["customer"]["number"], "+13155550100")
        self.assertIn("All sorted.", out)
        self.assertEqual(len(list(app.paths.reports.glob("*_test-call_TEST.md"))), 1)

    def test_decline_and_quit(self):
        with self.assertRaises(Exit) as e:
            self.run_cli(["call my neighbor"], [], openai=FakeOpenAI({"status": "decline", "message": "Private person."}))
        self.assertIn("Private person.", str(e.exception))
        with self.assertRaises(Exit) as e:
            self.run_cli(["x"], ["quit"], openai=FakeOpenAI(ready_reply()))
        self.assertIn("call later with --brief", str(e.exception))


if __name__ == "__main__":
    unittest.main()
