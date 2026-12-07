import http.client
import json
import threading
import unittest
from datetime import datetime

from spades.webui import settings_api
from spades.webui.history import History, SessionStore
from spades.webui.server import AccessPolicy, Server, WebApp
from spades.webui.session import State, Workspace

from .fakes import FakeOpenAI, FakeVapi, make_app, ready_reply


def workspace(openai=None, vapi=None):
    app = make_app(openai=openai, vapi=vapi)
    store = SessionStore(app.paths.sessions)
    ws = Workspace(app, store, runner=lambda job: job(), poll_seconds=0)
    return app, ws, History(app.paths, store)


def roles(ws):
    return [m["role"] for m in ws.snapshot()["messages"]]


class WorkspaceFlowTests(unittest.TestCase):
    def test_plan_questions_ready_and_call(self):
        openai = FakeOpenAI({"status": "questions", "message": "A few things",
                             "questions": [{"id": "q1", "question": "Account number?"}]}, ready_reply())
        app, ws, history = workspace(openai=openai)
        ws.submit("Call Walmart about my missing camera")
        self.assertEqual(ws.snapshot()["state"], "questions")
        ws.submit("It's 1234")
        snap = ws.snapshot()
        self.assertEqual((snap["state"], snap["number"]), ("ready", "+18005551234"))
        self.assertEqual(roles(ws), ["you", "questions", "you", "brief"])
        brief_msg = snap["messages"][-1]
        self.assertEqual(brief_msg["path"], f"briefs/{datetime.now():%Y-%m-%d}_test-call.md")
        self.assertEqual(brief_msg["handoff"]["allowed"], False)
        self.assertTrue((app.paths.root / brief_msg["path"]).exists())

        ws.submit("call")
        snap = ws.snapshot()
        self.assertEqual(snap["state"], "done")
        self.assertEqual(roles(ws)[-1], "report")
        report = snap["messages"][-1]
        self.assertEqual((report["text"], report["test"]), ("All sorted.", False))
        self.assertTrue((app.paths.root / report["path"]).exists())
        self.assertEqual(app.calls._vapi.created[0]["customer"]["number"], "+18005551234")

        saved = history.store.load(snap["id"])
        self.assertEqual(saved["state"], "done")
        self.assertEqual(len(saved["planner_history"]), 4)
        self.assertEqual(history.list(ws.current())[0]["status"], "called")

        openai.queue({"status": "decline", "message": "No."})
        ws.submit("Another call please")            # a finished session starts a new one
        self.assertNotEqual(ws.snapshot()["id"], snap["id"])

    def test_commands_on_a_ready_plan(self):
        app, ws, _ = workspace(openai=FakeOpenAI(ready_reply()))
        ws.submit("plan it")
        ws.submit("number 212 555 0199")
        self.assertEqual(ws.snapshot()["number"], "+12125550199")
        ws.submit("number nope")
        self.assertIn("doesn't look like a US number", ws.snapshot()["messages"][-1]["text"])
        ws.submit("handoff on")
        last = ws.snapshot()["messages"][-1]
        self.assertTrue(last["handoff"]["allowed"])
        self.assertIn("Add your phone in Settings", last["text"])
        self.assertIn("HANDOFF: allowed", ws.snapshot()["brief"])
        ws.save_edit("# Edited\nMAXIMUM TONE: firm\n")
        self.assertEqual(ws.snapshot()["brief"], "# Edited\nMAXIMUM TONE: firm\n")
        ws.submit("test 315 555 0100")
        self.assertEqual(app.calls._vapi.created[-1]["customer"]["number"], "+13155550100")
        self.assertTrue(ws.snapshot()["messages"][-1]["test"])

    def test_failed_dial_returns_to_the_plan(self):
        class Broken(FakeVapi):
            def create_call(self, request):
                from spades.errors import ApiError
                raise ApiError("POST", "https://api.vapi.ai/call", 400, "bad number")
        _, ws, _ = workspace(openai=FakeOpenAI(ready_reply()), vapi=Broken())
        ws.submit("plan it")
        ws.submit("call")
        snap = ws.snapshot()
        self.assertEqual((snap["state"], snap["busy"]), ("ready", False))
        self.assertEqual(snap["messages"][-1]["role"], "error")

    def test_decline_and_unexpected(self):
        _, ws, _ = workspace(openai=FakeOpenAI({"status": "decline", "message": "Not that."}, {"status": "?"}))
        ws.submit("call my ex")
        self.assertEqual((ws.snapshot()["state"], roles(ws)[-1]), ("new", "agent"))
        ws.submit("please")
        self.assertEqual(roles(ws)[-1], "error")

    def test_busy_session_ignores_input_and_cannot_reset(self):
        _, ws, _ = workspace()
        ws.busy = True
        ws.submit("hello")
        self.assertEqual(roles(ws), [])
        first = ws.current_id
        ws.reset()
        self.assertEqual(ws.current_id, first)


