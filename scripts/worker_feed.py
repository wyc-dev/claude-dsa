#!/usr/bin/env python3
"""Turn a headless worker's event stream into a readable live feed, like a Claude sub-agent's view.

    <cli …> | python3 -I worker_feed.py codex|agy <run-dir> <key> <worktree>

Reads the CLI's JSON events on stdin (`codex exec --json`, or `agy -p … --output-format
stream-json`), saves every raw line to <run-dir>/out-<key>.jsonl, and prints, as they happen:
its reasoning (💭), the commands it runs (▶ with ✓/✗ and the last lines of output), the files it
reads (·) and edits (✎), and what it says (💬). The run scripts start it in the background, so
the user can open that background task in Claude Code and watch the worker think.

agy's stream carries tool steps and the reply but not the reasoning; that is read from the
conversation's transcript under ~/.gemini/antigravity-cli/brain/ while the run lasts. For agy it
also writes <run-dir>/out-<key>.json (the final result object), which agy_run.sh resume and
dsa_status.py read. It ends with a summary block (=== RESULT …) the lead reads with `tail`.
"""
import json, os, sys, textwrap, threading, time

ENGINE, RUN, KEY, TREE = sys.argv[1], sys.argv[2], sys.argv[3], os.path.abspath(sys.argv[4]) + "/"
BRAIN = os.path.expanduser("~/.gemini/antigravity-cli/brain")
TRANSCRIPT = ".system_generated/logs/transcript.jsonl"
WIDTH = 110
lock = threading.Lock()


def short(path):
    return str(path).replace(TREE, "")


def say(mark, text, body=None):
    text = " ".join(str(text).split())
    with lock:
        print(f"[{KEY} {time.strftime('%H:%M:%S')}] {mark} {text}", flush=True)
        if body:
            for line in body:
                print("      " + line[:WIDTH * 2], flush=True)


def wrapped(text):
    lines = []
    for para in str(text).strip().splitlines():
        lines += textwrap.wrap(para, WIDTH) or [""]
    return lines


def think(text):
    lines = wrapped(text)
    if lines:
        say("💭", lines[0], lines[1:])


def tail_output(text, keep=6):
    lines = [line for line in str(text or "").rstrip().splitlines() if line.strip()]
    return (["…"] if len(lines) > keep else []) + lines[-keep:]


# ---- agy: reasoning comes from the transcript, the rest from the stream ----
done = threading.Event()


def follow_agy_thinking(cid):
    path, seen, waited = os.path.join(BRAIN, cid, TRANSCRIPT), 0, 0
    while not done.is_set() or waited < 2:
        if done.is_set():
            waited += 1
        try:
            with open(path, errors="replace") as handle:
                rows = handle.read().splitlines()
        except OSError:
            rows = []
        for line in rows[seen:]:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type") == "PLANNER_RESPONSE" and row.get("thinking"):
                think(row["thinking"])
        seen = max(seen, len(rows))
        time.sleep(1)


def agy_event(row, state):
    kind = row.get("event")
    if kind == "init":
        cid = row.get("conversation_id", "")
        state["cid"] = cid
        say("●", f"agy started · {(row.get('init') or {}).get('model', '?')} · conversation {cid}")
        threading.Thread(target=follow_agy_thinking, args=(cid,), daemon=True).start()
    elif kind == "step_update":
        step = row.get("step_update") or {}
        if step.get("step_type") == "tool":
            info = step.get("tool_info") or {}
            params = info.get("parameters") or {}
            target = params.get("Path") or params.get("File") or params.get("CommandLine") or params.get("Query") or ""
            name = step.get("tool_name") or info.get("name", "tool")
            if step.get("state") == "ACTIVE":
                mark = "✎" if any(w in name for w in ("edit", "write", "replace")) else "▶" if "command" in name else "·"
                say(mark, f"{name} {short(target)}")
            elif step.get("state") not in ("DONE", None):
                say("✗", f"{name} {short(target)} → {step.get('state')}")
        elif step.get("step_type") == "agent_response":
            state["text"] = state.get("text", "") + str(step.get("text_delta") or "")
            if step.get("state") == "DONE" and state["text"].strip():
                lines = wrapped(state["text"])
                say("💬", lines[0], lines[1:])
                state["text"] = ""
            usage = step.get("usage") or {}
            for field in ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens"):
                state[field] = state.get(field, 0) + int(usage.get(field) or 0)
    elif kind == "result":
        result = row.get("result") or {}
        state["result"] = result
        with open(os.path.join(RUN, f"out-{KEY}.json"), "w") as handle:
            json.dump(result, handle, ensure_ascii=False)
        for denied in result.get("denied_actions") or []:
            say("⛔", f"denied: {denied.get('display_name') or denied.get('action')}")


