# Stage 1 ledger (opened 07:25, handoffs sent 07:32, base 9d43cfc)

Owners: B builder, D designer, R rival (oracle), F referee. Evidence filled at freeze.

| id | rule (quoted) | owner | evidence |
|---|---|---|---|
| S1-1 | "What a deployment runs is what its latest scan reported. Nothing else changes it." | B | |
| S1-2 | "A deployment is exposed to an advisory exactly while it runs the advisory's package at a version inside one of the advisory's ranges." | B/R contested | |
| S1-3 | "A plan upgrades only deployments whose windows include the plan's day, only packages the deployment runs, and only to a released version newer than the one it runs. It makes at most `slots` upgrades and at most one per deployment and package." | B/R contested | |
| S1-4 | "A plan makes fewer than `slots` upgrades only when no further upgrade allowed by 3 would close an open exposure." | B/R contested | |
| S1-5 | "An exposure's fix-by day is set when the exposure opens and never changes." | B | |
| S2-1 | "State survives a restart of the container, including one that gives the process no chance to shut down" | B | |
| S2-2 | Resource limits table (1 s per request, 10 s reset/import, 60 s start) | B, F measures | |
| S3-1 | "A request whose `day` is lower than the highest `day` the service has accepted is refused with `409 stale_time`, changing nothing." | B | |
| S3-2 | "Versions compare component by component, as numbers" / version syntax | B/R contested, D validate | |
| S3-3 | "A version `v` is inside it when `introduced` is null or `v` is at least `introduced`, and `fixed` is null or `v` is older than `fixed`." | B/R contested | |
| S3-4 | Names and id patterns | D | |
| S4-1 | "A request is checked in this order ... the token, what the caller may do, the ids in the path, the body, a repeated key (§12), `stale_time` (§3), then the state the request needs." | B | |
| S4-2 | "A request body, or an object inside it, with a field that is not named for it is `422 validation_failed`." | D | |
| S4-3 | "`POST /_test/reset` replaces all state ... returns `204`. An invalid body is `422`" | B, D | |
| S5-1 | 401 / 403 / "Another team's deployment is `404 not_found` to a team" | B | |
| S5-2 | POST /tokens, "A token that any caller holds or has held is `409 token_taken`." | B, D | |
| S6-1 | releases, `409 already_released` | B | |
| S7-1 | advisories, `409 already_exists`, `409 already_exploited`, GET advisory | B, D | |
| S8-1 | scans replace, `409 unknown_release`, packages in package order | B | |
| S8-2 | changes: "From the change's `day` on, the deployment has the new values" | B | |
| S9-1 | exposure open/close/reopen, fix_by bands, overdue | B/R contested | |
| S9-2 | GET /exposures order, limit, after, deployment_id | B, D | |
| S10-1 | plans, `409 already_planned`, slots 0..1000 | B | |
| S11-1 | weight formula; summary fields | B/R contested | |
| S11-2 | loss objective (lower is better than §14 policy) | R proposes, F measures | |
| S12-1 | Idempotency-Key: replay incl. refusals, `409 idempotency_key_reuse`, scoped to caller, before stale_time, after restart | B | |
| S13-1 | export/import, foreign document 422 | B | |
| S14-1 | starting policy = baseline make_plan | B | |

## Rulings
R1 same exposure survives a version change that stays inside the ranges ("closes on the day it stops holding").
R2 idempotency scope (caller, key); recorded from the repeated-key step on; same body = equal parsed JSON; bad key header = body-step 422.
R3 /tokens body: token, day, exactly one of role (feed|scanner) or team_id; unknown team 404 at state step; token_taken covers every token ever held.
R4 only requests with `day` face stale_time; equal day accepted.
R5 unknown route 404; known token, call not allowed 403.
R6 body-referenced state is checked at the state step, after stale_time.

## Evidence at freeze (referee verdict 08:25, on builder 34c5758, referee c0f9d5e)
- All rows except S2-2 and S11-2: referee `verify/stage-1/acceptance.py` PASSED on a clean clone of 34c5758 in Docker (`--cpus 2 --memory 3g`), including kill -9 and restart, export/import, 50-way races.
- Contested rows (S1-2, S1-3, S1-4, S3-2, S3-3, S9-1, S11-1, S14-1): `verify/stage-1/diff_domain.py --n 20000 --seed 1`, builder == rival == referee reference. Builder's domain.py ships; rival's is the oracle.
- S2-2: 50-in-flight burst under 1 s proven by catch 001 (failed e91485d, passes 34c5758, worst 0.110 s). Timing at the full §2 data volume NOT verified by the referee (builder's in-process numbers only).
- S11-2: plan_better obeys rules 3+4 on 20,000 cases but its loss was never measured. Ruling: not shipped; the §14 policy ships.
- Supplied harness: never produced a result (one run on e91485d aborted while building its runner image). OPEN.
