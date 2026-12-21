#!/bin/bash
# Creates the five Band Desktop seats. Usage: create-seats.sh <workspace>   (worktrees must exist)
set -u
W="${1:?workspace path}"; M="$W/result/mandates"; HERE="$(cd "$(dirname "$0")" && pwd)"
RIVAL_CMD="${RIVAL_CMD:-$HERE/../runtime/rival-codex.sh}"
mk() { local s=$1; shift
  timeout 55 band agent create --name "$s" --handle "$s" --description "Dark factory seat: $s" \
    --cwd "$W/seats/$s" --spawn-cwd "$W/seats/$s" --instructions-file "$M/$s.md" "$@" 2>&1 | head -6 | cut -c1-260 | sed "s/^/[$s] /"; }
claude=(--transport claude-code-cli --runtime-auth subscription --runtime-effort high --claude-permission-mode auto --claude-context-mode local_config)
mk conductor "${claude[@]}" --runtime-model claude-fable-5-2
mk builder   "${claude[@]}" --runtime-model claude-opus-5-5
mk designer  "${claude[@]}" --runtime-model claude-opus-5-5
mk referee   "${claude[@]}" --runtime-model claude-fable-5-2
mk rival --transport codex-app-server --spawn-command "$RIVAL_CMD" --runtime-model accounts/fireworks/models/glm-5p3 \
  --runtime-effort high --runtime-sandbox workspace-write --runtime-approval never
