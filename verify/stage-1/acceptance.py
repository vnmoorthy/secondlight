#!/usr/bin/env python3
"""Black-box acceptance for Exposure stage 1, written from spec/stage-1.md only.

usage: BASE_URL=http://127.0.0.1:8080 python3 acceptance.py [name-filter]
  RESTART_CMD='docker kill -s KILL NAME && docker start NAME'  enables the kill/restart cases
  VOLUME=1  enables the full section-2 data-volume timing case
Exit 0 only when every case passes.
"""
import http.client, json, os, subprocess, sys, threading, time, urllib.parse, uuid

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8080")
U = urllib.parse.urlparse(BASE)
FEED, SCAN, OPS, T1, T2 = "tok-feed", "tok-scan", "tok-ops", "tok-t1", "tok-t2"
AUTO = object()
SLOW = []  # (seconds, method, path)

def call(method, path, token=None, body=None, key=AUTO, raw=None, timeout=15):
    h = {}
    if token is not None:
        h["Authorization"] = "Bearer " + token
    data = None
    if raw is not None:
        data = raw if isinstance(raw, bytes) else raw.encode()
    elif body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = "application/json"
    if method == "POST" and not path.startswith("/_test/"):
        if key is AUTO:
            key = uuid.uuid4().hex
        if key is not None:
            h["Idempotency-Key"] = key
    c = http.client.HTTPConnection(U.hostname, U.port, timeout=timeout)
    t0 = time.time()
    try:
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read()
    finally:
        c.close()
    dt = time.time() - t0
    lim = 10.0 if path.startswith("/_test/reset") or path.startswith("/_test/import") else 1.0
    if dt > lim:
        SLOW.append((round(dt, 3), method, path))
    try:
        js = json.loads(txt) if txt else None
    except ValueError:
        js = {"_raw": txt[:200].decode("latin1")}
    return r.status, js

def code(js):
    try:
        return js["error"]["code"]
    except Exception:
        return None

RESET = {
    "teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 5, "windows": [0, 1, 2, 3, 4, 5, 6]},
        {"deployment_id": "d3", "team_id": "t1", "criticality": 1, "windows": [1]},
    ],
    "feed_token": FEED, "scanner_token": SCAN, "ops_token": OPS,
}

class Fail(Exception):
    pass

def eq(got, want, what):
    if got != want:
        raise Fail("%s: expected %r, got %r" % (what, want, got))

def st(resp, status, errcode=None, what=""):
    s, js = resp
    if s != status or (errcode is not None and code(js) != errcode):
        raise Fail("%s: expected %s %s, got %s %s" % (what, status, errcode or "", s, json.dumps(js)[:300]))
    if errcode is not None and not isinstance(js["error"].get("message"), str):
        raise Fail("%s: error has no text message" % what)
    return js

def reset(body=None):
    st(call("POST", "/_test/reset", body=body or RESET), 204, what="reset")

def release(pkg, ver, day, **kw):
    return call("POST", "/releases", FEED, {"package": pkg, "version": ver, "day": day}, **kw)

def advisory(aid, pkg, ranges, sev, day, lik=100, **kw):
    return call("POST", "/advisories", FEED, {"advisory_id": aid, "package": pkg,
                "ranges": [{"introduced": a, "fixed": b} for a, b in ranges],
                "severity": sev, "likelihood": lik, "day": day}, **kw)

def scan(dep, day, pkgs, **kw):
    return call("POST", "/deployments/%s/scans" % dep, SCAN,
                {"day": day, "packages": [{"package": p, "version": v} for p, v in pkgs]}, **kw)

def exposures(token=OPS, q=""):
    return st(call("GET", "/exposures" + q, token), 200, what="GET /exposures" + q)

def libz(day=0, vers=("1.0.0", "1.1.0", "1.2.0", "1.10.0")):
    for v in vers:
        st(release("libz", v, day), 201, what="release libz " + v)

# ------------------------------------------------------------------ cases
def t_health():
    st(call("GET", "/health"), 200, what="health")

def t_reset_validation():
    reset()
    def bad(mut, what):
        b = json.loads(json.dumps(RESET)); mut(b)
        st(call("POST", "/_test/reset", body=b), 422, "validation_failed", "reset " + what)
    bad(lambda b: b["teams"].append({"team_id": "t1", "token": "zz"}), "duplicate team id")
    bad(lambda b: b["deployments"].append(dict(b["deployments"][0])), "duplicate deployment id")
    bad(lambda b: b.update(feed_token=T1), "feed token equals a team token")
    bad(lambda b: b.update(ops_token=SCAN), "ops token equals scanner token")
    bad(lambda b: b["teams"][1].update(token=T1), "two teams share a token")
    bad(lambda b: b.update(feed_token=""), "empty token")
    bad(lambda b: b["deployments"][0].update(team_id="nope"), "deployment team not listed")
    bad(lambda b: b["deployments"][0].update(criticality=6), "criticality 6")
    bad(lambda b: b["deployments"][0].update(criticality=0), "criticality 0")
    bad(lambda b: b["deployments"][0].update(criticality=True), "criticality true")
    bad(lambda b: b["deployments"][0].update(windows=[]), "empty windows")
    bad(lambda b: b["deployments"][0].update(windows=[7]), "window 7")
    bad(lambda b: b["deployments"][0].update(windows=[1, 1]), "duplicate window")
    bad(lambda b: b.update(extra=1), "unknown top-level field")
    bad(lambda b: b["teams"][0].update(extra=1), "unknown field inside a team")
    bad(lambda b: b["deployments"][0].update(extra=1), "unknown field inside a deployment")
    bad(lambda b: b.pop("ops_token"), "missing ops_token")
    bad(lambda b: b["deployments"][0].update(deployment_id="a/b"), "deployment id with slash")
    st(call("POST", "/_test/reset", raw="{not json"), 422, "validation_failed", "malformed reset")
    st(call("POST", "/_test/reset", raw="[]"), 422, "validation_failed", "reset body is a list")
    st(call("GET", "/deployments/d1", T1), 200, what="state unchanged after refused resets")

def t_reset_clears():
    reset(); libz()
    st(scan("d1", 3, [("libz", "1.0.0")]), 200, what="scan")
    st(call("POST", "/plans", OPS, {"day": 3, "slots": 1}), 201, what="plan")
    reset()
    eq(st(call("GET", "/summary", OPS), 200, what="summary"), {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}, "summary after reset")
    d = st(call("GET", "/deployments/d1", OPS), 200)["deployment"]
    eq(d, {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3], "packages": [], "last_scan_day": None}, "deployment after reset")
    st(release("libz", "1.0.0", 0), 201, what="release exists again after reset -> must be 201")
    st(call("POST", "/plans", OPS, {"day": 3, "slots": 1}), 201, what="plan day free again after reset")

