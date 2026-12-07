import json
import unittest

from spades.brief import Brief
from spades.credentials import CredentialStore, EnvFile
from spades.errors import ApiError, BriefError, CallAgentError, NetworkError, PlannerError
from spades.planner import Decline, Questions, Ready, Unexpected

from .fakes import READY_BRIEF, FakeKeyring, FakeOpenAI, FakeVapi, make_app, make_project, ready_reply


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.root = make_project()
        self.env_file = EnvFile(self.root / ".env")

    def test_environment_wins_then_keyring_then_file(self):
        self.env_file.update({"OPENAI_API_KEY": "from-file", "VAPI_API_KEY": "file-vapi", "OTHER": "x"})
        keyring = FakeKeyring(available=False)
        environ = {"OPENAI_API_KEY": "from-env"}
        store = CredentialStore(keyring, self.env_file, environ).load()
        self.assertEqual(store.get("OPENAI_API_KEY"), "from-env")
        self.assertEqual(store.get("VAPI_API_KEY"), "file-vapi")
        self.assertEqual(environ["OTHER"], "x")              # unrelated .env settings still load
        self.assertEqual(store.location, ".env file")

    def test_migrates_plain_text_keys_into_keyring(self):
        self.env_file.update({"VAPI_API_KEY": "secret", "KEEP": "me"})
        keyring = FakeKeyring()
        store = CredentialStore(keyring, self.env_file, {}).load()
        self.assertEqual(store.migrated, ["VAPI_API_KEY"])
        self.assertEqual(keyring.values["VAPI_API_KEY"], "secret")
        self.assertEqual(self.env_file.read(), {"KEEP": "me"})

    def test_save_falls_back_to_env_file_and_clear(self):
        store = CredentialStore(FakeKeyring(available=False), self.env_file, {}).load()
        self.assertEqual(store.save({"HANDOFF_PHONE": "585 555 0123", "OPENAI_API_KEY": ""}), ".env file")
        self.assertEqual(store.handoff_phone, "+15855550123")
        store.clear("HANDOFF_PHONE")
        self.assertEqual(store.handoff_phone, "")
        self.assertNotIn("HANDOFF_PHONE", self.env_file.read())
        self.assertEqual(store.missing(), ["OPENAI_API_KEY", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID"])


class PlannerTests(unittest.TestCase):
    def test_reply_kinds(self):
        openai = FakeOpenAI({"status": "questions", "message": "Hi", "questions": [{"id": "q1", "question": "Name?"}]},
                            {"status": "decline", "message": "No."}, ready_reply(), {"status": "weird"})
        planner = make_app(openai=openai).planner
        history = [{"role": "user", "content": "call them"}]
        self.assertIsInstance(planner.ask(history).reply, Questions)
        self.assertEqual(planner.ask(history).reply, Decline("No."))
        ready = planner.ask(history).reply
        self.assertIsInstance(ready, Ready)
        self.assertEqual(ready.phone_number, "+18005551234")
        self.assertIsInstance(planner.ask(history).reply, Unexpected)

    def test_retries_once_for_json(self):
        openai = FakeOpenAI("not json", '```json\n{"status": "decline", "message": "x"}\n```')
        turn = make_app(openai=openai).planner.ask([{"role": "user", "content": "hi"}])
        self.assertIsInstance(turn.reply, Decline)
        self.assertEqual(openai.calls[1]["messages"][-1]["content"],
                         "That wasn't a single valid JSON object. Reply again with only the JSON.")
        with self.assertRaises(PlannerError):
            make_app(openai=FakeOpenAI("nope", "still nope")).planner.ask([{"role": "user", "content": "hi"}])

    def test_instructions_mention_handoff_availability(self):
        openai = FakeOpenAI(ready_reply(), ready_reply())
        app = make_app(openai=openai)
        app.planner.ask([{"role": "user", "content": "x"}])
        self.assertIn("Handoff is NOT available", openai.calls[0]["instructions"])
        app.credentials.save({"HANDOFF_PHONE": "+15855550123"})
        app.planner.ask([{"role": "user", "content": "x"}])
        self.assertIn("Handoff is available", openai.calls[1]["instructions"])
        self.assertNotIn("{example_brief}", openai.calls[1]["instructions"])


class CallServiceTests(unittest.TestCase):
    def test_request_wires_handoff_only_when_allowed_and_phone_set(self):
        app = make_app()
        allowed = Brief(READY_BRIEF).with_handoff(True)
        tools = lambda req: [t["type"] for t in req["assistant"]["model"]["tools"]]
        self.assertEqual(tools(app.calls.request(allowed, "+18005551234", app.call_options())), ["dtmf", "endCall"])
        app.credentials.save({"HANDOFF_PHONE": "+15855550123"})
        req = app.calls.request(allowed, "+18005551234", app.call_options())
        self.assertEqual(tools(req), ["dtmf", "endCall", "transferCall"])
        self.assertEqual(req["phoneNumberId"], "pn-1")

    def test_emotion_rules_only_for_expressive_voices(self):
        app = make_app()
        system = lambda voice, tags: app.calls.request(Brief(READY_BRIEF), "+1", app.call_options(
            voice_id=voice, emotion_tags=tags))["assistant"]["model"]["messages"][0]["content"]
        self.assertIn("## Tone of voice", system("cartesia:Leo", True))
        self.assertNotIn("## Tone of voice", system("cartesia:Leo", False))
        self.assertNotIn("## Tone of voice", system("Elliot", True))

    def test_refuses_blanks_and_missing_keys(self):
        app = make_app()
        with self.assertRaises(BriefError):
            app.calls.start(Brief("[[FILL: x]]"), "+18005551234", app.call_options())
        with self.assertRaises(CallAgentError):
            make_app(keys={}).calls.start(Brief(READY_BRIEF), "+18005551234", make_app().call_options())

    def test_wait_reports_changes_and_survives_hiccups(self):
        vapi = FakeVapi(states=["ringing", "ringing", "in-progress", "ended"])
        vapi.errors = [NetworkError("GET", "u", "reset"), ApiError("GET", "u", 502, "bad gateway")]
        seen = []
        call = make_app(vapi=vapi).calls.wait("call-1", seen.append, poll_seconds=0)
        self.assertEqual(seen, ["ringing", "in-progress", "ended"])
        self.assertEqual(call["analysis"]["summary"], "All sorted.")

    def test_wait_gives_up_on_permanent_errors(self):
        vapi = FakeVapi()
        vapi.errors = [ApiError("GET", "u", 404, "gone")]
        with self.assertRaises(CallAgentError):
            make_app(vapi=vapi).calls.wait("call-1", lambda s: None, poll_seconds=0)


class VerificationTests(unittest.TestCase):
    def test_checks(self):
        openai, vapi = FakeOpenAI(), FakeVapi()
        app = make_app(openai=openai, vapi=vapi)
        result = app.verifier.verify("k", "v", "p")
        self.assertTrue(all(c.ok for c in result.checks.values()))
        self.assertEqual(result.from_number, "+15550001111")
        openai.probe_status, vapi.phone_probe = 401, (404, {})
        result = app.verifier.verify("k", "v", "p")
        self.assertEqual(result.failed(["OPENAI_API_KEY", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID"]),
                         ["OPENAI_API_KEY", "VAPI_PHONE_NUMBER_ID"])
        vapi.phone_probe = (403, "error code: 1010")
        self.assertIsNone(app.verifier.verify("k", "v", "p").checks["VAPI_API_KEY"].ok)


if __name__ == "__main__":
    unittest.main()
