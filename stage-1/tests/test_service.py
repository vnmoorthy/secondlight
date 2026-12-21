"""Black-box tests from requirement sentences. Run: python3 stage-1/tests/test_service.py"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "server.py")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Service:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.port = free_port()
        self.proc = None

    def start(self):
        env = dict(os.environ, PORT=str(self.port), DATA_DIR=self.data_dir)
        self.proc = subprocess.Popen([sys.executable, APP], env=env)
        for _ in range(200):
            try:
                if self.call("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("service did not start")

    def kill(self):
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait()

    def call(self, method, path, body=None, token=None, key=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if token:
            req.add_header("Authorization", "Bearer " + token)
        if key:
            req.add_header("Idempotency-Key", key)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                txt = r.read()
                return r.status, (json.loads(txt) if txt else None)
        except urllib.error.HTTPError as e:
            txt = e.read()
            return e.code, (json.loads(txt) if txt else None)


WORLD = {
    "teams": [{"team_id": "t1", "token": "team-1"}, {"team_id": "t2", "token": "team-2"}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 5, "windows": [0]},
    ],
    "feed_token": "feed", "scanner_token": "scan", "ops_token": "ops",
}


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Service(self.tmp.name)
        self.s.start()
        self.assertEqual(self.s.call("POST", "/_test/reset", WORLD)[0], 204)
        self.n = 0

    def tearDown(self):
        self.s.kill()
        self.tmp.cleanup()

    def post(self, path, body, token, key=None):
        self.n += 1
        return self.s.call("POST", path, body, token, key or "k%d" % self.n)

    def seed(self):
        for v in ("1.0.0", "1.1.0", "1.2.0", "2.0.0"):
            self.assertEqual(self.post("/releases", {"package": "libz", "version": v, "day": 0}, "feed")[0], 201)
        self.assertEqual(self.post("/deployments/d1/scans", {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]}, "scan")[0], 200)
        self.assertEqual(self.post("/deployments/d2/scans", {"day": 1, "packages": [{"package": "libz", "version": "1.1.0"}]}, "scan")[0], 200)
        st, b = self.post("/advisories", {"advisory_id": "A1", "package": "libz",
                                          "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                                          "severity": 75, "likelihood": 120, "day": 3}, "feed")
        self.assertEqual(st, 201, b)

    def test_exposure_opens_on_publication_with_fix_by(self):
        self.seed()
        st, b = self.s.call("GET", "/exposures", token="ops")
        self.assertEqual(st, 200)
        self.assertEqual([(e["deployment_id"], e["opened_day"], e["fix_by"]) for e in b["exposures"]],
                         [("d1", 3, 33), ("d2", 3, 33)])
        # team sees only its own
        st, b = self.s.call("GET", "/exposures", token="team-1")
        self.assertEqual([e["deployment_id"] for e in b["exposures"]], ["d1"])
        self.assertEqual(self.s.call("GET", "/exposures?deployment_id=d2", token="team-1")[0], 404)
        self.assertEqual(self.s.call("GET", "/deployments/d2", token="team-1")[0], 404)

    def test_scan_within_range_keeps_exposure_and_out_of_range_closes(self):
        self.seed()
        self.post("/deployments/d1/scans", {"day": 5, "packages": [{"package": "libz", "version": "1.1.0"}]}, "scan")
        e = self.s.call("GET", "/exposures?deployment_id=d1", token="ops")[1]["exposures"]
        self.assertEqual((e[0]["opened_day"], e[0]["version"]), (3, "1.1.0"))
        self.post("/deployments/d1/scans", {"day": 6, "packages": [{"package": "libz", "version": "1.2.0"}]}, "scan")
        self.assertEqual(self.s.call("GET", "/exposures?deployment_id=d1", token="ops")[1]["exposures"], [])
        self.post("/deployments/d1/scans", {"day": 8, "packages": [{"package": "libz", "version": "1.0.0"}]}, "scan")
        e = self.s.call("GET", "/exposures?deployment_id=d1", token="ops")[1]["exposures"]
        self.assertEqual((e[0]["opened_day"], e[0]["fix_by"]), (8, 38))

    def test_check_order_and_stale_time(self):
        self.assertEqual(self.post("/releases", {"package": "libz", "version": "1.0.0", "day": 0}, "nope")[0], 401)
        self.assertEqual(self.post("/releases", {"package": "libz", "version": "1.0.0", "day": 0}, "ops")[0], 403)
        self.assertEqual(self.post("/releases", {"package": "libz", "version": "01.0.0", "day": 0}, "feed")[0], 422)
        self.assertEqual(self.post("/releases", {"package": "libz", "version": "1.0.0", "day": 5}, "feed")[0], 201)
        st, b = self.post("/releases", {"package": "libz", "version": "1.1.0", "day": 4}, "feed")
        self.assertEqual((st, b["error"]["code"]), (409, "stale_time"))
        self.assertEqual(self.post("/releases", {"package": "libz", "version": "1.1.0", "day": 5}, "feed")[0], 201)

    def test_idempotency_repeat_reuse_and_restart(self):
        body = {"package": "libz", "version": "1.0.0", "day": 2}
        first = self.post("/releases", body, "feed", key="K")
        self.assertEqual(first[0], 201)
        self.assertEqual(self.post("/releases", body, "feed", key="K"), first)
        self.assertEqual(self.post("/releases", dict(body, version="1.0.1"), "feed", key="K")[1]["error"]["code"], "idempotency_key_reuse")
        # refusal is recorded too
        ref = self.post("/releases", body, "feed", key="K2")
        self.assertEqual(ref[1]["error"]["code"], "already_released")
        self.post("/releases", {"package": "libz", "version": "3.0.0", "day": 9}, "feed")
        self.assertEqual(self.post("/releases", body, "feed", key="K"), first)  # before stale_time
        self.s.kill()
        self.s.start()
        self.assertEqual(self.post("/releases", body, "feed", key="K"), first)
        self.assertEqual(self.post("/releases", body, "feed", key="K2"), ref)
        self.assertEqual(self.s.call("GET", "/summary", token="ops")[1]["day"], 9)

    def test_fifty_requests_in_flight_all_answered(self):
        # §2: "Concurrent requests | up to 50 in flight" (catch 001: listen backlog)
        import threading
        out = []

        def one(i):
            try:
                out.append(self.s.call("POST", "/releases", {"package": "b", "version": "1.0.%d" % i, "day": 0},
                                       "feed", "burst%d" % i)[0])
            except OSError as e:
                out.append(repr(e))
        th = [threading.Thread(target=one, args=(i,)) for i in range(50)]
        for t in th:
            t.start()
        for t in th:
            t.join()
        self.assertEqual(out, [201] * 50)

    def test_tokens(self):
        st, b = self.post("/tokens", {"team_id": "t1", "token": "new-1", "day": 1}, "ops")
        self.assertEqual((st, b), (200, {"token": {"team_id": "t1", "day": 1}}))
        self.assertEqual(self.s.call("GET", "/deployments/d1", token="team-1")[0], 401)
        self.assertEqual(self.s.call("GET", "/deployments/d1", token="new-1")[0], 200)
        self.assertEqual(self.post("/tokens", {"role": "feed", "token": "team-1", "day": 1}, "ops")[1]["error"]["code"], "token_taken")
        self.assertEqual(self.post("/tokens", {"team_id": "zz", "token": "x", "day": 1}, "ops")[0], 404)

    def test_plan_and_already_planned(self):
        self.seed()
        st, b = self.post("/plans", {"day": 7, "slots": 5}, "ops")
        self.assertEqual(st, 201, b)
        # day 7 mod 7 = 0: both in windows. d2 weight 5*75 first.
        self.assertEqual(b["plan"]["upgrades"], [
            {"deployment_id": "d2", "package": "libz", "version": "1.2.0"},
            {"deployment_id": "d1", "package": "libz", "version": "1.2.0"}])
        self.assertEqual(self.post("/plans", {"day": 7, "slots": 5}, "ops")[1]["error"]["code"], "already_planned")
        st, b = self.post("/plans", {"day": 8, "slots": 5}, "ops")
        self.assertEqual(b["plan"]["upgrades"], [])

    def test_summary_and_export_import(self):
        self.seed()
        self.post("/advisories/A1/exploited", {"day": 40}, "feed")
        s = self.s.call("GET", "/summary", token="ops")[1]
        self.assertEqual(s, {"day": 40, "open_exposures": 2, "overdue": 2, "exploited_open": 2,
                             "risk": (3 + 5) * 75 * 10 * 5})
        doc = self.s.call("GET", "/_test/export")[1]
        self.assertEqual(self.s.call("POST", "/_test/reset", WORLD)[0], 204)
        self.assertEqual(self.s.call("POST", "/_test/import", {"state": {}})[0], 422)
        tampered = json.loads(json.dumps(doc))
        tampered["state"]["highest_day"] = 1
        self.assertEqual(self.s.call("POST", "/_test/import", tampered)[0], 422)
        self.assertEqual(self.s.call("POST", "/_test/import", doc)[0], 204)
        self.assertEqual(self.s.call("GET", "/summary", token="ops")[1], s)
        self.s.kill()
        self.s.start()
        self.assertEqual(self.s.call("GET", "/summary", token="ops")[1], s)


if __name__ == "__main__":
    unittest.main()