def t_auth_and_order():
    reset(); libz()
    st(call("GET", "/summary"), 401, "unauthenticated", "no token")
    st(call("GET", "/summary", "nope"), 401, "unauthenticated", "unknown token")
    st(call("POST", "/releases", None, {"bogus": 1}), 401, "unauthenticated", "token checked before body")
    st(call("POST", "/releases", T1, {"bogus": 1}), 403, "forbidden", "team publishes a release")
    st(call("POST", "/releases", OPS, {"package": "x", "version": "1.0.0", "day": 0}), 403, "forbidden", "ops publishes a release")
    st(call("POST", "/advisories", SCAN, {}), 403, "forbidden", "scanner publishes advisory")
    st(call("GET", "/summary", FEED), 403, "forbidden", "feed reads summary")
    st(call("GET", "/summary", T1), 403, "forbidden", "team reads summary")
    st(call("GET", "/deployments/d1", SCAN), 403, "forbidden", "scanner reads deployment")
    st(call("GET", "/advisories/none", T1), 403, "forbidden", "team reads advisory (403 before path 404)")
    st(call("GET", "/exposures", FEED), 403, "forbidden", "feed reads exposures")
    st(call("POST", "/plans", T1, {"day": 0, "slots": 1}), 403, "forbidden", "team asks for plan")
    st(call("POST", "/tokens", FEED, {"role": "feed", "token": "n1", "day": 0}), 403, "forbidden", "feed gives tokens")
    st(call("POST", "/deployments/nope/scans", T1, {}), 403, "forbidden", "may-do checked before path id")
    st(call("POST", "/deployments/d1/changes", SCAN, {"day": 0, "criticality": 2}), 403, "forbidden", "scanner changes deployment")
    st(call("GET", "/deployments/d1", T1), 200, what="team reads own deployment")
    st(call("GET", "/deployments/d2", T1), 404, "not_found", "another team's deployment is 404 to a team")
    st(call("GET", "/deployments/d2", OPS), 200, what="ops reads any deployment")
    st(call("GET", "/deployments/nope", OPS), 404, "not_found", "unknown deployment")
    st(call("GET", "/advisories/nope", OPS), 404, "not_found", "unknown advisory")
    st(call("POST", "/deployments/nope/scans", SCAN, {"bogus": 1}), 404, "not_found", "path id checked before body")
    st(call("POST", "/advisories/nope/exploited", FEED, {"bogus": 1}), 404, "not_found", "path id before body (exploited)")
    st(call("POST", "/deployments/nope/changes", OPS, {}), 404, "not_found", "path id before body (changes)")
    st(call("GET", "/nothing-here", OPS), 404, "not_found", "unknown route")
    # body before repeated key
    st(release("pk", "1.0.0", 0, key="kb"), 201, what="release")
    st(call("POST", "/releases", FEED, {"package": "pk", "version": "bad", "day": 0}, key="kb"), 422, "validation_failed", "body checked before repeated key")
    # repeated key before stale_time, stale_time before state
    st(release("pk", "2.0.0", 10), 201, what="release day 10")
    st(release("pk", "1.0.0", 0, key="kb"), 201, what="repeat recognised before stale_time")
    st(release("pk", "1.0.0", 5, key="kb"), 409, "idempotency_key_reuse", "different body with a used key, checked before stale_time")
    st(release("pk", "1.0.0", 5), 409, "stale_time", "stale_time before already_released")
    st(release("pk", "1.0.0", 10), 409, "already_released", "state check last")
    st(scan("d1", 9, [("libz", "7.7.7")]), 409, "stale_time", "stale_time before unknown_release")
    st(call("POST", "/tokens", OPS, {"team_id": "ghost", "token": "nx", "day": 9}), 409, "stale_time", "stale_time before unknown team")
    st(call("POST", "/tokens", OPS, {"team_id": "ghost", "token": "nx", "day": 10}), 404, "not_found", "unknown team in /tokens")

def t_days():
    reset()
    st(release("p", "1.0.0", 5), 201, what="day 5")
    st(release("p", "1.0.1", 5), 201, what="equal day accepted")
    st(release("p", "1.0.2", 4), 409, "stale_time", "lower day refused")
    st(call("GET", "/summary", OPS), 200)
    st(release("p", "1.0.0", 99), 409, "already_released", "refusal at day 99")
    st(release("p", "1.0.3", 422), 201, what="x") if False else None
    st(release("p", "1.0.2", 5), 201, what="a 409 must not raise the highest accepted day")
    eq(st(call("GET", "/summary", OPS), 200)["day"], 5, "summary day")
    for bad, what in ((-1, "negative"), (True, "bool"), ("3", "string"), (None, "null"), (1.5, "fraction")):
        st(release("p", "9.0.0", bad), 422, "validation_failed", "day " + what)
    st(call("POST", "/releases", FEED, {"package": "p", "version": "9.0.0"}), 422, "validation_failed", "missing day")
    eq(st(call("GET", "/summary", OPS), 200)["day"], 5, "summary day after 422s")

def t_versions_and_names():
    reset()
    for v in ("1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "1.2.3-rc1", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
              "1000000000.0.0", "1..3", "", "+1.2.3", "-1.2.3", "\u0661.2.3", "1.2.x"):
        st(release("p", v, 0), 422, "validation_failed", "version %r" % v)
    for v in (123, None, 1.2, ["1.2.3"]):
        st(release("p", v, 0), 422, "validation_failed", "version %r" % (v,))
    for v in ("0.0.0", "999999999.999999999.999999999", "1.10.0"):
        eq(st(release("p", v, 0), 201, what="version " + v), {"release": {"package": "p", "version": v, "day": 0}}, "release body")
    for n in ("", "P", "-a", "a_b", "a" * 65, "a.b", "a b"):
        st(release(n, "1.0.0", 0), 422, "validation_failed", "package name %r" % n)
    for n in ("a", "0", "a-", "9-x", "a" * 64):
        st(release(n, "1.0.0", 0), 201, what="package name %r" % n)
    st(call("POST", "/releases", FEED, {"package": "p", "version": "3.0.0", "day": 0, "x": 1}), 422, "validation_failed", "unknown field")
    st(call("POST", "/releases", FEED, raw="{"), 422, "validation_failed", "malformed json")
    st(call("POST", "/releases", FEED, raw="[1]"), 422, "validation_failed", "body not an object")
    st(call("POST", "/releases", FEED, raw=""), 422, "validation_failed", "empty body")
    st(release("p", "3.0.0", 0, key=None), 422, "validation_failed", "missing Idempotency-Key")
    st(release("p", "3.0.0", 0, key="k" * 201), 422, "validation_failed", "201-char Idempotency-Key")
    st(release("p", "3.0.0", 0, key="k" * 200), 201, what="200-char Idempotency-Key")
    st(release("p", "3.0.1", 0, key="k"), 201, what="1-char Idempotency-Key")

