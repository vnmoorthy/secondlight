#!/bin/bash
# Starts the rival seat's harness with a clean home: no plugins, no saved memory, no global instructions.
# The provider key is read at launch and is never written anywhere.
export CODEX_HOME="$HOME/dark-factory/runtime/codex-home"
export RIVAL_PROVIDER_KEY="${FIREWORKS_API_KEY:?set your Fireworks key}"
exec "$HOME/.local/bin/codex" "$@"
