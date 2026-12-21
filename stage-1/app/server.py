"""Exposure stage 1 HTTP service: one process, one lock, a fsynced journal under DATA_DIR."""
import hashlib
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import domain  # noqa: E402
import validate  # noqa: E402
from journal import Journal  # noqa: E402
from store import Refusal, State, error_body  # noqa: E402

EXPORT_FORMAT = "exposure-export-1"
EXPORT_SALT = b"exposure-stage-1:service-produced-document"
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}", re.ASCII)

LOCK = threading.Lock()
STATE = State()
JOURNAL = None

# route name -> (method, path regex, roles allowed)
ROUTES = [
    ("tokens", "POST", re.compile(r"/tokens"), {"ops"}),
    ("release", "POST", re.compile(r"/releases"), {"feed"}),
    ("advisory", "POST", re.compile(r"/advisories"), {"feed"}),
    ("exploited", "POST", re.compile(r"/advisories/([^/]+)/exploited"), {"feed"}),
    ("get_advisory", "GET", re.compile(r"/advisories/([^/]+)"), {"ops"}),
    ("scan", "POST", re.compile(r"/deployments/([^/]+)/scans"), {"scanner"}),
    ("change", "POST", re.compile(r"/deployments/([^/]+)/changes"), {"ops"}),
    ("get_deployment", "GET", re.compile(r"/deployments/([^/]+)"), {"ops", "team"}),
    ("exposures", "GET", re.compile(r"/exposures"), {"ops", "team"}),
    ("summary", "GET", re.compile(r"/summary"), {"ops"}),
    ("plan", "POST", re.compile(r"/plans"), {"ops"}),
]

VALIDATORS = {
    "tokens": validate.validate_token,
    "release": validate.validate_release,
    "advisory": validate.validate_advisory,
    "exploited": validate.validate_exploited,
    "scan": validate.validate_scan,
    "change": validate.validate_change,
    "plan": validate.validate_plan,
}


def err(status, code, message):
    return status, error_body(code, message)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _reject_constant(name):
    raise ValueError("invalid JSON constant " + name)


def parse_json(raw):
    return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)


def role_of(caller):
    return "team" if caller.startswith("team:") else caller


def match_route(method, path):
    for name, m, rx, roles in ROUTES:
        mo = rx.fullmatch(path)
        if mo and m == method:
            return name, [unquote(g) for g in mo.groups()], roles
    return None, None, None


def check_versions(name, body):
    """Defensive parse of every version in an already-validated body (§3)."""
    if name == "release":
        domain.parse_version(body["version"])
    elif name == "advisory":
        for r in body["ranges"]:
            for k in ("introduced", "fixed"):
                if r[k] is not None:
                    domain.parse_version(r[k])
    elif name == "scan":
        for item in body["packages"]:
            domain.parse_version(item["version"])


# ---- recorded step: repeated key, stale_time, state (§4, §12) -----------------
def run_recorded(caller, name, params, path, key, body):
    """Run a mutating request from the repeated-key step on. Returns (status, body, new)."""
    canon = canonical(body)
    rec = STATE.idem.get((caller, key))
    if rec is not None:
        if rec["path"] == path and rec["body"] == canon:
            return rec["status"], rec["resp"], False
        st, rb = err(409, "idempotency_key_reuse", "key used with a different body or path")
        return st, rb, False
    if body["day"] < STATE.highest_day:
        status, resp = err(409, "stale_time", "day is lower than the highest accepted day")
    else:
        try:
            status, resp = apply_op(name, params, body)
        except Refusal as r:
            status, resp = r.status, error_body(r.code, r.message)
        if status in (200, 201) and body["day"] > STATE.highest_day:
            STATE.highest_day = body["day"]
    STATE.idem[(caller, key)] = {"path": path, "body": canon, "status": status, "resp": resp}
    return status, resp, True


def apply_op(name, params, body):
    if name == "tokens":
        return STATE.op_tokens(body)
    if name == "release":
        return STATE.op_release(body)
    if name == "advisory":
        return STATE.op_advisory(body)
    if name == "exploited":
        return STATE.op_exploited(params[0], body)
    if name == "scan":
        return STATE.op_scan(params[0], body)
    if name == "change":
        return STATE.op_change(params[0], body)
    if name == "plan":
        return STATE.op_plan(body)
    raise AssertionError(name)


# ---- test endpoints (§4, §13) ---------------------------------------------------
def export_doc():
    state = STATE.to_doc()
    digest = hashlib.sha256(EXPORT_SALT + canonical(state).encode("utf-8")).hexdigest()
    return {"format": EXPORT_FORMAT, "state": state, "checksum": digest}


def handle_reset(raw):
    global STATE
    try:
        body = validate.validate_reset(parse_json(raw))
    except (ValueError, validate.Invalid) as e:
        return err(422, "validation_failed", str(e) or "invalid reset body")
    new = State()
    new.reset(body)
    JOURNAL.restart({"t": "reset", "body": body})
    STATE = new
    return 204, None