def t_advisories():
    reset()
    r = [("1.0.0", "1.2.0")]
    js = st(advisory("A1", "libz", r, 75, 3, lik=120), 201, what="advisory for a package with no release")
    want = {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": 75, "likelihood": 120, "published_day": 3, "exploited_day": None}
    eq(js, {"advisory": want}, "advisory body")
    eq(st(call("GET", "/advisories/A1", OPS), 200), {"advisory": want}, "GET advisory")
    st(advisory("A1", "other", r, 1, 3), 409, "already_exists", "known advisory id")
    def bad(what, **over):
        b = {"advisory_id": "B1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}], "severity": 75, "likelihood": 120, "day": 3}
        for k, v in over.items():
            if v is KeyError: b.pop(k)
            else: b[k] = v
        st(call("POST", "/advisories", FEED, b), 422, "validation_failed", "advisory " + what)
    bad("no ranges", ranges=[])
    bad("11 ranges", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}] * 11)
    bad("introduced equals fixed", ranges=[{"introduced": "1.0.0", "fixed": "1.0.0"}])
    bad("introduced newer than fixed", ranges=[{"introduced": "1.10.0", "fixed": "1.9.0"}])
    bad("unknown field in range", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0", "x": 1}])
    bad("range missing fixed", ranges=[{"introduced": "1.0.0"}])
    bad("range bad version", ranges=[{"introduced": "1.0", "fixed": None}])
    bad("ranges not a list", ranges={"introduced": None, "fixed": None})
    bad("severity 101", severity=101)
    bad("severity -1", severity=-1)
    bad("severity bool", severity=True)
    bad("likelihood 1001", likelihood=1001)
    bad("likelihood missing", likelihood=KeyError)
    bad("advisory id with slash", advisory_id="a/b")
    bad("advisory id 65 chars", advisory_id="a" * 65)
    bad("unknown field", extra=1)
    st(advisory("B2", "libz", [(None, None)] * 10, 0, 3, lik=0), 201, what="10 ranges, null bounds, severity 0, likelihood 0")
    st(advisory("B3", "libz", [("1.9.0", "1.10.0")], 100, 3, lik=1000), 201, what="1.9.0 older than 1.10.0; severity 100, likelihood 1000")
    js = st(call("POST", "/advisories/A1/exploited", FEED, {"day": 9}), 200, what="exploited")
    eq(js, {"advisory": dict(want, exploited_day=9)}, "exploited body")
    st(call("POST", "/advisories/A1/exploited", FEED, {"day": 9}), 409, "already_exploited", "second flag")
    st(call("POST", "/advisories/A1/exploited", FEED, {"day": 9, "x": 1}), 422, "validation_failed", "unknown field")
    st(call("POST", "/advisories/A1/exploited", FEED, {}), 422, "validation_failed", "missing day")
    eq(st(call("GET", "/advisories/A1", OPS), 200)["advisory"]["exploited_day"], 9, "GET after flag")

def t_scans():
    reset(); libz()
    st(release("abc", "2.0.0", 0), 201)
    js = st(scan("d1", 4, [("libz", "1.0.0"), ("abc", "2.0.0")]), 200, what="scan")
    want = {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3],
            "packages": [{"package": "abc", "version": "2.0.0"}, {"package": "libz", "version": "1.0.0"}], "last_scan_day": 4}
    eq(js, {"deployment": want}, "scan body (packages in package order)")
    eq(st(call("GET", "/deployments/d1", T1), 200), {"deployment": want}, "GET deployment")
    st(scan("d1", 4, [("libz", "1.0.0"), ("libz", "1.1.0")]), 422, "validation_failed", "package listed twice")
    st(scan("d1", 4, [("libz", "5.0.0")]), 409, "unknown_release", "unreleased version")
    st(scan("d1", 4, [("nopkg", "1.0.0")]), 409, "unknown_release", "unreleased package")
    st(call("POST", "/deployments/d1/scans", SCAN, {"day": 4, "packages": [{"package": "libz", "version": "1.0.0", "x": 1}]}), 422, "validation_failed", "unknown field in package entry")
    st(call("POST", "/deployments/d1/scans", SCAN, {"day": 4}), 422, "validation_failed", "missing packages")
    eq(st(call("GET", "/deployments/d1", OPS), 200), {"deployment": want}, "refused scans change nothing")
    js = st(scan("d1", 6, []), 200, what="empty scan")
    eq(js["deployment"]["packages"], [], "empty scan runs nothing"); eq(js["deployment"]["last_scan_day"], 6, "last_scan_day")
    # changes
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 6}), 422, "validation_failed", "change with neither field")
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 6, "criticality": 6}), 422, "validation_failed", "criticality 6")
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 6, "windows": []}), 422, "validation_failed", "empty windows")
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 6, "windows": [0, 0]}), 422, "validation_failed", "duplicate windows")
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 6, "windows": [1], "team_id": "t2"}), 422, "validation_failed", "unknown field")
    js = st(call("POST", "/deployments/d1/changes", OPS, {"day": 6, "criticality": 5}), 200, what="change criticality")
    eq((js["deployment"]["criticality"], js["deployment"]["windows"]), (5, [0, 3]), "criticality only")
    js = st(call("POST", "/deployments/d1/changes", OPS, {"day": 7, "windows": [1, 4]}), 200, what="change windows")
    eq((js["deployment"]["criticality"], js["deployment"]["windows"]), (5, [1, 4]), "windows only")

EXP = lambda **k: dict({"deployment_id": "d1", "advisory_id": "A1", "package": "libz", "version": "1.0.0",
                        "opened_day": 5, "fix_by": 35, "exploited": False, "overdue": False}, **k)

