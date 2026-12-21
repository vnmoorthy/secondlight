# The Loser Becomes Oracle factory

Five coding agents in one BAND Desktop room turn a written specification into a running service. Two of
them, on **different model families**, solve the riskiest part separately. The better version ships. The
other is kept as an independent checker, the *oracle*, for as long as the product grows.

## Why it works this way

- **Copies of one model share blind spots.** If five copies misread a sentence, all five approve the bug.
  The builder runs on Claude and the rival on GLM-5.3, an open-weight model, so a shared misreading is less likely.
- **Losing work is usually thrown away.** A second implementation that already agrees with the
  specification is the most useful test you can own, so the factory keeps it.
- **"Looks wrong" is not a review.** A rejection counts only with a command that fails, the expected and
  observed results, and the sentence it breaks. The fix is accepted when that same command passes.

## Seats

| Seat | Harness | Model | Effort | Owns | Never does |
|---|---|---|---|---|---|
| conductor | Claude Code | `claude-fable-5-2` | medium | plan, rulings, contests, merges, freezes | writes product code or tests |
| builder | Claude Code | `claude-opus-5-5` | high | the core, and its version of each contested part | reads the rival's version before the comparison |
| rival | Codex | `accounts/fireworks/models/glm-5p3` (open weights, hosted by Fireworks) | high | the second version, the oracle, attacks on the shipped strategy | reads the builder's version before the comparison |
| designer | Claude Code | `claude-opus-5-5` | medium | the interface, validation and screens | puts rules in the interface layer |
| referee | Claude Code | `claude-fable-5-2` | medium | the comparison, the verdict, the machine lock, the final check | fixes code |

Their complete standing instructions are in [`mandates/`](mandates/). They name no task, so they work on another project unchanged.

## Stand it up

You need BAND Desktop, Claude Code, Codex, a Fireworks key, Docker, Git and Python 3.12.

1. Create an empty Git repository, copy in `mandates/` and commit it. Add one worktree and Git identity per seat.
2. Turn off memory plugins in each seat folder, so nothing from earlier work enters the run.
3. Create the seats with [`setup/create-seats.sh`](setup/create-seats.sh). The rival starts through
   [`setup/rival-codex.example.sh`](setup/rival-codex.example.sh), which gives Codex a clean home and reads the key at launch.
   Its sandbox may write only to its own worktree and the repository's `.git`.
4. In a throwaway room, ask every seat to reply by full handle with its model, folder and Git identity.
5. Open a fresh room, add the seats and send one message in the form of [`setup/dispatch.md`](setup/dispatch.md). Then leave it alone.

## How one stage flows

1. The conductor opens that stage's specification only, writes a short ledger and pastes the full text into the handoffs.
2. Builder and rival write the contested part separately. Designer and referee start at the same time.
3. The referee runs both versions on generated cases and shrinks each difference. The quoted sentence decides.
4. The winner ships and the loser becomes the oracle.
5. The referee checks a clean clone in the event's isolated mode. The conductor freezes, tags and only then opens the next stage.

## Measured time and cost

| | |
|---|---|
| Dispatch to final report | 62 min (07:25 to 08:27), about 27 of them asleep |
| Human messages in the room | 1 |
| Commits by seat, without merges | builder 3, referee 3, designer 2, conductor 2, rival 1 |
| Claude tokens | in [`usage.json`](usage.json), measured by the event harness |
| Rival tokens (GLM-5.3 through Codex, from its session log) | 3,743,740 input, of which 3,699,204 cached; 28,813 output |
| Money | not measured. Claude seats ran on a subscription and the rival on a prepaid Fireworks account |

The harness does not count the rival because its Codex sessions live in a separate folder.

The first four merge commits carry the author name `AmperesAI`. That was the laptop's default Git identity, and the conductor
made those merges. We set its own identity afterwards and left the history as it was.

## How it catches bad work: catch 001

The referee ran 17 functional cases against commit `e91485d`. All passed. It then sent 50 requests at once, the most the
specification allows, and rejected the build.

| | Bad commit `e91485d` | Fixed commit `34c5758` |
|---|---|---|
| Slowest of 50 simultaneous requests | 9.29 s | 0.110 s |
| Limit in the specification | 1 s | 1 s |
| Result of the same command | FAIL | PASS |

The rejection named the likely cause: Python's standard server queues five waiting connections by default. The builder raised
the queue and moved the disk flush outside the lock. The referee then ran the **same command** again and it passed. The
command is [`catches/001_burst_50_over_1s.py`](catches/001_burst_50_over_1s.py). Part of the 9.29 s may be due to load on
the laptop, which was heavy during the run, so read the pair as fail and pass rather than as an exact speed-up.

The agents never got a finished run of the official harness: the laptop slept during their only attempt, and
[`factory/run-report.md`](factory/run-report.md) says so. After they stopped, we ran it on a clean clone in isolated mode, and
it reported `claimed stage: 1` ([report](docs/evidence/stage-1-harness.json)).

## What the contest showed

The contested part of stage 1 was the calculation of versions, exposures and daily plans. The builder (Claude) and the rival
(GLM-5.3) wrote it separately. The referee compared both with its own reference on **20,000 generated cases per group and
found no disagreement**. So in this stage the contest confirmed the logic and did not find a bug. The bug came from the
referee's load attack. The rival's version is kept in [`oracle/`](oracle/) to check later stages.

## What went wrong

- **The laptop slept for about 27 minutes** (07:53 to 08:19), when its lid was closed on a low battery. The agents resumed on
  their own. That pause is inside the room's delivery time.
- **The machine was overloaded.** 8 GB of memory was shared with other work. An official check that was running when the
  laptop slept never finished and had to be repeated.
- **Too little time.** The run started 95 minutes before the deadline, so stages 3 and 4 were never opened.
- **Stage 2 was stopped, not shipped.** At 08:38 we dispatched it in a second room with a 15-minute limit. The band built a
  dashboard page, the version rules (by the open-weight rival) and two new endpoints, but they were not fully connected. The
  conductor closed it as "not finished, not frozen" at 08:45. That room and code are not part of this entry.
- **Leftover sessions.** The practice room's idle agent sessions held memory until they were stopped at 08:25, outside the room.

## Reused and disclosed

- The mandates build on rules from our own earlier entry, [spec-to-proof-factory](https://github.com/vnmoorthy/spec-to-proof-factory).
- Claude helped write the mandates, set up the seats, sent the dispatch through the team's BAND account on the entrant's
  instruction, and prepared the README, this file, the site, the slides, the video and `demo/`. It wrote nothing in `stage-1/`,
  `oracle/`, `verify/`, `catches/` or `factory/`.
- One practice message was sent in a separate throwaway room to confirm that every seat could answer.
