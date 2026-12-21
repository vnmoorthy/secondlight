<p align="center"><img src="docs/hero.png" alt="Secondlight: two beams of light, one for each AI model family, converging into one" width="100%"></p>

<p align="center"><strong>Five AI agents took a written spec to a running service with one human message.</strong><br>
<a href="https://vnmoorthy.github.io/secondlight/">Website</a> &nbsp; <a href="#run-it">Run it</a> &nbsp; <a href="FACTORY.md">How the factory works</a> &nbsp; <a href="presentation/secondlight.pdf">Slides</a> &nbsp; <a href="room.json">Room log</a></p>

Ask an AI to check its own work and it agrees with itself: copies of one model share blind spots. **Secondlight** gives the
riskiest part of a build to two agents on different model families, unseen by each other. A referee compares them, and the
specification settles every difference. The better version ships. **The other becomes its permanent checker.**

![The two answers part, then the specification brings them together](docs/beams.gif)

*An illustration of the idea. The real evidence is in [`room.json`](room.json), [`catches/`](catches/) and [`oracle/`](oracle/).*

## What came out

Secondlight is the factory. **Exposure** is the service it built, stage 1 of 4: it tracks which software an organization runs, which published advisories it is exposed
to, and what to upgrade each day. BAND is the shared room where the agents work, and the harness is the event's test runner.

| Evidence | Result |
|---|---|
| Official harness, isolated mode, clean clone. We ran it after the agents stopped, because it never finished during their run ([report](docs/evidence/stage-1-harness.json)) | `claimed stage: 1` on the shipped checks, a small part of the full suite |
| Builder (Claude) against rival (GLM-5.3) and the referee's reference | no disagreement on 20,000 generated cases per group |
| Referee's acceptance cases on the final service commit | all passed, including restart after a kill |
| Bug caught before release | 50 requests at once took up to 9.29 s against a 1 s limit; 0.110 s after the fix |
| Human messages in the room | 1 |

![The referee rejects a build in the BAND room and the builder answers with the cause and a fix](docs/room-reject-fix.jpg)

## Run it

You need Docker and Python 3.

```sh
git clone https://github.com/vnmoorthy/secondlight && cd secondlight
docker build -t secondlight stage-1
docker run -d --name secondlight -p 8080:8080 -e PORT=8080 secondlight
python3 demo/demo.py --plain --container secondlight
```

The `--plain` flag is for `stage-1`, which has no dashboard. The demo walks through a company with six systems. Three advisories arrive, attackers start using one, and the service picks
three upgrades that take the risk from 12,150 to 1,650. It then repeats a request, checks access between teams, and kills the
container to show that nothing is lost.

Repeat the check that the first build failed. The shipped build should pass: `BASE_URL=http://localhost:8080 python3 catches/001_burst_50_over_1s.py`

## How it works

```mermaid
flowchart LR
  H([One human message]) --> C[conductor<br/>Claude Fable 5.2]
  C -->|full spec| B[builder<br/>Claude Opus 5.5]
  C -->|full spec| R[rival<br/>GLM-5.3, open weights]
  C -->|full spec| D[designer<br/>Claude Opus 5.5]
  C -->|full spec| F[referee<br/>Claude Fable 5.2]
  B -->|version A| X{Do they agree on<br/>generated cases?}
  R -->|version B| X
  F -.runs.-> X
  X -->|no| S[The quoted sentence decides.<br/>Saved as a runnable catch]
  S --> B
  S --> R
  X -->|yes| W[Better version ships]
  X -->|yes| O[Other becomes the oracle]
  D --> W
  O -.checks every later version.-> W
  W --> I[Isolated check on a clean clone]
  I -->|freeze and tag| N[Next stage]
  N -.-> C
```

**Inside the service.** One Python process with no third-party packages. `server.py` handles HTTP, `validate.py` checks every
request, `store.py` applies changes in order, `domain.py` holds the pure rules for versions, exposures and plans, and
`journal.py` writes each accepted request to disk before the reply goes out.

```mermaid
flowchart LR
  A[Feed, scanner, teams, operations] -->|HTTP| S[server.py] --> V[validate.py] --> T[store.py]
  T --> D[domain.py<br/>pure rules] --> T
  T --> J[(journal.py<br/>flushed before the reply)]
  J -.replayed after a crash.-> T
```

## What it doesn't do yet

- **Stage 1 only.** We gave the band stage 2, with its dashboard, in a second room and a 15-minute limit. It did not finish, and the conductor refused to freeze it, so it is not here. There is no user interface yet.
- **The daily plan is the specification's starting policy.** The rival wrote an alternative, but its effect was never measured, so it did not ship.
- **The contest has not yet caught a disagreement.** It confirmed the logic in this stage. The bug came from the referee's load attack.
- **The run was short and interrupted.** The laptop slept for about 27 of its 62 minutes. [FACTORY.md](FACTORY.md) has the details.

## Repository

| Path | What it is | Written by |
|---|---|---|
| `stage-N/` | A complete service for each finished stage | the agents |
| `oracle/`, `verify/`, `catches/`, `factory/` | The independent version, acceptance cases, rejected work, ledger and rulings | the agents |
| `room.json`, `usage.json` | The full room log and measured tokens | BAND and the event harness |
| `mandates/`, `setup/` | Standing instructions and seat setup | us, before the run |
| `demo/`, `docs/`, `presentation/`, README, FACTORY | Demo driver, site, slides and docs | us with Claude, after the run |

Built for the [Dark Factory Hackathon](https://starfieldlabs.ai/ai-hackathons/dark-factory-hackathon) by Starfield Labs and [BAND](https://www.band.ai/), Exposure track. [MIT](LICENSE).
