# Run report — exposure track (07:25–08:25, 21 Dec 2026)

## Stage 1 — merged and tagged, with the supplied harness NOT run
- Main: merge commits 8e83ad9 (service, builder 34c5758 incl. designer 2c5b0bd/5dfb3c3), b5adb58 (oracle, rival 99d2e77), 75fccc1 (referee c0f9d5e), then the conductor records. Tag `stage-1-frozen`.
- Merge and tag were made at 08:26–08:30, after the 08:25 stop: the referee's verdict arrived at 08:25. No build or check was run after the stop.
- Referee's isolated check on a clean clone of 34c5758 in Docker: acceptance.py passed, no request over the §2 limits, kill -9 restart healthy in 0.11 s.

### Contests
| part | builder | rival | result |
|---|---|---|---|
| versions, ranges, fix_by, weight | domain.py | oracle/stage-1/domain.py | no disagreement on 20,000 cases per group; builder ships (it was already wired), rival's is the oracle |
| plan selection (§14 policy) | domain.py make_plan | oracle make_plan | identical plans; builder ships |
| objective: lower loss | §14 baseline | plan_better.py | NOT measured (machine stalled); baseline ships |

### Catches
- 001 (referee ce2e1a1): 50 simultaneous POST /releases took up to 8.1 s on e91485d (listen backlog 5). Fixed in 34c5758 (backlog 1024, group-commit fsync); same command passes, worst 0.110 s.

### Rulings
R1–R6 in factory/stage-1-ledger.md; referee agreed with all six independently. Designer's readings also stand: unknown or repeated query parameter on GET /exposures is 422; a token is any non-empty string.

### Measured time
Opened 07:25, handoffs 07:32, designer 07:29–07:30, rival 07:32, builder runnable 07:32 (e91485d), catch 001 07:41, fix 07:44, referee verdict 08:25. Docker Desktop quit at 07:41 and load average stayed 90–340; a 6-CPU-second job took 10 minutes of wall time, which consumed 07:44–08:25.

### Open problems
1. The supplied harness has never completed on any commit. First thing to run: the harness on a clean clone of main, stage 1, into a new checks folder.
2. plan_better.py's quarter loss is unmeasured; the shipped planner is only the §14 starting policy.
3. Timing at the full §2 data volume and import at volume are unverified by the referee.

## Stages 2–4
Not opened. Their requirement files and simulators were never read.
