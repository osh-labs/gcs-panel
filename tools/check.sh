#!/bin/bash
# Single entry point for every check. CI and developers call this script.
# Usage: tools/check.sh [stage|group]...
#   stages: scan lint types-core test-core types-gui test-gui
#   groups: core (the first four), gui (the last two), all (default)
# It uses the environment as it is synced, so that the core stages can run without PySide6.
# Run `uv sync --locked` first.
# The GUI tests run in parallel, one worker per CPU and one test file per worker at a time.
# GUI_TEST_WORKERS sets another number of workers; 0 runs them in this process.
set -u
cd "$(dirname "$0")/.." || exit 1

CORE=(scan lint types-core test-core)
GUI=(types-gui test-gui)

run() { uv run --no-sync "$@"; }

run_stage() {
  case "$1" in
    scan) run python tools/scan_private.py ;;
    lint) run ruff check . && run ruff format --check . ;;
    types-core) run mypy src/gcspanel tests/core tools ;;
    test-core) run pytest tests/core -q ;;
    types-gui) QT_QPA_PLATFORM=offscreen run mypy src/gcspanel_app tests/gui ;;
    test-gui)
      QT_QPA_PLATFORM=offscreen run pytest tests/gui -q \
        -n "${GUI_TEST_WORKERS:-auto}" --dist loadfile
      ;;
  esac
}

[ $# -eq 0 ] && set -- all
stages=()
for arg in "$@"; do
  case "$arg" in
    all) stages+=("${CORE[@]}" "${GUI[@]}") ;;
    core) stages+=("${CORE[@]}") ;;
    gui) stages+=("${GUI[@]}") ;;
    scan | lint | types-core | test-core | types-gui | test-gui) stages+=("$arg") ;;
    *)
      echo "unknown stage: $arg" >&2
      exit 2
      ;;
  esac
done

log=$(mktemp) || exit 1
trap 'rm -f "$log"' EXIT
for stage in "${stages[@]}"; do
  if run_stage "$stage" >"$log" 2>&1; then
    grep '^notice:' "$log"
    echo "$stage: ok"
  else
    cat "$log"
    echo "$stage: FAILED"
    exit 1
  fi
done