def t_exposure_lifecycle():
    reset(); libz()
    st(scan("d1", 4, [("libz", "1.0.0")]), 200)
    eq(exposures(), {"exposures": [], "has_more": False}, "no advisory yet")
    st(advisory("A1", "libz", [("1.0.0", "1.2.0")], 75, 5), 201)
    eq(exposures(), {"exposures": [EXP()], "has_more": False}, "opens through publication, on the advisory's day")
    st(scan("d1", 6, [("libz", "1.1.0")]), 200)
    eq(exposures()["exposures"], [EXP(version="1.1.0")], "still inside the range: same exposure, version updated")
    st(scan("d1", 8, [("libz", "1.2.0")]), 200)
    eq(exposures()["exposures"], [], "fixed version closes it")
    st(scan("d1", 9, [("libz", "1.0.0")]), 200)
    eq(exposures()["exposures"], [EXP(opened_day=9, fix_by=39)], "holds again: new exposure")
    st(scan("d1", 10, [("libz", "1.10.0")]), 200)
    eq(exposures()["exposures"], [], "1.10.0 is newer than 1.2.0")
    st(scan("d1", 11, [("libz", "1.1.0")]), 200)
    st(scan("d1", 12, []), 200)
    eq(exposures()["exposures"], [], "runs nothing: closed")
    # fix_by tiers, opening through a scan; two ranges; null bounds
    for i, (sev, add) in enumerate(((100, 7), (90, 7), (89, 30), (70, 30), (69, 90), (40, 90), (39, 180), (0, 180))):
        st(advisory("S%d" % i, "libz", [(None, "1.0.0"), ("1.1.0", "1.2.0")], sev, 12), 201)
    st(scan("d2", 13, [("libz", "1.1.0")]), 200)
    got = {e["advisory_id"]: (e["opened_day"], e["fix_by"]) for e in exposures()["exposures"]}
    eq(got, dict([("A1", (13, 43))] + [("S%d" % i, (13, 13 + a)) for i, a in enumerate((7, 7, 30, 30, 90, 90, 180, 180))]), "fix_by tiers")
    st(scan("d2", 14, [("libz", "1.0.0")]), 200)
    eq([e["advisory_id"] for e in exposures()["exposures"]], ["A1"], "1.0.0 is outside [null,1.0.0) and [1.1.0,1.2.0)")
    eq(exposures()["exposures"][0]["opened_day"], 13, "A1 held throughout on d2")
    st(advisory("N1", "libz", [("1.2.0", None)], 50, 14), 201)
    st(advisory("N2", "libz", [(None, None)], 50, 14), 201)
    eq([e["advisory_id"] for e in exposures()["exposures"]], ["A1", "N2"], "null bounds")

def t_weights_summary():
    reset(); libz()
    st(scan("d1", 4, [("libz", "1.0.0")]), 200)
    st(advisory("A1", "libz", [("1.0.0", "1.2.0")], 75, 5), 201)
    eq(st(call("GET", "/summary", OPS), 200), {"day": 5, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 225}, "summary day 5")
    st(release("zz", "1.0.0", 35), 201)
    eq(st(call("GET", "/summary", OPS), 200), {"day": 35, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 225}, "day == fix_by is not overdue")
    st(release("zz", "1.0.1", 36), 201)
    eq(st(call("GET", "/summary", OPS), 200), {"day": 36, "open_exposures": 1, "overdue": 1, "exploited_open": 0, "risk": 1125}, "day > fix_by")
    eq(exposures()["exposures"], [EXP(overdue=True)], "overdue exposure")
    st(call("POST", "/advisories/A1/exploited", FEED, {"day": 36}), 200)
    eq(st(call("GET", "/summary", OPS), 200), {"day": 36, "open_exposures": 1, "overdue": 1, "exploited_open": 1, "risk": 11250}, "exploited_day <= d")
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 36, "criticality": 5}), 200)
    eq(st(call("GET", "/summary", OPS), 200)["risk"], 18750, "risk uses the changed criticality")
    eq(exposures()["exposures"], [EXP(overdue=True, exploited=True)], "a change does not move fix_by")
    st(scan("d2", 36, [("libz", "1.1.0")]), 200)
    eq(st(call("GET", "/summary", OPS), 200), {"day": 36, "open_exposures": 2, "overdue": 1, "exploited_open": 2, "risk": 18750 + 5 * 75 * 10}, "two exposures")

def t_exposures_listing():
    reset({"teams": RESET["teams"], "feed_token": FEED, "scanner_token": SCAN, "ops_token": OPS,
           "deployments": [{"deployment_id": i, "team_id": t, "criticality": 1, "windows": [0]}
                           for i, t in (("d1", "t1"), ("d10", "t2"), ("d2", "t1"), ("D9", "t2"), ("empty", "t1"))]})
    libz()
    advs = ["A1", "A10", "A2", "a1", "B"]
    for a in advs:
        st(advisory(a, "libz", [(None, "1.2.0")], 50, 1), 201)
    for d in ("d1", "d10", "d2", "D9"):
        st(scan(d, 2, [("libz", "1.0.0")]), 200)
    order = [(d, a) for d in sorted(["d1", "d10", "d2", "D9"]) for a in sorted(advs)]
    eq(sorted(advs), ["A1", "A10", "A2", "B", "a1"], "sanity")
    allx = exposures(q="?limit=500")
    eq([(e["deployment_id"], e["advisory_id"]) for e in allx["exposures"]], order, "deployment_id then advisory_id, as strings")
    eq(allx["has_more"], False, "has_more")
    seen, after, pages = [], None, 0
    while True:
        js = exposures(q="?limit=3" + ("&after=" + after if after else ""))
        seen += [(e["deployment_id"], e["advisory_id"]) for e in js["exposures"]]; pages += 1
        if not js["has_more"]: break
        eq(len(js["exposures"]), 3, "full page"); after = "%s/%s" % seen[-1]
        if pages > 20: raise Fail("pagination does not end")
    eq(seen, order, "paged listing equals full listing")
    eq(exposures(q="?limit=20"), {"exposures": allx["exposures"], "has_more": False}, "limit == count")
    eq(exposures(q="?limit=19")["has_more"], True, "limit == count-1")
    eq([(e["deployment_id"], e["advisory_id"]) for e in exposures(q="?after=d1/A11&limit=2")["exposures"]], [("d1", "A2"), ("d1", "B")], "after a pair that is not an exposure")
    eq(exposures(q="?after=d2/a1"), {"exposures": [], "has_more": False}, "after the last")
    eq([e["advisory_id"] for e in exposures(q="?deployment_id=d10")["exposures"]], sorted(advs), "deployment filter")
    eq(exposures(q="?deployment_id=empty"), {"exposures": [], "has_more": False}, "deployment with none")
    eq([(e["deployment_id"], e["advisory_id"]) for e in exposures(q="?deployment_id=d10&after=d10/A2&limit=1")["exposures"]], [("d10", "B")], "filter + after + limit")
    eq(sorted({e["deployment_id"] for e in exposures(T1, "?limit=500")["exposures"]}), ["d1", "d2"], "team sees only its own")
    eq(len(exposures(T2)["exposures"]), 10, "team t2 count")
    st(call("GET", "/exposures?deployment_id=nope", OPS), 404, "not_found", "unknown deployment filter")
    st(call("GET", "/exposures?deployment_id=d10", T1), 404, "not_found", "another team's deployment filter")
    eq(len(exposures(T1, "?deployment_id=d1")["exposures"]), 5, "own filter")
    for q in ("limit=0", "limit=501", "limit=abc", "limit=-1", "limit=1.5", "limit=", "after=d1", "after=d1/A1/x", "after=/A1", "after=d1/", "after=d%201/A1"):
        st(call("GET", "/exposures?" + q, OPS), 422, "validation_failed", "query " + q)
    eq(len(exposures(q="?limit=1")["exposures"]), 1, "limit 1"); eq(len(exposures(q="?limit=500")["exposures"]), 20, "limit 500")

