# Stage 1 — hand-worked examples

Worked by hand from `spec/stage-1.md` and rulings R1–R6. Each example continues from the
state the previous one left. Tokens: ops `ops`, feed `feed`, scanner `scan`, team t1 `team-1`,
team t2 `team-2`. Every POST except reset carries a fresh `Idempotency-Key` unless shown.
Error bodies are `{"error": {"code": ..., "message": ...}}`; only the code is shown.

## E1 — reset, releases, advisory, scan → an exposure opens (§4, §6, §7, §9)

```
POST /_test/reset
{"teams": [{"team_id": "t1", "token": "team-1"}, {"team_id": "t2", "token": "team-2"}],
 "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
                 {"deployment_id": "d2", "team_id": "t2", "criticality": 1, "windows": [5]}],
 "feed_token": "feed", "scanner_token": "scan", "ops_token": "ops"}
→ 204

POST /releases  feed  {"package": "libz", "version": "1.0.0", "day": 0}
→ 201 {"release": {"package": "libz", "version": "1.0.0", "day": 0}}
POST /releases  feed  {"package": "libz", "version": "1.2.0", "day": 0}   → 201
POST /releases  feed  {"package": "libz", "version": "1.3.0", "day": 0}   → 201

POST /advisories  feed
{"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
 "severity": 75, "likelihood": 120, "day": 3}
→ 201 {"advisory": {"advisory_id": "A1", "package": "libz",
       "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}], "severity": 75,
       "likelihood": 120, "published_day": 3, "exploited_day": null}}

POST /deployments/d1/scans  scan  {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]}
→ 200 {"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3],
       "packages": [{"package": "libz", "version": "1.0.0"}], "last_scan_day": 4}}

GET /exposures  team-1
→ 200 {"exposures": [{"deployment_id": "d1", "advisory_id": "A1", "package": "libz",
        "version": "1.0.0", "opened_day": 4, "fix_by": 34, "exploited": false,
        "overdue": false}], "has_more": false}
```

Why: 1.0.0 ≥ introduced 1.0.0 and older than fixed 1.2.0, so rule 2 holds from the scan on
day 4 (the advisory on day 3 found d1 running nothing). Severity 75 is in 70–89 → fix_by = 4 + 30.

## E2 — check order (§4, §5, R5)

```
POST /plans  (no Authorization)  {"day": "x"}                  → 401 unauthenticated
POST /plans  feed                {"day": "x"}                  → 403 forbidden
POST /deployments/zz/changes  ops  {"day": "x"}                → 404 not_found   (path before body)
POST /deployments/d1/changes  ops  {"day": 5}                  → 422 validation_failed (needs criticality or windows)
GET  /deployments/d2  team-1                                   → 404 not_found   (another team's, not 403)
GET  /deployments/d1  scan                                     → 403 forbidden
GET  /nowhere  ops                                             → 404 not_found
```

## E3 — stale_time and replay of a refusal (§3, §12, R2, R4)

Highest accepted day is 4.

```
POST /releases  feed  Idempotency-Key: k-old  {"package": "libz", "version": "1.1.0", "day": 2}
→ 409 stale_time          (nothing released)
POST /releases  feed  Idempotency-Key: k-old  {"package": "libz", "version": "1.1.0", "day": 2}
→ 409 stale_time          (same key, same body: the recorded first response again)
POST /releases  feed  Idempotency-Key: k-old  {"package": "libz", "version": "1.1.0", "day": 9}
→ 409 idempotency_key_reuse   (same key, different body)
POST /releases  feed  Idempotency-Key: k-old  {"day": "bad"}
→ 422 validation_failed   (body is checked before the repeated key)
POST /releases  feed  (no Idempotency-Key)    {"package": "libz", "version": "1.1.0", "day": 4}
→ 422 validation_failed
POST /releases  feed  {"package": "libz", "version": "1.2.0", "day": 4}
→ 409 already_released    (equal day is not stale; state check last)
```

## E4 — plan follows rules 3 and 4 (§10, §11, §14)

```
POST /plans  ops  Idempotency-Key: p7  {"day": 7, "slots": 12}
→ 201 {"plan": {"day": 7, "slots": 12,
       "upgrades": [{"deployment_id": "d1", "package": "libz", "version": "1.2.0"}]}}
POST /plans  ops  Idempotency-Key: p7  {"day": 7, "slots": 12}   → 201, same body (replay)
POST /plans  ops  {"day": 7, "slots": 3}                         → 409 already_planned
POST /plans  ops  {"day": 8, "slots": 12}
→ 201 {"plan": {"day": 8, "slots": 12, "upgrades": []}}
```

