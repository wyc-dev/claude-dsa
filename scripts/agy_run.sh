#!/bin/bash
# agy_run.sh <run-dir> <key> <worktree> [resume]
#
# Runs one headless Antigravity worker in <worktree> on <run-dir>/brief-<key>.md (after
# <run-dir>/common.md, when there is one). It may edit files and run only the commands an allow
# rule names: headless mode denies the rest (see SKILL.md). Its events stream through
# worker_feed.py, which prints its reasoning, tool steps and replies live (start this script as a
# Claude Code background task and the user can open it to watch), keeps the raw stream in
# <run-dir>/out-<key>.jsonl and the final result in <run-dir>/out-<key>.json. Errors go to
# <run-dir>/err-<key>.log. Exits with agy's own exit code.
#
# With "resume" as the fourth argument it continues the worker's own conversation with
# <run-dir>/followup-<key>.md (what failed, what to change) in place of the brief.
#
# AGY_MODEL (default gemini-4-neon-high), AGY_TIMEOUT (default 3600s).
set -u
[ $# -ge 3 ] && [ $# -le 4 ] || { echo "usage: agy_run.sh <run-dir> <key> <worktree> [resume]"; exit 2; }
RUN="$(cd "$1" 2>/dev/null && pwd)" || { echo "worker $2: no run directory $1"; exit 2; }
KEY="$2"; TREE="$3"; MODE="${4:-start}"
case "$MODE" in start|resume) ;; *) echo "worker $KEY: fourth argument must be 'resume'"; exit 2 ;; esac
cd "$TREE" || { echo "worker $KEY: no such worktree $TREE"; exit 2; }
TREE="$(pwd)"
command -v agy >/dev/null || { echo "worker $KEY: agy is not installed"; exit 2; }
FEED="$(cd "$(dirname "$0")" && pwd)/worker_feed.py"
MODEL="${AGY_MODEL:-gemini-4-neon-high}"
MARK="AGY-WORKER $(basename "$RUN")/$KEY"

if [ "$MODE" = "resume" ]; then
  [ -f "$RUN/followup-$KEY.md" ] || { echo "worker $KEY: no $RUN/followup-$KEY.md"; exit 2; }
  CONV=$(python3 -I -c '
import json, sys
try:
    print(json.load(open(sys.argv[1])).get("conversation_id", ""))
except (OSError, ValueError):
    pass
' "$RUN/out-$KEY.json")
  [ -n "$CONV" ] || { echo "worker $KEY: no conversation to resume (out-$KEY.json has none)"; exit 2; }
  ROUND=$(ls "$RUN" | grep -c "^out-$KEY\.round[0-9]*\.json$")
  mv "$RUN/out-$KEY.json" "$RUN/out-$KEY.round$ROUND.json"
  [ -f "$RUN/out-$KEY.jsonl" ] && mv "$RUN/out-$KEY.jsonl" "$RUN/out-$KEY.round$ROUND.jsonl"
  PROMPT="$MARK (follow-up)
$(cat "$RUN/followup-$KEY.md")"
  set -- --conversation "$CONV"
else
  [ -f "$RUN/brief-$KEY.md" ] || { echo "worker $KEY: no $RUN/brief-$KEY.md"; exit 2; }
  PROMPT="$MARK
$([ -f "$RUN/common.md" ] && cat "$RUN/common.md"; echo; cat "$RUN/brief-$KEY.md")"
  set --
fi

: > "$RUN/out-$KEY.json"; : > "$RUN/out-$KEY.jsonl"
start=$(date +%s)
agy "$@" -p "$PROMPT" --mode accept-edits --output-format stream-json --print-timeout "${AGY_TIMEOUT:-3600s}" \
  --model "$MODEL" 2> "$RUN/err-$KEY.log" | python3 -I "$FEED" agy "$RUN" "$KEY" "$TREE"
code=${PIPESTATUS[0]}
echo "worker $KEY (agy $MODEL) exit=$code secs=$(( $(date +%s) - start ))"
echo "--- stderr"; grep -v '^root agent idle;' "$RUN/err-$KEY.log" | tail -c 800
git rev-parse --is-inside-work-tree >/dev/null 2>&1 && { echo "--- changed"; git status --short | head -40; }
exit "$code"
