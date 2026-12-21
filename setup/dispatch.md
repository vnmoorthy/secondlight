You lead this band. Build the service described by the specifications below, one stage at a time, with no further human input.

Seats and full handles: @starlabsai/conductor (you), @starlabsai/builder, @starlabsai/rival, @starlabsai/designer, @starlabsai/referee. All five are in this room.

Workspace: /Users/moorthy/dark-factory
Track: exposure
Result repository: /Users/moorthy/dark-factory/band-work/result (branch main, yours to merge). It holds only mandates/ now.
Seat worktrees: /Users/moorthy/dark-factory/band-work/seats/SEAT, each on branch seat/SEAT.
Stage folders: stage-1/, stage-2/, stage-3/, stage-4/. Each is a complete service with its own Dockerfile, RUN.md and source. Records go in factory/, catches in catches/, oracles in oracle/, worked examples and acceptance cases in verify/.

Specifications: /Users/moorthy/dark-factory/starfield-buildathon-2026/challenges/exposure/spec/stage-1.md to stage-4.md. Open each one only when its stage starts.
Simulator for a stage: /Users/moorthy/dark-factory/starfield-buildathon-2026/challenges/exposure/test/world_N.py, open only when stage N starts.

Harness, run from /Users/moorthy/dark-factory/starfield-buildathon-2026:
/Users/moorthy/band-factory/sf-buildathon-2026/.venv/bin/python -m harness run --track exposure --repo CLONE --stage N --mode isolated --out /Users/moorthy/dark-factory/band-work/checks/NEW_NAME

Machine: 8 GB of memory, shared. One heavy job at a time.

Time limit: stop at 08:25 local time, checked with `date`. This is a short run, so parallel work matters more than ceremony. Keep the ledger brief. Paste the complete specification into handoffs. Freeze a stage as soon as it is right, and open the next only if it can be finished. A correct, frozen stage 1 matters more than a half-built stage 2.