Why: 7 mod 7 = 0 is in d1's windows [0, 3]. d1 runs libz 1.0.0; the released versions newer
than it are 1.2.0 and 1.3.0, and the oldest outside A1's range is 1.2.0. One exposure → one
upgrade, fewer than 12 slots is allowed by rule 4. Day 8: 8 mod 7 = 1 is not in [0, 3] and d2
runs nothing, so no upgrade is allowed. The plan changes nothing d1 runs (rule 1): the
exposure stays open until a scan says otherwise.

## E5 — summary and exploited (§7, §11)

```
GET /summary  ops
→ 200 {"day": 8, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 225}

POST /advisories/A1/exploited  feed  {"day": 9}
→ 200 {"advisory": {"advisory_id": "A1", "package": "libz",
       "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}], "severity": 75,
       "likelihood": 120, "published_day": 3, "exploited_day": 9}}
POST /advisories/A1/exploited  feed  {"day": 10}   → 409 already_exploited
POST /advisories/A9/exploited  feed  {"day": 10}   → 404 not_found

GET /summary  ops
→ 200 {"day": 9, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 2250}
```

Why: weight = criticality 3 × severity 75 = 225; once exploited_day 9 ≤ day 9, × 10 = 2250.
The refused day-10 call does not raise the highest day (R4: only 200/201 do).

## E6 — close, reopen as a new exposure, R1 (§9)

```
POST /deployments/d1/scans  scan  {"day": 10, "packages": [{"package": "libz", "version": "1.2.0"}]}
→ 200 ...
GET /exposures  ops   → 200 {"exposures": [], "has_more": false}

POST /deployments/d1/scans  scan  {"day": 11, "packages": [{"package": "libz", "version": "1.0.0"}]}
GET /exposures  ops
→ 200 {"exposures": [{"deployment_id": "d1", "advisory_id": "A1", "package": "libz",
        "version": "1.0.0", "opened_day": 11, "fix_by": 41, "exploited": true,
        "overdue": false}], "has_more": false}
```

1.2.0 is not older than fixed 1.2.0, so the exposure closes on day 10; on day 11 it is a new
exposure with a new fix_by. Under R1, a scan moving d1 from 1.0.0 to another version still
inside [1.0.0, 1.2.0) would keep opened_day 11 / fix_by 41 and only update `version`.

## E7 — tokens (§5, R3)

```
POST /tokens  ops  {"team_id": "t1", "token": "team-1b", "day": 12}
→ 200 {"token": {"team_id": "t1", "day": 12}}
GET /exposures  team-1    → 401 unauthenticated   (old token is now unknown)
GET /exposures  team-1b   → 200 (acts as t1)
POST /tokens  ops  {"team_id": "t2", "token": "team-1", "day": 12}   → 409 token_taken (held before)
POST /tokens  ops  {"team_id": "t2", "token": "ops", "day": 12}      → 409 token_taken
POST /tokens  ops  {"team_id": "t9", "token": "x9", "day": 12}       → 404 not_found
POST /tokens  ops  {"role": "feed", "team_id": "t1", "token": "x", "day": 12}  → 422
POST /tokens  ops  {"role": "ops", "token": "x", "day": 12}          → 422
POST /tokens  ops  {"team_id": "t9", "token": "x9", "day": 3}        → 409 stale_time (before the state check, R6)
```

## E8 — validation and paging (§3, §9)

```
POST /releases  feed  {"package": "libz", "version": "01.2.0", "day": 12}          → 422
POST /releases  feed  {"package": "libz", "version": "1.2.0", "day": 12, "x": 1}   → 422
POST /releases  feed  {"package": "libz", "version": "1.4.0", "day": true}         → 422
POST /advisories feed {..."ranges": [{"introduced": "1.2.0", "fixed": "1.2.0"}]...} → 422
POST /deployments/d1/scans scan {"day": 12, "packages": [{"package": "libz", "version": "1.0.0"},
                                                         {"package": "libz", "version": "1.3.0"}]} → 422
POST /deployments/d1/scans scan {"day": 12, "packages": [{"package": "libz", "version": "9.9.9"}]} → 409 unknown_release
GET /exposures?limit=0      ops → 422
GET /exposures?limit=501    ops → 422
GET /exposures?after=d1     ops → 422
GET /exposures?deployment_id=zz  ops → 404
GET /exposures?deployment_id=d2  team-1b → 404
GET /exposures?limit=1&after=d1/A1  ops → 200 {"exposures": [], "has_more": false}
```
