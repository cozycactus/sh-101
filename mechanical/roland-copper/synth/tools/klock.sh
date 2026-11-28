#!/bin/bash
# Serialise KiCad, sc.origboard builds and pytest between parallel sessions and executors (24.11, 13b-3).
# usage: tools/klock.sh <command> [args...]   (run from synth/; waits up to 90 min for the lock)
# The lock folder is fixed: synth/work/task-13b/kicad.lock.d (files pid and what). It does not depend on
# where this script is called from: the old path work/task-13b/tools/klock.sh is a wrapper that runs this
# file, so both take the same lock. The guard hook (.claude/hooks/guard.sh, rule 9) refuses KiCad, the
# orig build and synth pytest that are started without this script.
SYNTH="$(cd "$(dirname "$0")/.." && pwd)" || exit 98
LOCK="$SYNTH/work/task-13b/kicad.lock.d"
mkdir -p "$(dirname "$LOCK")" || exit 98           # work/ is not in git: a fresh clone has no such folder yet
WAIT=0
while ! mkdir "$LOCK" 2>/dev/null; do
  # stale lock: owner pid gone
  if [ -f "$LOCK/pid" ] && ! kill -0 "$(cat "$LOCK/pid")" 2>/dev/null; then rm -rf "$LOCK"; continue; fi
  sleep 20; WAIT=$((WAIT+20))
  if [ $WAIT -ge 5400 ]; then echo "klock: waited 90 min, giving up" >&2; exit 99; fi
done
echo $$ > "$LOCK/pid"
echo "$(date '+%H:%M:%S') $* (pid $$)" > "$LOCK/what"
trap 'rm -rf "$LOCK"' EXIT INT TERM
"$@"