def check_plan(plan, day, slots, state, closable):
    """state: {dep: (windows, {pkg: ver})}; released: libz only. closable: set of (dep,pkg) with a closing upgrade."""
    eq((plan.get("day"), plan.get("slots")), (day, slots), "plan day/slots")
    eq(set(plan), {"day", "slots", "upgrades"}, "plan fields")
    ups = plan["upgrades"]; seen = set()
    if len(ups) > slots: raise Fail("rule 3: more upgrades than slots: %r" % ups)
    tup = lambda v: tuple(int(x) for x in v.split("."))
    for u in ups:
        eq(set(u), {"deployment_id", "package", "version"}, "upgrade fields")
        w, pk = state[u["deployment_id"]]
        if day % 7 not in w: raise Fail("rule 3: outside window: %r" % u)
        if u["package"] not in pk: raise Fail("rule 3: package not run: %r" % u)
        if u["version"] not in state["_released"][u["package"]]: raise Fail("rule 3: not released: %r" % u)
        if not tup(u["version"]) > tup(pk[u["package"]]): raise Fail("rule 3: not newer: %r" % u)
        k = (u["deployment_id"], u["package"])
        if k in seen: raise Fail("rule 3: two upgrades for %r" % (k,))
        seen.add(k)
    if len(ups) < slots and closable - seen:
        raise Fail("rule 4: %d upgrades < %d slots but %r could still be closed" % (len(ups), slots, sorted(closable - seen)))
    return ups

def t_plans():
    reset(); libz()
    st(release("old", "1.0.0", 0), 201)
    st(advisory("A1", "libz", [("1.0.0", "1.2.0")], 75, 1), 201)
    st(advisory("NOFIX", "old", [(None, None)], 100, 1), 201)
    st(scan("d1", 2, [("libz", "1.0.0"), ("old", "1.0.0")]), 200)   # windows 0,3
    st(scan("d2", 2, [("libz", "1.1.0")]), 200)                      # every day
    st(scan("d3", 2, [("libz", "1.0.0")]), 200)                      # window 1 only
    state = {"d1": ([0, 3], {"libz": "1.0.0", "old": "1.0.0"}), "d2": (list(range(7)), {"libz": "1.1.0"}), "d3": ([1], {"libz": "1.0.0"}),
             "_released": {"libz": ["1.0.0", "1.1.0", "1.2.0", "1.10.0"], "old": ["1.0.0"]}}
    for b, what in (({"day": 7}, "missing slots"), ({"day": 7, "slots": 1001}, "slots 1001"), ({"day": 7, "slots": -1}, "slots -1"),
                    ({"day": 7, "slots": True}, "slots bool"), ({"day": 7, "slots": 1, "x": 1}, "unknown field"), ({"slots": 1}, "missing day")):
        st(call("POST", "/plans", OPS, b), 422, "validation_failed", "plan " + what)
    js = st(call("POST", "/plans", OPS, {"day": 5, "slots": 0}), 201, what="slots 0")
    eq(js, {"plan": {"day": 5, "slots": 0, "upgrades": []}}, "plan with 0 slots")
    js = st(call("POST", "/plans", OPS, {"day": 6, "slots": 1000}), 201, what="plan day 6 (6 mod 7: only d2 in window)")
    ups = check_plan(js["plan"], 6, 1000, state, {("d2", "libz")})
    eq([u["deployment_id"] for u in ups], ["d2"], "day 6: only d2 is in its window and closable")
    if ups[0]["version"] not in ("1.2.0", "1.10.0"): raise Fail("d2 upgrade does not close A1: %r" % ups)
    js1 = st(call("POST", "/plans", OPS, {"day": 7, "slots": 1}, key="plan7"), 201, what="plan day 7 slots 1")
    eq(len(check_plan(js1["plan"], 7, 1, state, {("d1", "libz"), ("d2", "libz")})), 1, "slots 1 with two closable -> exactly one upgrade")
    st(call("POST", "/plans", OPS, {"day": 7, "slots": 5}), 409, "already_planned", "one plan per day")
    eq(st(call("POST", "/plans", OPS, {"day": 7, "slots": 1}, key="plan7"), 201), js1, "plan replay")
    js = st(call("POST", "/plans", OPS, {"day": 8, "slots": 12}), 201, what="plan day 8 (window 1: d2, d3)")
    eq(sorted(u["deployment_id"] for u in check_plan(js["plan"], 8, 12, state, {("d2", "libz"), ("d3", "libz")})), ["d2", "d3"], "day 8 plan")
    for d, (w, pk) in state.items():
        if d != "_released":
            got = {p["package"]: p["version"] for p in st(call("GET", "/deployments/" + d, OPS), 200)["deployment"]["packages"]}
            eq(got, pk, "a plan changes nothing a deployment runs (%s)" % d)
    eq(st(call("GET", "/summary", OPS), 200)["open_exposures"], 4, "plans close nothing by themselves")
    # change windows: plans asked after the change use them
    st(call("POST", "/deployments/d3/changes", OPS, {"day": 9, "windows": [2]}), 200)
    state["d3"] = ([2], state["d3"][1])
    js = st(call("POST", "/plans", OPS, {"day": 9, "slots": 12}), 201)
    eq(sorted(u["deployment_id"] for u in check_plan(js["plan"], 9, 12, state, {("d2", "libz"), ("d3", "libz")})), ["d2", "d3"], "plan after a windows change")

