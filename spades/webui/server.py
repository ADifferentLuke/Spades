"""The local web page: a small HTTP server on 127.0.0.1 (standard library only).

Security model: the server listens only on 127.0.0.1, rejects requests whose Host or Origin isn't
this server (so other websites in your browser can't drive it), and requires a random token that
changes on every launch. The browser gets the token from the link the app opens and keeps it in an
HttpOnly cookie, so other programs and user accounts on this computer can't read your calls or
place calls through it.
"""

from __future__ import annotations

import json
import secrets
import sys
import threading
import webbrowser
from dataclasses import dataclass
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from ..app import App
from . import settings_api
from .history import SAFE_ID, History, SessionStore
from .session import Workspace

HOST, PORT = "127.0.0.1", 8765
MAX_BODY = 1_000_000          # bytes; the biggest real request (an edited brief) is far smaller

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}

SECURITY_HEADERS = (
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy",
     "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
     "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
)

LOCKED_PAGE = b"""<!doctype html><meta charset="utf-8"><title>Call agent</title>
<body style="font:16px -apple-system,system-ui,sans-serif;max-width:34em;margin:4em auto;line-height:1.5">
<h2>Open the call agent from its own link</h2>
<p>For your security this page only works through the link the app opens when it starts.
Use the tab it opened, or copy the link shown in the Terminal window. If you restarted the app,
the old link no longer works.</p></body>"""
LOCKED_PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'"


# --------------------------------------------------------------------------------------------
# The application behind the routes (no HTTP details here)
# --------------------------------------------------------------------------------------------
class WebApp:
    def __init__(self, app: App):
        self.app = app
        store = SessionStore(app.paths.sessions)
        self.history = History(app.paths, store)
        self.workspace = Workspace(app, store)

    # GET
    def state(self, _body=None) -> dict:
        return self.workspace.snapshot()

    def settings(self, _body=None) -> dict:
        return settings_api.settings_view(self.app)

    def sessions(self, _body=None) -> dict:
        return {"sessions": self.history.list(self.workspace.current())}

    def session(self, sid: str) -> dict | None:
        return self.history.load(sid)

    # POST
    def send(self, body: dict) -> dict:
        self.workspace.submit(str(body.get("text", "")))
        return self.state()

    def edit_brief(self, body: dict) -> dict:
        self.workspace.save_edit(str(body.get("text", "")))
        return self.state()

    def reset(self, _body: dict) -> dict:
        self.workspace.reset()
        return self.state()

    def delete_session(self, body: dict) -> dict:
        """Permanently delete a history entry and its files. Not allowed during a call."""
        sid = str(body.get("id", ""))
        if not SAFE_ID.match(sid):
            return {"ok": False, "message": "Unknown session."}
        current = self.workspace.current()
        is_current = sid == current.id
        if is_current and self.workspace.occupied:
            return {"ok": False, "message": "That session is busy (a call or planning is in progress). "
                                            "Try again when it's finished."}
        if not self.history.files_of(sid, current):
            return {"ok": False, "message": "Nothing to delete. It may already be gone."}
        removed = self.history.delete(sid, current)
        if is_current:
            self.workspace.forget_current()
        return {"ok": True, "deleted": removed}

    def save_settings(self, body: dict) -> dict:
        return settings_api.save_settings(self.app, body.get("values") or {}, bool(body.get("force")))

    def voice_preview(self, body: dict) -> dict:
        tags = body.get("emotion_tags")
        return settings_api.preview_voice(self.app, str(body.get("voice", "")), str(body.get("number", "")),
                                          None if tags is None else bool(tags))


