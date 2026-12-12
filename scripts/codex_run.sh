#!/bin/bash
# codex_run.sh <run-dir> <key> <worktree> [resume]
#
# Runs one headless Codex worker (`codex exec`) in <worktree> on <run-dir>/brief-<key>.md
# (after <run-dir>/common.md, when there is one). Unlike an agy worker it may run commands, but
# only inside Codex's sandbox: it writes only under <worktree> (plus CODEX_ADD_DIR), has no
# network, and is never asked for approval (approval_policy "never": a command the sandbox
# refuses simply fails). Its events stream through worker_feed.py, which prints its commentary,
# commands, edits and tool errors live (start this script as a Claude Code background task and
# the user can open it to watch) and keeps the raw stream in <run-dir>/out-<key>.jsonl; its final
# message goes to <run-dir>/last-<key>.md, its errors to <run-dir>/err-<key>.log. Exits with
# codex's own exit code.
#
# With "resume" as the fourth argument it continues the worker's own thread with
# <run-dir>/followup-<key>.md (what failed, what to change) in place of the brief.
#
# CODEX_MODEL (default gpt-6.3-astra), CODEX_EFFORT (default high), CODEX_SANDBOX (default
# workspace-write; read-only for review or research), CODEX_ADD_DIR (one extra writable folder,
# e.g. a lock directory the project's test wrapper writes to), CODEX_BIN (a different binary),
# CODEX_SEARCH (live or cached: lets the worker search the web, for research jobs; off by default).
# A <worktree> that is not a git repository (a research folder) is allowed.
set -u
[ $# -ge 3 ] && [ $# -le 4 ] || { echo "usage: codex_run.sh <run-dir> <key> <worktree> [resume]"; exit 2; }
RUN="$(cd "$1" 2>/dev/null && pwd)" || { echo "worker $2: no run directory $1"; exit 2; }
KEY="$2"; TREE="$3"; MODE="${4:-start}"
case "$MODE" in start|resume) ;; *) echo "worker $KEY: fourth argument must be 'resume'"; exit 2 ;; esac
cd "$TREE" || { echo "worker $KEY: no such worktree $TREE"; exit 2; }
TREE="$(pwd)"
CODEX="${CODEX_BIN:-$(command -v codex)}"
[ -n "$CODEX" ] && [ -x "$CODEX" ] || { echo "worker $KEY: codex is not installed"; exit 2; }
FEED="$(cd "$(dirname "$0")" && pwd)/worker_feed.py"
MODEL="${CODEX_MODEL:-gpt-6.3-astra}"
MARK="CODEX-WORKER $(basename "$RUN")/$KEY"
# Model and effort are passed every run so a changed default in ~/.codex/config.toml cannot slip
# through. The reasoning summary shows as 💭 lines for models that publish one (gpt-6.3-astra does not).
FLAGS=(-m "$MODEL" -c "model_reasoning_effort=\"${CODEX_EFFORT:-high}\"" -c 'model_reasoning_summary="detailed"'
       -c 'approval_policy="never"' --json -o "$RUN/last-$KEY.md")
case "${CODEX_SEARCH:-}" in
  "") ;;
  live|cached) FLAGS+=(-c "web_search=\"$CODEX_SEARCH\"") ;;
  *) echo "worker $KEY: CODEX_SEARCH must be live or cached"; exit 2 ;;
esac
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || FLAGS+=(--skip-git-repo-check)

if [ "$MODE" = "resume" ]; then
  [ -f "$RUN/followup-$KEY.md" ] || { echo "worker $KEY: no $RUN/followup-$KEY.md"; exit 2; }
  THREAD=$(python3 -I -c '
import json, sys
try:
    for line in open(sys.argv[1], errors="replace"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") == "thread.started":
            print(row.get("thread_id", ""))
            break
except OSError:
    pass
' "$RUN/out-$KEY.jsonl")
  [ -n "$THREAD" ] || { echo "worker $KEY: no thread to resume (out-$KEY.jsonl has none)"; exit 2; }
  ROUND=$(ls "$RUN" | grep -c "^out-$KEY\.round[0-9]*\.jsonl$")
  mv "$RUN/out-$KEY.jsonl" "$RUN/out-$KEY.round$ROUND.jsonl"
  [ -f "$RUN/last-$KEY.md" ] && mv "$RUN/last-$KEY.md" "$RUN/last-$KEY.round$ROUND.md"
  { echo "$MARK (follow-up)"; cat "$RUN/followup-$KEY.md"; } > "$RUN/prompt-$KEY.md"
  # `exec resume` takes neither -C nor -s, and does not keep the sandbox: a resumed thread falls
  # back to read-only (observed 0.177.3). So the working root is this directory (cd above) and the
  # sandbox is passed again as config.
  set -- exec resume "${FLAGS[@]}" -c "sandbox_mode=\"${CODEX_SANDBOX:-workspace-write}\""
  [ -n "${CODEX_ADD_DIR:-}" ] && set -- "$@" -c "sandbox_workspace_write.writable_roots=[\"$CODEX_ADD_DIR\"]"
  set -- "$@" "$THREAD" -
else
  [ -f "$RUN/brief-$KEY.md" ] || { echo "worker $KEY: no $RUN/brief-$KEY.md"; exit 2; }
  { echo "$MARK"; [ -f "$RUN/common.md" ] && cat "$RUN/common.md"; echo; cat "$RUN/brief-$KEY.md"; } > "$RUN/prompt-$KEY.md"
  set -- exec "${FLAGS[@]}" -C "$TREE" -s "${CODEX_SANDBOX:-workspace-write}"
  [ -n "${CODEX_ADD_DIR:-}" ] && set -- "$@" --add-dir "$CODEX_ADD_DIR"
  set -- "$@" -
fi

: > "$RUN/out-$KEY.jsonl"; : > "$RUN/err-$KEY.log"
start=$(date +%s)
"$CODEX" "$@" < "$RUN/prompt-$KEY.md" 2> "$RUN/err-$KEY.log" | python3 -I "$FEED" codex "$RUN" "$KEY" "$TREE"
code=${PIPESTATUS[0]}
echo "worker $KEY (codex $MODEL) exit=$code secs=$(( $(date +%s) - start ))"
echo "--- stderr"; grep -v '^Reading additional input from stdin' "$RUN/err-$KEY.log" | tail -c 800
git rev-parse --is-inside-work-tree >/dev/null 2>&1 && { echo "--- changed"; git status --short | head -40; }
exit "$code"