def t_tokens():
    reset(); libz()
    st(release("kk", "1.0.0", 1, key="feedkey"), 201)
    js = st(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "new-t1", "day": 2}), 200, what="new team token")
    eq(js, {"token": {"team_id": "t1", "day": 2}}, "token body does not repeat the token")
    st(call("GET", "/deployments/d1", T1), 401, "unauthenticated", "old token is unknown")
    st(call("GET", "/deployments/d1", "new-t1"), 200, what="new token acts as the team")
    st(call("GET", "/deployments/d2", "new-t1"), 404, "not_found", "new token is still team t1")
    for tok, what in ((T1, "token held before"), ("new-t1", "token held now"), (OPS, "ops token"), (FEED, "feed token"), (T2, "another team's token")):
        st(call("POST", "/tokens", OPS, {"team_id": "t2", "token": tok, "day": 2}), 409, "token_taken", what)
    for b, what in (({"token": "q1", "day": 2}, "neither role nor team_id"), ({"role": "feed", "team_id": "t1", "token": "q1", "day": 2}, "both"),
                    ({"role": "ops", "token": "q1", "day": 2}, "role ops"), ({"role": "team", "token": "q1", "day": 2}, "role team"),
                    ({"role": "feed", "token": "", "day": 2}, "empty token"), ({"role": "feed", "token": 5, "day": 2}, "token not a string"),
                    ({"role": "feed", "token": "q1"}, "missing day"), ({"role": "feed", "token": "q1", "day": 2, "x": 1}, "unknown field")):
        st(call("POST", "/tokens", OPS, b), 422, "validation_failed", "tokens " + what)
    st(call("POST", "/tokens", OPS, {"team_id": "ghost", "token": "q2", "day": 2}), 404, "not_found", "unknown team")
    js = st(call("POST", "/tokens", OPS, {"role": "feed", "token": "new-feed", "day": 3}, key="tk"), 200, what="new feed token")
    eq(js["token"].get("day"), 3, "token day"); eq("token" in js["token"], False, "answer does not repeat the token")
    eq(st(call("POST", "/tokens", OPS, {"role": "feed", "token": "new-feed", "day": 3}, key="tk"), 200), js, "token replay returns the first response, not token_taken")
    st(release("kk", "1.0.1", 3), 401, "unauthenticated", "old feed token")
    st(call("POST", "/releases", "new-feed", {"package": "kk", "version": "1.0.1", "day": 3}), 201, what="new feed token publishes")
    eq(st(call("POST", "/releases", "new-feed", {"package": "kk", "version": "1.0.0", "day": 1}, key="feedkey"), 201),
       {"release": {"package": "kk", "version": "1.0.0", "day": 1}}, "caller keeps its keys with a new token")
    st(call("POST", "/tokens", OPS, {"role": "scanner", "token": "new-scan", "day": 3}), 200, what="new scanner token")
    st(scan("d1", 3, []), 401, "unauthenticated", "old scanner token")
    st(call("POST", "/deployments/d1/scans", "new-scan", {"day": 3, "packages": []}), 200, what="new scanner token scans")
    st(call("POST", "/deployments/d1/scans", "new-feed", {"day": 3, "packages": []}), 403, "forbidden", "feed token cannot scan")
    eq(st(call("GET", "/summary", OPS), 200)["day"], 3, "highest day after token calls")

def t_idempotency():
    reset(); libz()
    b = {"package": "idem", "version": "1.0.0", "day": 1}
    r1 = st(call("POST", "/releases", FEED, b, key="k1"), 201)
    eq(st(call("POST", "/releases", FEED, b, key="k1"), 201), r1, "repeat returns the first response, not already_released")
    eq(st(call("POST", "/releases", FEED, raw='{"day":1,  "version":"1.0.0","package":"idem"}', key="k1"), 201), r1, "same body in another key order / spacing")
    st(call("POST", "/releases", FEED, dict(b, version="1.0.1"), key="k1"), 409, "idempotency_key_reuse", "same key, different body")
    st(advisory("IA", "idem", [(None, None)], 5, 1, key="k1"), 409, "idempotency_key_reuse", "same key, different path")
    st(release("idem", "1.0.1", 1), 201, what="1.0.1 was not released by the refused reuse")
    # same key from another caller is independent
    st(scan("d1", 1, [("libz", "1.0.0")], key="k1"), 200, what="scanner may use a key the feed used")
    st(call("POST", "/plans", OPS, {"day": 1, "slots": 0}, key="k1"), 201, what="ops may use a key the feed used")
    # same key, same body, different path id
    st(scan("d2", 1, [("libz", "1.0.0")], key="k1"), 409, "idempotency_key_reuse", "same key on another deployment's path")
    eq(st(call("GET", "/deployments/d2", OPS), 200)["deployment"]["last_scan_day"], None, "refused reuse changed nothing")
    # a recorded refusal is returned again even when the request would now succeed
    r = st(scan("d1", 2, [("libz", "8.8.8")], key="refuse"), 409, "unknown_release", "first response is a refusal")
    st(release("libz", "8.8.8", 2), 201)
    eq(call("POST", "/deployments/d1/scans", SCAN, {"day": 2, "packages": [{"package": "libz", "version": "8.8.8"}]}, key="refuse"), (409, r), "refusal returned again")
    eq(st(call("GET", "/deployments/d1", OPS), 200)["deployment"]["packages"], [{"package": "libz", "version": "1.0.0"}], "replayed refusal changed nothing")
    # a recorded stale_time is returned again... and a recorded success after the day has moved on
    s1 = st(scan("d1", 3, [("libz", "1.1.0")], key="s3"), 200)
    st(release("libz", "9.0.0", 10), 201)
    stale = st(release("libz", "9.0.1", 4, key="stale"), 409, "stale_time", "stale")
    eq(call("POST", "/releases", FEED, {"package": "libz", "version": "9.0.1", "day": 4}, key="stale"), (409, stale), "stale_time response repeated")
    eq(st(scan("d1", 3, [("libz", "1.1.0")], key="s3"), 200), s1, "retry of an earlier scan still returns its response")
    st(scan("d1", 10, [("libz", "1.2.0")]), 200)
    eq(st(scan("d1", 3, [("libz", "1.1.0")], key="s3"), 200), s1, "replay returns the first body")
    eq(st(call("GET", "/deployments/d1", OPS), 200)["deployment"]["packages"], [{"package": "libz", "version": "1.2.0"}], "no second scan from a replay")
    eq(st(call("GET", "/deployments/d1", OPS), 200)["deployment"]["last_scan_day"], 10, "last_scan_day unchanged by replay")
    # 422 is not recorded: the key is still free
    st(call("POST", "/releases", FEED, {"package": "idem", "version": "x", "day": 10}, key="free"), 422, "validation_failed")
    st(release("idem", "2.0.0", 10, key="free"), 201, what="a key used only on a 422 is still free")
    # exploited + changes replay
    st(advisory("IA", "idem", [(None, None)], 5, 10), 201)
    e1 = st(call("POST", "/advisories/IA/exploited", FEED, {"day": 10}, key="ex"), 200)
    eq(st(call("POST", "/advisories/IA/exploited", FEED, {"day": 10}, key="ex"), 200), e1, "exploited replay is not already_exploited")
    c1 = st(call("POST", "/deployments/d1/changes", OPS, {"day": 10, "criticality": 4}, key="ch"), 200)
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 11, "criticality": 2}), 200)
    eq(st(call("POST", "/deployments/d1/changes", OPS, {"day": 10, "criticality": 4}, key="ch"), 200), c1, "change replay")
    eq(st(call("GET", "/deployments/d1", OPS), 200)["deployment"]["criticality"], 2, "replayed change changed nothing")