# --------------------------------------------------------------------------------------------
# HTTP transport
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class AccessPolicy:
    token: str
    port: int

    @property
    def cookie_name(self) -> str:
        return f"callagent_{self.port}"

    @property
    def allowed_hosts(self) -> frozenset:
        return frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})

    def same_origin(self, host: str, origin: str | None) -> bool:
        return host in self.allowed_hosts and (not origin or origin.split("//", 1)[-1] in self.allowed_hosts)

    def token_matches(self, given: str | None) -> bool:
        return bool(given) and secrets.compare_digest(given.encode(), self.token.encode())


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, web: WebApp, policy: AccessPolicy):
        super().__init__(address, Handler)
        self.web = web
        self.policy = policy
        self.get_routes: dict[str, Callable] = {
            "/api/state": web.state,
            "/api/settings": web.settings,
            "/api/sessions": web.sessions,
        }
        self.post_routes: dict[str, Callable[[dict], dict]] = {
            "/api/send": web.send,
            "/api/brief": web.edit_brief,
            "/api/reset": web.reset,
            "/api/session/delete": web.delete_session,
            "/api/settings": web.save_settings,
            "/api/voice-preview": web.voice_preview,
        }


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *args):
        pass

    # -- dispatch --------------------------------------------------------------------------
    def do_GET(self):
        if not self._same_origin():
            return
        url = urlsplit(self.path)
        if url.path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if url.path == "/" and "token" in parse_qs(url.query):
            return self._login(parse_qs(url.query)["token"][0])
        if not self._authorized(url.path):
            return
        if url.path in STATIC_FILES:
            return self._static(*STATIC_FILES[url.path])
        route = self.server.get_routes.get(url.path)
        if route:
            return self._json(200, route())
        if url.path.startswith("/api/session/"):
            data = self.server.web.session(unquote(url.path[len("/api/session/"):]))
            return self._json(200, data) if data else self._json(404, {"error": "not found"})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self._same_origin() or not self._authorized(path):
            return
        route = self.server.post_routes.get(path)
        if not route:
            return self._json(404, {"error": "not found"})
        body = self._read_json_body()
        if body is not None:
            self._json(200, route(body))

    # -- checks ----------------------------------------------------------------------------
    def _same_origin(self) -> bool:
        """Block other websites in your browser from driving this server."""
        if self.server.policy.same_origin(self.headers.get("Host", ""), self.headers.get("Origin")):
            return True
        self._json(403, {"error": "forbidden"})
        return False

    def _authorized(self, path: str) -> bool:
        """True if the request carries this run's token cookie. Otherwise answers 401."""
        policy = self.server.policy
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(policy.cookie_name)
        except Exception:
            morsel = None
        if morsel and policy.token_matches(morsel.value):
            return True
        if path.startswith("/api/"):
            self._json(401, {"error": "unauthorized", "locked": True,
                             "message": "This page is from an earlier run of the call agent. "
                                        "Close it and use the tab the app opened when it started."})
        else:
            self._locked_page()
        return False

    def _login(self, given: str) -> None:
        """GET /?token=... : swap the token in the link for a cookie, then load the page without it."""
        policy = self.server.policy
        if not policy.token_matches(given):
            return self._locked_page()
        cookie = f"{policy.cookie_name}={policy.token}; Path=/; HttpOnly; SameSite=Strict"
        self._send(303, b"", "text/plain", [("Set-Cookie", cookie), ("Location", "/")])

    def _read_json_body(self) -> dict | None:
        """The request's JSON object, or None after answering with an error."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self._json(400, {"error": "bad request"})
            return None
        if n > MAX_BODY:
            self.close_connection = True          # don't read the oversized body
            self._json(413, {"error": "request too large"})
            return None
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._json(400, {"error": "bad request"})
            return None
        return body

    # -- responses -------------------------------------------------------------------------
    def _static(self, name: str, content_type: str) -> None:
        try:
            data = (self.server.web.app.paths.web_assets / name).read_bytes()
        except OSError:
            return self._json(404, {"error": "not found"})
        self._send(200, data, content_type)

    def _locked_page(self) -> None:
        self._send(401, LOCKED_PAGE, "text/html; charset=utf-8", [("Content-Security-Policy", LOCKED_PAGE_CSP)])

    def _json(self, code: int, payload) -> None:
        self._send(code, json.dumps(payload).encode(), "application/json")

    def _send(self, code: int, body: bytes, content_type: str, headers=()) -> None:
        extra = dict(headers)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        for name, value in SECURITY_HEADERS:
            if name not in extra:
                self.send_header(name, value)
        for name, value in extra.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# --------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    app = App.create()
    creds = app.credentials
    if creds.migrated:
        print("Moved " + ", ".join(creds.migrated) + f" from .env into your {creds.location} "
              "(and removed them from .env).")
    if not creds.configured:
        print(f"First run: the page will ask for your keys and save them in your {creds.location}.")

    policy = AccessPolicy(token=secrets.token_urlsafe(32), port=PORT)
    server = Server((HOST, PORT), WebApp(app), policy)
    url = f"http://{HOST}:{PORT}/?token={policy.token}"
    print(f"Call agent running at http://{HOST}:{PORT}  (Ctrl-C to stop)")
    print(f"Open it with this link (it changes every time the app starts):\n  {url}")
    if "--no-browser" not in argv:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