# ---- codex: everything is in the stream (reasoning as summaries) ----
def codex_event(row, state):
    kind, item = row.get("type"), row.get("item") or {}
    if kind == "thread.started":
        state["cid"] = row.get("thread_id", "")
        say("●", f"codex started · thread {state['cid']}")
    elif kind == "turn.completed":
        usage = row.get("usage") or {}
        for field in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"):
            state[field] = state.get(field, 0) + int(usage.get(field) or 0)
        state["status"] = "SUCCESS"
    elif kind in ("turn.failed", "error"):
        problem = row.get("error") or row.get("message") or ""
        state["status"] = "FAILED: " + str(problem.get("message") if isinstance(problem, dict) else problem)[:300]
        say("✗", state["status"])
    if not item:
        return
    what = item.get("type")
    if what == "reasoning" and kind == "item.completed":
        think(item.get("text") or "")
    elif what == "command_execution":
        if kind == "item.started":
            say("▶", "$ " + str(item.get("command") or ""))
        elif kind == "item.completed":
            code = item.get("exit_code")
            say("✓" if code == 0 else "✗", f"exit {code}", tail_output(item.get("aggregated_output")))
    elif what == "file_change" and kind == "item.completed":
        for change in item.get("changes") or []:
            say("✎", f"{change.get('kind', 'edit')} {short(change.get('path', ''))}")
    elif what == "agent_message" and kind == "item.completed":
        lines = wrapped(item.get("text") or "")
        if lines:
            say("💬", lines[0], lines[1:])
    elif what == "todo_list" and kind in ("item.started", "item.updated"):
        say("☐", "plan", [("✓ " if step.get("completed") else "· ") + str(step.get("text")) for step in item.get("items") or []])
    elif what in ("web_search", "mcp_tool_call") and kind == "item.started":
        say("·", f"{what} {item.get('query') or item.get('tool') or ''}")
    elif what == "error":
        say("✗", item.get("message") or "error")


def main():
    state = {}
    handler = codex_event if ENGINE == "codex" else agy_event
    with open(os.path.join(RUN, f"out-{KEY}.jsonl"), "a") as raw:
        for line in sys.stdin:
            raw.write(line)
            raw.flush()
            try:
                row = json.loads(line)
            except ValueError:
                if line.strip():
                    say("…", line.strip())
                continue
            try:
                handler(row, state)
            except Exception as error:  # a format change must not kill the feed or the raw log
                say("?", f"unreadable event ({error.__class__.__name__}): {line.strip()[:200]}")
    done.set()
    time.sleep(2.5 if ENGINE == "agy" else 0)
    with lock:
        if ENGINE == "agy":
            result = state.get("result") or {}
            status = result.get("status", "no result")
            final = result.get("response", "")
            tokens = f"in {state.get('input_tokens', 0)} · out {state.get('output_tokens', 0)} · thinking {state.get('thinking_tokens', 0)} · cached {state.get('cache_read_tokens', 0)}"
        else:
            status = state.get("status", "no result")
            try:
                final = open(os.path.join(RUN, f"last-{KEY}.md"), errors="replace").read()
            except OSError:
                final = ""
            tokens = f"in {state.get('input_tokens', 0)} · cached {state.get('cached_input_tokens', 0)} · out {state.get('output_tokens', 0)} · reasoning {state.get('reasoning_output_tokens', 0)}"
        print(f"\n=== RESULT {KEY} ({ENGINE}) · {status} · {tokens}", flush=True)
        print(final.strip()[:4000], flush=True)


main()
