#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
for path in "${CODEX_HOME:-$HOME/.codex}/skills/rolecraft" "$HOME/.agents/skills/rolecraft" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/rolecraft"; do
  if [[ -L "$path" && "$(readlink "$path")" == "$root/skill" ]]; then
    rm -- "$path"
  fi
done
for name in ja visaly; do
  wrapper="${JA_BIN_DIR:-$HOME/.local/bin}/$name"
  if [[ -L "$wrapper" && "$(readlink "$wrapper")" == "$root/.venv/bin/$name" ]]; then
    rm -- "$wrapper"
  fi
done

venv="$root/.venv"
if [[ -d "$venv" && ! -L "$venv" && -f "$venv/.rolecraft-managed" ]]; then
  rm -rf -- "$venv"
fi
