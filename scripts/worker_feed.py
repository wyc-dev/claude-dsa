#!/usr/bin/env python3
"""Turn a headless worker's event stream into a readable live feed, like a Claude sub-agent's view.

    <cli …> 2> <run>/err-<key>.log | python3 -I worker_feed.py codex|agy <run-dir> <key> <worktree>

Reads the CLI's JSON events on stdin (`codex exec --json`, or `agy -p … --output-format
stream-json`), appends every raw line to <run-dir>/out-<key>.jsonl, and prints as they happen:

    💭 reasoning   ▶ a command   ✓ / ✗ its exit (with the last lines of output)
    · a file read or search   🔎 a web search   ✎ an edit   💬 what the worker says   ⛔ a denied action

The run scripts start it as a Claude Code background task, so the user opens that task and
watches the worker work. Where the reasoning comes from:

- agy: its stream carries tool steps and replies but not the thinking, which is read from the
  conversation's transcript under ~/.gemini/antigravity-cli/brain/ while the run lasts.
- codex: reasoning items appear only for models that publish reasoning summaries; gpt-6.3-astra
  does not (its reasoning is encrypted), so its commentary messages are what shows its thinking.
  Tool errors Codex logs on stderr (a patch that did not apply, a refused command) print as ✗.

For agy it also writes <run-dir>/out-<key>.json (the final result object), which agy_run.sh
resume and dsa_status.py read. It ends with a block starting `=== RESULT` (status, tokens and
the final message), which is all the lead needs to read when the task ends.
"""
import json
import os
import sys
import textwrap
import threading
import time

USAGE = "usage: worker_feed.py codex|agy <run-dir> <key> <worktree>"
BRAIN = os.path.expanduser("~/.gemini/antigravity-cli/brain")
TRANSCRIPT = ".system_generated/logs/transcript.jsonl"
WIDTH = 110          # wrap width of thought and message bodies
OUTPUT_LINES = 6     # lines of a command's output shown under its exit
FINAL_CHARS = 4000   # cap on the final message in the result block


