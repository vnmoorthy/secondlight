#!/usr/bin/env python3
"""CATCH 001 - 50 requests in flight: some take 3-9 s, limit is 1 s.

Bad commit: e91485d (seat/builder), image built from stage-1/Dockerfile, run with
  docker run -d --cpus 2 --memory 3g -p 18181:18181 -e PORT=18181 IMAGE
Command:  BASE_URL=http://127.0.0.1:18181 python3 catches/001_burst_50_over_1s.py
Expected: every one of 50 simultaneous POST /releases (each on its own new connection) answers in <= 1 s,
          in each of 5 rounds. Exit 0.
Observed on e91485d: sequential median 0.008 s, but burst max 3.25 s, 3.28 s, 9.29 s (statuses all 201). Exit 1.
          The step pattern (about 1 s / 3 s / 9 s while the median stays under 0.5 s) points at connections waiting
          to be accepted, not at request work: server.py never sets the listen queue size, and the standard
          library default is 5.
Requirement (stage-1.md section 2, quoted): "Concurrent requests | up to 50 in flight" and
          "Per-request timeout | 1 s (10 s for `POST /_test/reset` and `POST /_test/import`)".
Cost if shipped: any burst at the stated maximum times out for a large share of callers; a timed-out
          request counts as a failed operation and its retry lands late, so a quarter can be lost on timing alone.
"""
import http.client, json, os, sys, threading, time, urllib.parse, uuid
U = urllib.parse.urlparse(os.environ.get("BASE_URL", "http://127.0.0.1:8080"))
def post(path, body, token=None):
    h = {"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex}
    if token: h["Authorization"] = "Bearer " + token
    c = http.client.HTTPConnection(U.hostname, U.port, timeout=30)
    t = time.time(); c.request("POST", path, json.dumps(body).encode(), h); r = c.getresponse(); r.read(); c.close()
    return time.time() - t, r.status
s = post("/_test/reset", {"teams": [{"team_id": "t1", "token": "c1-team"}], "deployments": [],
                          "feed_token": "c1-feed", "scanner_token": "c1-scan", "ops_token": "c1-ops"})[1]
assert s == 204, s
worst = 0.0
for rnd in range(5):
    out = []
    th = [threading.Thread(target=lambda i=i: out.append(post("/releases", {"package": "b%d" % rnd, "version": "1.0.%d" % i, "day": 0}, "c1-feed"))) for i in range(50)]
    [t.start() for t in th]; [t.join() for t in th]
    d = sorted(x[0] for x in out); worst = max(worst, d[-1])
    print("round %d: median %.3f s  max %.3f s  over 1 s: %d of 50  statuses %s" % (rnd, d[25], d[-1], sum(x > 1 for x in d), sorted({x[1] for x in out})))
print("worst %.3f s -> %s" % (worst, "PASS" if worst <= 1.0 else "FAIL (limit 1 s)"))
sys.exit(0 if worst <= 1.0 else 1)
