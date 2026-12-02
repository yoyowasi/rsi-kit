#!/usr/bin/env bash
# Installs the RSI kit for Claude Code and/or Codex: copies the hooks to ~/.rsi-kit/hooks, writes ~/.rsi-kit/config.json
# and registers two hooks (session start, lock) for the agents you pick. second-brain-kit (a vault) must be installed
# first: https://github.com/yoyowasi/second-brain-kit
# It finds Python 3.9+ and runs tools/setup.py, which detects your setup, asks a few questions, shows what will
# change and applies it.
# Usage: bash install.sh [--yes] [--agents claude,codex] [--judge-backend claude|codex] [--judge-model NAME] [--remove]
# --yes answers no questions (defaults: previous ~/.rsi-kit/config.json, then ~/.second-brain/config.json, then detected).
# --agents skips the first question. --judge-backend and --judge-model preset the judge. --remove only unregisters the
# hooks from both agents (files and ~/.rsi-kit are never deleted). Files are edited only after a .bak-<timestamp> copy.
# Exit codes are setup.py's: 0 ok or cancelled, 2 input or prerequisite error, 3 some step failed, 1 other stop.
set -euo pipefail

kit="$(cd "$(dirname "$0")" && pwd)"
action=install
flags=()
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) flags+=("$1") ;;
    --agents=*|--judge-backend=*|--judge-model=*) flags+=("${1%%=*}" "${1#*=}") ;;
    --agents|--judge-backend|--judge-model)
      [ $# -ge 2 ] || { echo "Missing value for $1" >&2; exit 1; }
      flags+=("$1" "$2"); shift ;;
    --remove) action=remove ;;
    *) echo "Unknown option: $1 (use --yes, --agents, --judge-backend, --judge-model, --remove)" >&2; exit 1 ;;
  esac
  shift
done

py=python3; python3 -c "" 2>/dev/null || py=python   # Windows Git Bash: python3 may be a Store alias
"$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' ||
  { echo "Python 3.9+ not found as $py. Install it and run again." >&2; exit 1; }

# stdin stays attached so the questions work in a real terminal. setup.py's exit code is passed through unchanged
code=0
"$py" "$kit/tools/setup.py" "$action" --python "$py" --home "$HOME" --claude-dir "$HOME/.claude" ${flags[@]+"${flags[@]}"} || code=$?
exit "$code"