class Feed:
    def __init__(self, engine, run, key, tree):
        self.engine, self.run, self.key = engine, run, key
        self.tree = os.path.abspath(tree) + "/"
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.followers = []
        self.state = {"status": "", "final": "", "tokens": {}}
        self.agy_text = ""

    # ---- printing ----
    def say(self, mark, head, body=()):
        head = " ".join(str(head).split())
        with self.lock:
            print(f"[{self.key} {time.strftime('%H:%M:%S')}] {mark} {head}", flush=True)
            for line in body:
                print("      " + line[: WIDTH * 2], flush=True)

    def block(self, mark, text):
        lines = []
        for para in str(text).strip().splitlines():
            lines += textwrap.wrap(para, WIDTH) or [""]
        if lines:
            self.say(mark, lines[0], lines[1:])

    def short(self, path):
        return str(path).replace(self.tree, "")

    def add_tokens(self, usage, fields):
        for field in fields:
            self.state["tokens"][field] = self.state["tokens"].get(field, 0) + int(usage.get(field) or 0)

    # ---- following a file another process appends to ----
    def follow(self, path, on_line, grace=2.0):
        """Call on_line for each complete line appended to path, until the stream ends (plus grace)."""
        offset, rest, deadline = 0, b"", None
        while True:
            if self.done.is_set():
                deadline = deadline or time.time() + grace
                if time.time() > deadline:
                    return
            try:
                with open(path, "rb") as handle:
                    handle.seek(offset)
                    chunk = handle.read()
            except OSError:
                chunk = b""
            if chunk:
                offset += len(chunk)
                *lines, rest = (rest + chunk).split(b"\n")
                for line in lines:
                    try:
                        on_line(line.decode("utf-8", "replace"))
                    except Exception as error:  # one odd line must not stop the follower
                        self.say("?", f"unreadable line ({error.__class__.__name__})")
            time.sleep(0.5)

    def watch(self, path, on_line):
        thread = threading.Thread(target=self.follow, args=(path, on_line), daemon=True)
        thread.start()
        self.followers.append(thread)

    # ---- agy ----
    def agy_thinking(self, line):
        if not line.strip():
            return
        row = json.loads(line)
        if row.get("type") == "PLANNER_RESPONSE" and row.get("thinking"):
            self.block("💭", row["thinking"])

    def agy_event(self, row):
        kind = row.get("event")
        if kind == "init":
            cid = row.get("conversation_id", "")
            self.say("●", f"agy started · {(row.get('init') or {}).get('model', '?')} · conversation {cid}")
            if cid:
                self.watch(os.path.join(BRAIN, cid, TRANSCRIPT), self.agy_thinking)
        elif kind == "step_update":
            step = row.get("step_update") or {}
            if step.get("step_type") == "tool":
                info = step.get("tool_info") or {}
                params = info.get("parameters") or {}
                name = step.get("tool_name") or info.get("name") or "tool"
                target = self.short(params.get("Path") or params.get("File") or params.get("CommandLine")
                                    or params.get("Query") or params.get("SearchPath") or "")
                if step.get("state") == "ACTIVE":
                    edits = any(word in name for word in ("edit", "write", "replace"))
                    self.say("✎" if edits else "▶" if "command" in name else "·", f"{name} {target}")
                elif step.get("state") not in ("DONE", None):
                    self.say("✗", f"{name} {target} → {step.get('state')}")
            elif step.get("step_type") == "agent_response":
                self.agy_text += str(step.get("text_delta") or "")
                if step.get("state") == "DONE":
                    if self.agy_text.strip():
                        self.block("💬", self.agy_text)
                    self.agy_text = ""
                    self.add_tokens(step.get("usage") or {}, ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens"))
        elif kind == "result":
            result = row.get("result") or {}
            self.state["status"] = str(result.get("status") or "")
            self.state["final"] = str(result.get("response") or "")
            with open(os.path.join(self.run, f"out-{self.key}.json"), "w") as handle:
                json.dump(result, handle, ensure_ascii=False)
            for denied in result.get("denied_actions") or []:
                self.say("⛔", f"denied: {denied.get('display_name') or denied.get('action')}")

    # ---- codex ----
    def codex_stderr(self, line):
        # Codex logs a failed tool call as "<time> ERROR codex_core::…: error=<message>", sometimes over several lines.
        if " ERROR " in line and "error=" in line:
            self.say("✗", line.split("error=", 1)[1][:240])

    def codex_event(self, row):
        kind, item = row.get("type"), row.get("item") or {}
        if kind == "thread.started":
            self.say("●", f"codex started · thread {row.get('thread_id', '')}")
        elif kind == "turn.completed":
            self.add_tokens(row.get("usage") or {}, ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"))
            self.state["status"] = "SUCCESS"
        elif kind in ("turn.failed", "error"):
            problem = row.get("error") or row.get("message") or ""
            message = problem.get("message") if isinstance(problem, dict) else problem
            self.state["status"] = "FAILED: " + str(message)[:300]
            self.say("✗", self.state["status"])
        what = item.get("type")
        if not what:
            return
        if what == "reasoning" and kind == "item.completed":
            self.block("💭", item.get("text") or "")
        elif what == "command_execution":
            if kind == "item.started":
                self.say("▶", "$ " + str(item.get("command") or ""))
            elif kind == "item.completed":
                code = item.get("exit_code")
                output = [line for line in str(item.get("aggregated_output") or "").rstrip().splitlines() if line.strip()]
                shown = (["…"] if len(output) > OUTPUT_LINES else []) + output[-OUTPUT_LINES:]
                self.say("✓" if code == 0 else "✗", f"exit {code}", shown)
        elif what == "file_change" and kind == "item.completed":
            for change in item.get("changes") or []:
                self.say("✎", f"{change.get('kind', 'edit')} {self.short(change.get('path', ''))}")
        elif what == "agent_message" and kind == "item.completed":
            if item.get("phase") == "final_answer":
                self.state["final"] = str(item.get("text") or "")  # printed once, in the result block
            else:
                self.block("💬", item.get("text") or "")
        elif what == "todo_list" and kind in ("item.started", "item.updated"):
            self.say("☐", "plan", [("✓ " if step.get("completed") else "· ") + str(step.get("text")) for step in item.get("items") or []])
        elif what == "web_search" and kind == "item.completed":
            action = item.get("action") or {}
            self.say("🔎", item.get("query") or action.get("query") or action.get("url") or "web search")
        elif what == "mcp_tool_call" and kind == "item.started":
            self.say("·", f"mcp {item.get('server', '')} {item.get('tool') or ''}")
        elif what == "error" and kind == "item.completed":
            self.say("✗", item.get("message") or "error")

    # ---- main loop ----
    def run_feed(self, stream):
        if self.engine == "codex":
            self.watch(os.path.join(self.run, f"err-{self.key}.log"), self.codex_stderr)
        handler = self.codex_event if self.engine == "codex" else self.agy_event
        with open(os.path.join(self.run, f"out-{self.key}.jsonl"), "a") as raw:
            for line in stream:
                raw.write(line)
                raw.flush()
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    self.say("…", line.strip()[:240])
                    continue
                try:
                    handler(row)
                except Exception as error:  # a format change must not kill the feed or the raw log
                    self.say("?", f"unreadable event ({error.__class__.__name__}): {line.strip()[:200]}")
        self.done.set()
        for thread in self.followers:
            thread.join(timeout=5)
        self.summary()

    def summary(self):
        final = self.state["final"]
        if self.engine == "codex":
            try:
                with open(os.path.join(self.run, f"last-{self.key}.md"), errors="replace") as handle:
                    final = handle.read() or final
            except OSError:
                pass
        tokens = " · ".join(f"{name.replace('_tokens', '').replace('_', ' ')} {count}" for name, count in self.state["tokens"].items())
        with self.lock:
            print(f"\n=== RESULT {self.key} ({self.engine}) · {self.state['status'] or 'no result'} · {tokens or 'no usage'}", flush=True)
            print(final.strip()[:FINAL_CHARS] or "(no final message)", flush=True)


def main():
    if len(sys.argv) != 5 or sys.argv[1] not in ("codex", "agy"):
        sys.exit(USAGE)
    engine, run, key, tree = sys.argv[1:]
    if not os.path.isdir(run):
        sys.exit(f"worker_feed: no run directory {run}")
    try:
        Feed(engine, run, key, tree).run_feed(sys.stdin)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