def handle_import(raw):
    global STATE
    try:
        doc = parse_json(raw)
        if not isinstance(doc, dict) or set(doc) != {"format", "state", "checksum"}:
            raise ValueError("not an export document")
        if doc["format"] != EXPORT_FORMAT or not isinstance(doc["checksum"], str):
            raise ValueError("not an export document")
        want = hashlib.sha256(EXPORT_SALT + canonical(doc["state"]).encode("utf-8")).hexdigest()
        if want != doc["checksum"]:
            raise ValueError("checksum mismatch")
        new = State.from_doc(doc["state"])
    except Exception as e:  # any malformed or foreign document changes nothing
        return err(422, "validation_failed", "import refused: %s" % e)
    JOURNAL.restart({"t": "import", "state": doc["state"]})
    STATE = new
    return 204, None


# ---- dispatch ------------------------------------------------------------------
def handle(method, target, headers, raw):
    parts = urlsplit(target)
    path = parts.path
    if path == "/health" and method == "GET":
        return 200, {"status": "ok"}
    if path == "/_test/reset" and method == "POST":
        return handle_reset(raw)
    if path == "/_test/export" and method == "GET":
        return 200, export_doc()
    if path == "/_test/import" and method == "POST":
        return handle_import(raw)

    name, params, roles = match_route(method, path)
    if name is None:
        return err(404, "not_found", "no such route")

    # 1. token
    auth = headers.get("Authorization") or ""
    token = auth[7:] if auth.startswith("Bearer ") else None
    caller = STATE.token_to_caller.get(token) if token else None
    if caller is None:
        return err(401, "unauthenticated", "missing or unknown token")
    # 2. what the caller may do
    if role_of(caller) not in roles:
        return err(403, "forbidden", "caller may not make this call")
    # 3. ids in the path
    if name in ("exploited", "get_advisory"):
        if params[0] not in STATE.advisories:
            return err(404, "not_found", "unknown advisory")
    if name in ("scan", "change", "get_deployment"):
        dep = STATE.deployments.get(params[0])
        if dep is None or (role_of(caller) == "team" and "team:" + dep["team_id"] != caller):
            return err(404, "not_found", "unknown deployment")

    # reads
    if name == "get_advisory":
        return 200, {"advisory": STATE.advisory_json(params[0])}
    if name == "get_deployment":
        return 200, {"deployment": STATE.deployment_json(params[0])}
    if name == "summary":
        return 200, STATE.summary()
    if name == "exposures":
        return list_exposures(caller, parts.query)

    # 4. body (includes the Idempotency-Key header, ruling R2)
    key = headers.get("Idempotency-Key")
    if not validate.valid_idempotency_key(key):
        return err(422, "validation_failed", "missing or invalid Idempotency-Key")
    try:
        body = VALIDATORS[name](parse_json(raw))
        check_versions(name, body)
    except (ValueError, validate.Invalid) as e:
        return err(422, "validation_failed", str(e) or "invalid body")

    status, resp, new = run_recorded(caller, name, params, path, key, body)
    if new:
        JOURNAL.append({"t": "req", "caller": caller, "name": name, "params": params,
                        "path": path, "key": key, "body": body})
    return status, resp


def list_exposures(caller, query):
    try:
        q = validate.parse_exposures_query(parse_qs(query, keep_blank_values=True))
    except validate.Invalid as e:
        return err(422, "validation_failed", str(e) or "invalid query")
    if role_of(caller) == "team":
        team = caller[5:]
        visible = [d for d, rec in STATE.deployments.items() if rec["team_id"] == team]
    else:
        visible = list(STATE.deployments)
    if q["deployment_id"] is not None:
        if q["deployment_id"] not in visible:
            return err(404, "not_found", "unknown deployment")
        visible = [q["deployment_id"]]
    after = tuple(q["after"]) if q["after"] is not None else None
    return 200, STATE.list_exposures(visible, q["limit"], after)


# ---- replay ----------------------------------------------------------------------
def replay(entries):
    global STATE
    for e in entries:
        t = e["t"]
        if t == "reset":
            STATE = State()
            STATE.reset(e["body"])
        elif t == "import":
            STATE = State.from_doc(e["state"])
        else:
            run_recorded(e["caller"], e["name"], e["params"], e["path"], e["key"], e["body"])


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 1024  # §2: up to 50 in flight; default backlog 5 drops SYNs


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _serve(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            with LOCK:
                status, body = handle(method, self.path, self.headers, raw)
                durable_at = JOURNAL.written
            # every response waits until the state it reflects is on disk (§2)
            JOURNAL.wait_durable(durable_at)
        except Exception as e:  # never leave a request without an answer
            sys.stderr.write("internal error: %r\n" % (e,))
            status, body = 500, error_body("internal", "internal error")
        if body is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")

    def do_PUT(self):
        self._serve("PUT")

    def do_DELETE(self):
        self._serve("DELETE")

    def do_PATCH(self):
        self._serve("PATCH")


def main():
    global JOURNAL
    data_dir = os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    JOURNAL = Journal(os.path.join(data_dir, "journal.jsonl"))
    replay(JOURNAL.load())
    # compact: one snapshot entry, so the next start is fast
    JOURNAL.restart({"t": "import", "state": STATE.to_doc()})
    port = int(os.environ.get("PORT", "8080"))
    server = Server(("0.0.0.0", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
