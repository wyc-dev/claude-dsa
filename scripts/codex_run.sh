#!/bin/bash
# codex_run.sh <run-dir> <key> <worktree> [resume]
#
# Runs one headless Codex worker (`codex exec`) in <worktree> on <run-dir>/brief-<key>.md
# (after <run-dir>/common.md, when there is one). Unlike an agy worker it may run commands, but
# only inside Codex's workspace-write sandbox: it writes only under <worktree> (plus any
# CODEX_ADD_DIR), has no network, and is never asked for approval (approval_policy "never": a
# command the sandbox refuses simply fails). Its events stream through worker_feed.py, which
# prints its reasoning summaries, commands, edits and replies live (open this background task in
# Claude Code to watch) and keeps the raw stream in <run-dir>/out-<key>.jsonl; its final message
# goes to <run-dir>/last-<key>.md, its errors to <run-dir>/err-<key>.log.
#
# With "resume" as the fourth argument it continues the worker's own thread with
# <run-dir>/followup-<key>.md (what failed, what to change) in place of the brief.
#
# CODEX_MODEL (default gpt-6.3-astra), CODEX_EFFORT (default high), CODEX_ADD_DIR (one extra
# writable directory, e.g. a lock folder the project's test wrapper needs), CODEX_SANDBOX
# (default workspace-write; read-only for review or research jobs).
set -u
RUN="$1"; KEY="$2"; TREE="$3"; MODE="${4:-start}"
cd "$TREE" || { echo "worker $KEY: no such worktree $TREE"; exit 2; }
CODEX="${CODEX_BIN:-$(command -v codex)}"
[ -n "$CODEX" ] || { echo "worker $KEY: codex is not installed"; exit 2; }

MARK="CODEX-WORKER $(basename "$RUN")/$KEY"
MODEL="${CODEX_MODEL:-gpt-6.3-astra}"
# model_reasoning_summary "detailed" makes the reasoning visible in the stream (the 💭 lines).
FLAGS=(-m "$MODEL" -c "model_reasoning_effort=\"${CODEX_EFFORT:-high}\"" -c 'model_reasoning_summary="detailed"' -c 'approval_policy="never"' --json -o "$RUN/last-$KEY.md")

if [ "$MODE" = "resume" ]; then
  THREAD=$(python3 -I -c '
import json, sys
for line in open(sys.argv[1], errors="replace"):
    try:
        row = json.loads(line)
    except ValueError:
        continue
    if row.get("type") == "thread.started":
        print(row.get("thread_id", "")); break
' "$RUN/out-$KEY.jsonl" 2>/dev/null)
  [ -n "$THREAD" ] || { echo "worker $KEY: no thread to resume (out-$KEY.jsonl has none)"; exit 2; }
  ROUND=$(ls "$RUN" | grep -c "^out-$KEY\.round")
  mv "$RUN/out-$KEY.jsonl" "$RUN/out-$KEY.round$ROUND.jsonl"
  [ -f "$RUN/last-$KEY.md" ] && mv "$RUN/last-$KEY.md" "$RUN/last-$KEY.round$ROUND.md"
  { echo "$MARK (follow-up)"; cat "$RUN/followup-$KEY.md"; } > "$RUN/prompt-$KEY.md"
  # `exec resume` keeps the thread's sandbox and working root; it does not take -s or -C.
  set -- exec resume "${FLAGS[@]}" "$THREAD" -
else
  { echo "$MARK"; [ -f "$RUN/common.md" ] && cat "$RUN/common.md"; echo; cat "$RUN/brief-$KEY.md"; } > "$RUN/prompt-$KEY.md"
  set -- exec "${FLAGS[@]}" -C "$TREE" -s "${CODEX_SANDBOX:-workspace-write}"
  [ -n "${CODEX_ADD_DIR:-}" ] && set -- "$@" --add-dir "$CODEX_ADD_DIR"
  set -- "$@" -
fi

: > "$RUN/out-$KEY.jsonl"
FEED="$(cd "$(dirname "$0")" && pwd)/worker_feed.py"
start=$(date +%s)
"$CODEX" "$@" < "$RUN/prompt-$KEY.md" 2> "$RUN/err-$KEY.log" | python3 -I "$FEED" codex "$RUN" "$KEY" "$TREE"
code=${PIPESTATUS[0]}
echo "worker $KEY (codex $MODEL) exit=$code secs=$(( $(date +%s) - start ))"
echo "--- stderr"; grep -v '^Reading additional input from stdin' "$RUN/err-$KEY.log" | tail -c 800
echo "--- changed"; git status --short | head -40