def t_concurrency():
    reset(); libz()
    out = []
    def go(f):
        try: out.append(f())
        except Exception as e: out.append(("EXC", repr(e)))
    def burst(fs):
        del out[:]
        th = [threading.Thread(target=go, args=(f,)) for f in fs]
        [t.start() for t in th]; [t.join() for t in th]
        return list(out)
    res = burst([lambda: release("cc", "1.0.0", 1, key="same")] * 50)
    eq(sorted({r[0] for r in res}), [201], "50 concurrent repeats of one key all get the first response")
    res = burst([lambda: release("cc", "2.0.0", 1)] * 50)
    eq(sorted(r[0] for r in res), [201] + [409] * 49, "50 concurrent identical releases with different keys: one 201")
    eq({code(r[1]) for r in res if r[0] == 409}, {"already_released"}, "the rest already_released")
    res = burst([lambda: call("POST", "/plans", OPS, {"day": 2, "slots": 3})] * 50)
    eq(sorted(r[0] for r in res), [201] + [409] * 49, "50 concurrent plans for one day: one plan")
    res = burst([lambda i=i: call("POST", "/tokens", OPS, {"team_id": "t%d" % (1 + i % 2), "token": "race", "day": 2}) for i in range(50)])
    eq(sorted(r[0] for r in res), [200] + [409] * 49, "50 concurrent claims of one token: one winner")
    res = burst([lambda i=i: advisory("C%02d" % i, "libz", [(None, "1.2.0")], 50, 2) for i in range(25)] +
                [lambda i=i: scan("d%d" % (1 + i % 3), 2, [("libz", "1.0.0" if i % 2 else "1.1.0")]) for i in range(25)])
    eq(sorted({r[0] for r in res}), [200, 201], "mixed burst")
    s = st(call("GET", "/summary", OPS), 200)
    eq(s["open_exposures"], 75, "every deployment exposed to every advisory after a mixed burst (rule 2)")
    eq(len(exposures(q="?limit=500")["exposures"]), 75, "listing agrees with summary")

def snapshot():
    snap = {}
    for p in ("/summary", "/exposures?limit=500", "/deployments/d1", "/deployments/d2", "/deployments/d3", "/advisories/A1", "/advisories/A2"):
        snap[p] = call("GET", p, OPS)
    snap["team"] = call("GET", "/exposures", "t1-second")
    return snap

def build_state():
    reset(); libz()
    st(advisory("A1", "libz", [("1.0.0", "1.2.0")], 75, 1), 201)
    st(advisory("A2", "libz", [(None, "1.1.0")], 95, 1, key="adv2"), 201)
    st(scan("d1", 2, [("libz", "1.0.0")], key="scan-d1"), 200)
    st(scan("d2", 2, [("libz", "1.1.0")]), 200)
    st(call("POST", "/advisories/A1/exploited", FEED, {"day": 3}), 200)
    st(call("POST", "/deployments/d1/changes", OPS, {"day": 4, "criticality": 5, "windows": [1, 4]}), 200)
    st(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "t1-second", "day": 4}), 200)
    plan = st(call("POST", "/plans", OPS, {"day": 11, "slots": 5}, key="plan11"), 201)
    refusal = st(scan("d3", 11, [("libz", "4.4.4")], key="refused"), 409, "unknown_release")
    return plan, refusal

def verify_state(snap, plan, refusal, what):
    eq(snapshot(), snap, what + ": reads equal")
    eq(st(call("POST", "/plans", OPS, {"day": 11, "slots": 5}, key="plan11"), 201), plan, what + ": plan replay")
    eq(call("POST", "/deployments/d3/scans", SCAN, {"day": 11, "packages": [{"package": "libz", "version": "4.4.4"}]}, key="refused"), (409, refusal), what + ": recorded refusal replay")
    eq(st(scan("d1", 2, [("libz", "1.0.0")], key="scan-d1"), 200)["deployment"]["last_scan_day"], 2, what + ": scan replay")
    st(call("POST", "/plans", OPS, {"day": 11, "slots": 5}, key="plan11b"), 409, "already_planned", what + ": plan day taken")
    st(release("libz", "5.0.0", 10), 409, "stale_time", what + ": highest accepted day kept")
    st(call("GET", "/deployments/d1", T1), 401, "unauthenticated", what + ": replaced token stays unknown")
    st(call("POST", "/tokens", OPS, {"team_id": "t2", "token": T1, "day": 11}), 409, "token_taken", what + ": once-held token stays taken")
    st(release("libz", "1.0.0", 11), 409, "already_released", what + ": releases kept")
    st(advisory("A2", "libz", [(None, None)], 1, 11), 409, "already_exists", what + ": advisories kept")
    st(release("libz", "5.0.0", 11), 201, what=what + ": still accepts new work")

def t_export_import():
    plan, refusal = build_state()
    snap = snapshot()
    s, doc = call("GET", "/_test/export")
    eq(s, 200, "export status")
    for badraw, what in (('{"foo": 1}', "foreign object"), ("{}", "empty object"), ("[]", "list"), ('"x"', "string"), ("{bad", "malformed"), ("null", "null")):
        st(call("POST", "/_test/import", raw=badraw), 422, "validation_failed", "import " + what)
    if isinstance(doc, dict):
        st(call("POST", "/_test/import", body=dict(doc, _foreign_extra=1)), 422, "validation_failed", "import of the export with a field the service did not write")
    eq(snapshot(), snap, "refused imports change nothing")
    reset(); st(release("other", "1.0.0", 50), 201)
    st(call("POST", "/_test/import", body=doc), 204, what="import")
    eq(call("GET", "/_test/export")[1], doc, "export after import equals the imported document")
    verify_state(snap, plan, refusal, "after import")
    st(call("GET", "/health"), 200)