class HistoryTests(unittest.TestCase):
    def test_lists_and_deletes_older_files(self):
        app, ws, history = workspace(openai=FakeOpenAI(ready_reply()))
        reports, briefs = app.paths.reports, app.paths.briefs
        reports.mkdir()
        briefs.mkdir(exist_ok=True)
        (reports / "2026-12-04_1930_wm-leaf_TEST.json").write_text(json.dumps({"summary": "old"}))
        (reports / "2026-12-04_1930_wm-leaf_TEST.md").write_text("# old")
        (briefs / "2026-12-04_wm-leaf.md").write_text("# old brief")
        (briefs / "2026-12-03_rge-thing.md").write_text("# planned")
        ws.submit("new call")

        items = {i["id"]: i for i in history.list(ws.current())}
        self.assertEqual(items["report~2026-12-04_1930_wm-leaf_TEST"]["title"], "WM leaf")
        self.assertEqual(items["report~2026-12-04_1930_wm-leaf_TEST"]["status"], "test call")
        self.assertEqual(items["brief~2026-12-03_rge-thing"]["status"], "planned")
        self.assertNotIn("brief~2026-12-04_wm-leaf", items)       # shown with its report instead
        self.assertTrue(items[ws.current_id]["current"])

        view = history.load("report~2026-12-04_1930_wm-leaf_TEST")
        self.assertEqual([m["role"] for m in view["messages"]], ["brief", "report"])
        self.assertIsNone(history.load("../etc"))

        removed = history.delete("report~2026-12-04_1930_wm-leaf_TEST", ws.current())
        self.assertEqual(sorted(removed), ["briefs/2026-12-04_wm-leaf.md",
                                           "call_reports/2026-12-04_1930_wm-leaf_TEST.json",
                                           "call_reports/2026-12-04_1930_wm-leaf_TEST.md"])

    def test_deleting_current_session_removes_its_files(self):
        _, ws, history = workspace(openai=FakeOpenAI(ready_reply()))
        ws.submit("plan it")
        files = history.files_of(ws.current_id, ws.current())
        self.assertEqual(sorted(p.parent.name for p in files), ["briefs", "sessions"])


class SettingsTests(unittest.TestCase):
    def test_save_checks_then_stores(self):
        app = make_app(keys={})
        self.assertFalse(settings_api.settings_view(app)["configured"])
        res = settings_api.save_settings(app, {"OPENAI_API_KEY": "sk-abcdefghijkl", "VAPI_API_KEY": "v-123456789",
                                               "VAPI_PHONE_NUMBER_ID": "pn", "HANDOFF_PHONE": "585 555 0123",
                                               "voice": "cartesia:Maya", "emotion_tags": False}, force=False)
        self.assertTrue(res["saved"], res)
        self.assertEqual(res["results"]["HANDOFF_PHONE"]["ok"], True)
        self.assertEqual(res["stored_in"], "Fake Keychain")
        view = settings_api.settings_view(app)
        self.assertEqual((view["voice"], view["emotion_tags"], view["handoff_phone"]),
                         ("cartesia:Maya", False, "+15855550123"))
        self.assertEqual(view["fields"][0]["masked"], "…ijkl")

    def test_refuses_own_number_and_bad_input(self):
        app = make_app()
        res = settings_api.save_settings(app, {"HANDOFF_PHONE": "+15550001111"}, force=False)
        self.assertEqual((res["saved"], res["can_force"]), (False, True))
        self.assertIn("error", settings_api.save_settings(app, {"voice": "Nobody"}, False))
        self.assertIn("error", settings_api.save_settings(app, {"HANDOFF_PHONE": "12"}, False))

    def test_preview_needs_a_number(self):
        app = make_app()
        self.assertTrue(settings_api.preview_voice(app, "Clara", "", True)["need_number"])
        self.assertTrue(settings_api.preview_voice(app, "Clara", "585 555 0123", True)["ok"])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = make_app()
        cls.server = Server(("127.0.0.1", 0), WebApp(app), AccessPolicy("t", 0))
        cls.port = cls.server.server_address[1]
        cls.server.policy = AccessPolicy("secret-token", cls.port)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, body=None, cookie=True, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if cookie:
            h["Cookie"] = f"callagent_{self.port}=secret-token"
        conn.request(method, path, json.dumps(body) if body is not None else None, h)
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()

    def test_login_sets_cookie(self):
        status, headers, _ = self.request("GET", "/?token=secret-token", cookie=False)
        self.assertEqual(status, 303)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(self.request("GET", "/?token=wrong", cookie=False)[0], 401)

    def test_requires_token_and_same_origin(self):
        self.assertEqual(self.request("GET", "/api/state", cookie=False)[0], 401)
        self.assertEqual(self.request("GET", "/api/state", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": "evil.example"})[0], 403)

    def test_pages_and_api(self):
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertIn(b"/app.js", body)
        self.assertEqual(self.request("GET", "/app.js")[0], 200)
        self.assertEqual(json.loads(self.request("GET", "/api/state")[2])["state"], "new")
        self.assertIn("sessions", json.loads(self.request("GET", "/api/sessions")[2]))
        self.assertEqual(self.request("GET", "/api/session/nope")[0], 404)
        self.assertEqual(self.request("POST", "/api/reset", {})[0], 200)
        self.assertEqual(self.request("POST", "/api/nope", {})[0], 404)
        self.assertEqual(self.request("POST", "/api/send", ["not", "an", "object"])[0], 400)
        res = json.loads(self.request("POST", "/api/session/delete", {"id": "../x"})[2])
        self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
