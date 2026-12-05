"""AI Software Bug Triage Platform - HTTP server.

Run:  python app.py       then open http://localhost:8080
Only the Python standard library is used, so no pip install is required.
"""

import json
import os
import re
import secrets
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from triage import auth
from triage.connectors import jira_update_payload
from triage.service import TriageService, ValidationError

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DATABASE = Path(os.environ.get("TRIAGE_DB", ROOT / "data" / "triage.sqlite3"))
MAX_BODY = 64_000
COOKIE = "triage_session"
SECURE_COOKIE = os.environ.get("TRIAGE_SECURE_COOKIE") == "1"
# Content types are fixed here: on Windows, mimetypes reads the registry, which can map .js to text/plain.
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def make_handler(service):
    throttle = auth.LoginThrottle()
    routes = []

    def route(method, pattern, permission=None):
        def register(function):
            routes.append((method, re.compile(f"^{pattern}$"), permission, function))
            return function
        return register

    # ---- session -------------------------------------------------------------------------------
    @route("POST", "/api/login")
    def login(handler, user, body, _):
        username, password = str(body.get("username", ""))[:64], str(body.get("password", ""))[:128]
        if throttle.blocked(username):
            raise ApiError(429, "Too many failed attempts. Wait a minute and try again.")
        record = service.store.user_by_name(username)
        if not record or not auth.verify_password(password, record["password_hash"], record["salt"]):
            throttle.fail(username)
            raise ApiError(401, "Incorrect username or password.")
        throttle.reset(username)
        token = secrets.token_urlsafe(32)
        service.store.create_session(auth.token_hash(token), record["id"], auth.SESSION_TTL)
        service.store.audit(username, "signed in")
        flags = "; Secure" if SECURE_COOKIE else ""
        handler.extra_headers.append(("Set-Cookie", f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; "
                                                    f"Max-Age={auth.SESSION_TTL}{flags}"))
        return 200, _public_user(record)

    @route("POST", "/api/logout")
    def logout(handler, user, body, _):
        token = handler.session_token()
        if token:
            service.store.delete_session(auth.token_hash(token))
        handler.extra_headers.append(("Set-Cookie", f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"))
        return 200, {"ok": True}

    @route("GET", "/api/me", "submit")
    def me(handler, user, body, _):
        return 200, {**_public_user(user), "permissions": sorted(auth.ROLES[user["role"]])}

    # ---- tickets -------------------------------------------------------------------------------
    @route("POST", "/api/(?:tickets|reports)", "submit")
    def submit(handler, user, body, _):
        return 201, service.submit(user, body.get("title"), body.get("description"), body.get("logs", ""))

    @route("POST", "/api/preview", "submit")
    def preview(handler, user, body, _):
        return 200, service.preview(body.get("title"), body.get("description"), body.get("logs", ""))

    @route("GET", "/api/tickets", "submit")
    def list_tickets(handler, user, body, _):
        query = parse_qs(urlsplit(handler.path).query)
        status = query.get("status", [None])[0]
        if status and status not in ("pending", "approved", "corrected", "duplicate"):
            raise ApiError(400, "Unknown status filter.")
        reporter = None if auth.can(user, "view_all") else user["username"]
        return 200, service.store.tickets(status=status, reporter=reporter)

    @route("GET", r"/api/tickets/(\d+)", "submit")
    def get_ticket(handler, user, body, match):
        return 200, _visible_ticket(user, int(match.group(1)))

    @route("POST", r"/api/tickets/(\d+)/review", "review")
    def review(handler, user, body, match):
        return 200, service.review(user, int(match.group(1)), body.get("action"), body.get("category"),
                                   body.get("severity"), body.get("team"), body.get("duplicate_of"),
                                   body.get("note", ""))

    @route("GET", r"/api/tickets/(\d+)/jira-payload", "review")
    def jira_payload(handler, user, body, match):
        ticket = _visible_ticket(user, int(match.group(1)))
        if ticket["status"] not in ("approved", "corrected"):
            raise ApiError(409, "Approve or correct the ticket first.")
        return 200, jira_update_payload(ticket)

    @route("POST", "/api/import", "import")
    def import_tickets(handler, user, body, _):
        return 200, service.import_from(user, body.get("source"))

    # ---- management ----------------------------------------------------------------------------
    @route("GET", "/api/metrics", "metrics")
    def metrics(handler, user, body, _):
        return 200, service.metrics()

    @route("GET", "/api/model", "review")
    def model(handler, user, body, _):
        return 200, service.model_info()

    @route("POST", "/api/model/retrain", "retrain")
    def retrain(handler, user, body, _):
        return 200, service.retrain(user)

    @route("PUT", "/api/routing", "routing")
    def routing(handler, user, body, _):
        if not isinstance(body.get("rules"), dict):
            raise ApiError(400, "Send the rules as an object of category -> team.")
        return 200, service.set_routing(user, body["rules"])

    @route("GET", "/api/audit", "metrics")
    def audit(handler, user, body, _):
        return 200, service.store.audit_entries()

    def _visible_ticket(user, ticket_id):
        ticket = service.store.ticket(ticket_id)
        if not ticket or (not auth.can(user, "view_all") and ticket["reporter"] != user["username"]):
            raise ApiError(404, "Ticket not found.")
        return ticket

    class Handler(BaseHTTPRequestHandler):
        server_version = "BugTriage/2.0"
        sys_version = ""

        def log_message(self, fmt, *args):
            if os.environ.get("TRIAGE_QUIET") != "1":
                super().log_message(fmt, *args)

        def session_token(self):
            jar = cookies.SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie", ""))
            except cookies.CookieError:
                return None
            return jar[COOKIE].value if COOKIE in jar else None

        def current_user(self):
            token = self.session_token()
            return service.store.session_user(auth.token_hash(token)) if token else None

        def send_body(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in [*SECURITY_HEADERS.items(), *self.extra_headers]:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status, value):
            self.send_body(status, "application/json", json.dumps(value).encode("utf-8"))

        def read_json(self):
            if "application/json" not in self.headers.get("Content-Type", ""):
                raise ApiError(415, "Send JSON with Content-Type: application/json.")
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ApiError(400, "Invalid request size.") from None
            if size > MAX_BODY:
                raise ApiError(413, "Request is too large.")
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ApiError(400, "Request body is not valid JSON.") from None
            if not isinstance(body, dict):
                raise ApiError(400, "Request body must be a JSON object.")
            return body

        def dispatch(self, method):
            self.extra_headers = []
            path = urlsplit(self.path).path
            if method == "GET" and path in STATIC:
                name, content_type = STATIC[path]
                self.send_body(200, content_type, (WEB / name).read_bytes())
                return
            if method == "GET" and path == "/favicon.ico":
                self.send_body(204, "image/x-icon", b"")
                return
            if method == "GET" and path == "/health":
                self.send_json(200, {"status": "ok", "model_training_size": service.engine.training_size})
                return
            try:
                for route_method, pattern, permission, function in routes:
                    match = pattern.match(path)
                    if route_method != method or not match:
                        continue
                    body = self.read_json() if method in ("POST", "PUT") else {}
                    user = self.current_user()
                    if permission and not user:
                        raise ApiError(401, "Sign in to continue.")
                    if permission and not auth.can(user, permission):
                        raise ApiError(403, "Your role does not allow this action.")
                    status, result = function(self, user, body, match)
                    self.send_json(status, result)
                    return
                raise ApiError(404, "Route not found.")
            except ApiError as error:
                self.send_json(error.status, {"error": str(error)})
            except ValidationError as error:
                self.send_json(400, {"error": str(error)})
            except LookupError as error:
                self.send_json(404, {"error": str(error)})
            except Exception:  # noqa: BLE001 - never leak a stack trace to the client
                self.log_error("Unhandled error on %s %s", method, path)
                import traceback
                traceback.print_exc()
                self.send_json(500, {"error": "Something went wrong on the server."})

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def do_PUT(self):
            self.dispatch("PUT")

    return Handler


def _public_user(row):
    return {"username": row["username"], "display_name": row["display_name"], "role": row["role"]}


def create_server(port=None, database=DATABASE):
    service = TriageService(database)
    auth.seed_demo_users(service.store)
    port = int(os.environ.get("PORT", "8080") if port is None else port)
    return ThreadingHTTPServer((os.environ.get("HOST", "0.0.0.0"), port), make_handler(service)), service


if __name__ == "__main__":
    server, _ = create_server()
    print(f"Bug Triage Platform running on http://localhost:{server.server_address[1]}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
