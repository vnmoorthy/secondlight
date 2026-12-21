"""Time single requests at the §2 data volume, in process (no HTTP), worst-case exposure count.

Run: python3 stage-1/tests/perf.py
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import server  # noqa: E402
from journal import Journal  # noqa: E402

TEAMS, DEPS, PKGS, RELS_PER_PKG, ADVS, PKGS_PER_DEP = 20, 300, 100, 30, 600, 30


class H(dict):
    def get(self, k, default=None):
        return dict.get(self, k, default)


def call(method, path, body=None, token=None, key=None):
    h = H()
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    raw = json.dumps(body).encode() if body is not None else b""
    t = time.perf_counter()
    st, b = server.handle(method, path, h, raw)
    return st, b, time.perf_counter() - t


def main():
    tmp = tempfile.mkdtemp()
    server.JOURNAL = Journal(os.path.join(tmp, "j.jsonl"))
    server.JOURNAL.restart({"t": "reset", "body": {"teams": [], "deployments": [], "feed_token": None, "scanner_token": None, "ops_token": None}})
    world = {
        "teams": [{"team_id": "t%02d" % i, "token": "tok-t%d" % i} for i in range(TEAMS)],
        "deployments": [{"deployment_id": "d%03d" % i, "team_id": "t%02d" % (i % TEAMS),
                         "criticality": 1 + i % 5, "windows": [i % 7, (i + 3) % 7]} for i in range(DEPS)],
        "feed_token": "feed", "scanner_token": "scan", "ops_token": "ops",
    }
    st, _, dt = call("POST", "/_test/reset", world)
    print("reset", st, "%.3fs" % dt)
    n = 0
    for p in range(PKGS):
        for r in range(RELS_PER_PKG):
            n += 1
            call("POST", "/releases", {"package": "p%03d" % p, "version": "1.%d.0" % r, "day": 0}, "feed", "r%d" % n)
    # every deployment runs 30 packages at 1.0.0: inside every advisory range
    worst_scan = 0
    for i in range(DEPS):
        pk = [{"package": "p%03d" % ((i + j) % PKGS), "version": "1.0.0"} for j in range(PKGS_PER_DEP)]
        st, _, dt = call("POST", "/deployments/d%03d/scans" % i, {"day": 1, "packages": pk}, "scan", "s%d" % i)
        worst_scan = max(worst_scan, dt)
    worst_adv = 0
    for a in range(ADVS):
        body = {"advisory_id": "A%03d" % a, "package": "p%03d" % (a % PKGS),
                "ranges": [{"introduced": None, "fixed": "1.%d.0" % (1 + a % 25)}],
                "severity": (a * 37) % 101, "likelihood": 5, "day": 2}
        st, _, dt = call("POST", "/advisories", body, "feed", "a%d" % a)
        worst_adv = max(worst_adv, dt)
    print("worst advisory publish %.4fs" % worst_adv)
    st, s, dt = call("GET", "/summary", token="ops")
    print("summary", s, "%.4fs" % dt)
    # rescans after advisories (each scan touches 30 pkgs x 6 advisories)
    worst_scan = 0
    for i in range(DEPS):
        pk = [{"package": "p%03d" % ((i + j) % PKGS), "version": "1.%d.0" % (i % 3)} for j in range(PKGS_PER_DEP)]
        st, _, dt = call("POST", "/deployments/d%03d/scans" % i, {"day": 3, "packages": pk}, "scan", "s2-%d" % i)
        worst_scan = max(worst_scan, dt)
    print("worst rescan %.4fs" % worst_scan)
    st, s, dt = call("GET", "/summary", token="ops")
    print("summary", s, "%.4fs" % dt)
    st, b, dt = call("GET", "/exposures?limit=500&after=d150/A300", token="ops")
    print("exposures page", st, len(b["exposures"]), "%.4fs" % dt)
    st, b, dt = call("POST", "/plans", {"day": 7, "slots": 1000}, "ops", "plan7")
    print("plan slots=1000", st, len(b["plan"]["upgrades"]), "%.4fs" % dt)
    st, doc, dt = call("GET", "/_test/export")
    size = len(json.dumps(doc))
    print("export %.4fs %d bytes" % (dt, size))
    st, _, dt = call("POST", "/_test/import", doc)
    print("import", st, "%.4fs" % dt)
    t = time.perf_counter()
    server.replay(server.JOURNAL.load())
    print("replay of journal %.4fs" % (time.perf_counter() - t))


if __name__ == "__main__":
    main()