def restart():
    cmd = os.environ["RESTART_CMD"]
    subprocess.run(cmd, shell=True, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    t0 = time.time()
    while time.time() - t0 < 60:
        try:
            if call("GET", "/health", timeout=2)[0] == 200:
                return time.time() - t0
        except Exception:
            pass
        time.sleep(0.1)
    raise Fail("not healthy within 60 s of a restart")

def t_restart():
    if not os.environ.get("RESTART_CMD"):
        print("   (skipped: RESTART_CMD not set)"); return
    plan, refusal = build_state()
    # the kill comes straight after a reply
    last = st(release("libz", "6.0.0", 11, key="last-before-kill"), 201)
    snap = snapshot()
    up = restart()
    print("   healthy %.2f s after kill+start" % up)
    eq(st(release("libz", "6.0.0", 11, key="last-before-kill"), 201), last, "the response sent just before the kill is still true")
    st(release("libz", "6.0.0", 11), 409, "already_released", "release sent just before the kill survived")
    verify_state(snap, plan, refusal, "after kill -9 + start")
    snap2 = snapshot(); restart()
    eq(snapshot(), snap2, "second restart")
    # restart after an import
    s, doc = call("GET", "/_test/export"); reset(); st(call("POST", "/_test/import", body=doc), 204); restart()
    eq(snapshot(), snap2, "restart after reset+import keeps the imported state")
    reset(); restart()
    eq(st(call("GET", "/summary", OPS), 200)["day"], 0, "restart after reset keeps the reset state")
    st(call("GET", "/deployments/d1", T1), 200, what="reset tokens after restart")

def t_volume():
    if not os.environ.get("VOLUME"):
        print("   (skipped: VOLUME not set)"); return
    import random
    r = random.Random(7)
    teams = [{"team_id": "team%02d" % i, "token": "vt%02d" % i} for i in range(20)]
    deps = [{"deployment_id": "dep%03d" % i, "team_id": "team%02d" % (i % 20), "criticality": 1 + i % 5, "windows": sorted(r.sample(range(7), 2))} for i in range(300)]
    t0 = time.time(); reset({"teams": teams, "deployments": deps, "feed_token": FEED, "scanner_token": SCAN, "ops_token": OPS})
    times = {"reset": time.time() - t0}
    def timed(kind, resp_fn):
        t = time.time(); x = resp_fn(); times[kind] = max(times.get(kind, 0), time.time() - t); return x
    vers = ["%d.%d.0" % (a, b) for a in range(1, 4) for b in range(10)]
    for p in range(100):
        for v in vers:
            timed("release", lambda: st(release("pkg%02d" % p, v, 0), 201))
    for a in range(600):
        lo = r.randrange(0, 20); hi = r.randrange(lo + 1, 31)
        rg = [(vers[lo], vers[hi] if hi < 30 else None)]
        timed("advisory", lambda: st(advisory("ADV%03d" % a, "pkg%02d" % (a % 100), rg, r.randrange(0, 101), 1), 201))
    for i in range(300):
        pk = [("pkg%02d" % p, vers[r.randrange(0, 25)]) for p in r.sample(range(100), 30)]
        timed("scan", lambda: st(scan("dep%03d" % i, 2, pk), 200))
    for a in range(0, 600, 7):
        timed("exploited", lambda: st(call("POST", "/advisories/ADV%03d/exploited" % a, FEED, {"day": 3}), 200))
    s = timed("summary", lambda: st(call("GET", "/summary", OPS), 200))
    print("   open exposures at volume: %d" % s["open_exposures"])
    timed("exposures500", lambda: exposures(q="?limit=500"))
    for d in range(3, 180):
        timed("plan", lambda: st(call("POST", "/plans", OPS, {"day": d, "slots": 1000 if d % 30 == 0 else 20}), 201))
        if d % 20 == 0:
            i = d % 300
            timed("scan", lambda: st(scan("dep%03d" % i, d, [("pkg%02d" % p, vers[29]) for p in range(30)]), 200))
            timed("change", lambda: st(call("POST", "/deployments/dep%03d/changes" % i, OPS, {"day": d, "criticality": 5}), 200))
            timed("summary", lambda: st(call("GET", "/summary", OPS), 200))
    doc = timed("export", lambda: call("GET", "/_test/export"))[1]
    snap = call("GET", "/summary", OPS)
    t0 = time.time(); st(call("POST", "/_test/import", body=doc, timeout=30), 204, what="import at volume"); times["import"] = time.time() - t0
    eq(call("GET", "/summary", OPS), snap, "summary after import at volume")
    if os.environ.get("RESTART_CMD"):
        times["restart_to_healthy"] = restart()
        eq(call("GET", "/summary", OPS), snap, "summary after restart at volume")
    print("   worst seconds: " + ", ".join("%s=%.3f" % kv for kv in sorted(times.items())))
    over = {k: v for k, v in times.items() if v > (10 if k in ("reset", "import") else 60 if k == "restart_to_healthy" else 1)}
    if over: raise Fail("over the section-2 time limit: %r" % over)

CASES = [t_health, t_reset_validation, t_reset_clears, t_auth_and_order, t_days, t_versions_and_names, t_advisories, t_scans,
         t_exposure_lifecycle, t_weights_summary, t_exposures_listing, t_plans, t_tokens, t_idempotency, t_concurrency,
         t_export_import, t_restart, t_volume]

def main():
    flt = sys.argv[1] if len(sys.argv) > 1 else ""
    failed = 0
    for c in CASES:
        if flt not in c.__name__: continue
        try:
            c(); print("PASS " + c.__name__)
        except Fail as e:
            failed += 1; print("FAIL %s: %s" % (c.__name__, e))
        except Exception as e:
            failed += 1; print("ERROR %s: %s: %s" % (c.__name__, type(e).__name__, e))
    if SLOW:
        failed += 1; print("FAIL timing: requests over the section-2 limit: %r" % sorted(SLOW, reverse=True)[:10])
    print("%s (%d failing)" % ("ACCEPTANCE FAILED" if failed else "ACCEPTANCE PASSED", failed))
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
