#!/usr/bin/env python3
"""Live status of a run of headless workers: Antigravity (agy) and Codex.

    python3 -I dsa_status.py <run-dir> [--serve PORT] [--once]

Reads <run-dir>/workers.json, and every few seconds writes <run-dir>/status.json: for each
worker, which of its checks hold (files written), the files it has changed, what it is doing
now (from Antigravity's transcript, or the event stream codex_run.sh saves), what it has used, and
its report once it has finished.
With --serve it also serves <run-dir> on 127.0.0.1:PORT, where index.html (assets/dashboard.html)
draws it. It only reads the worktrees; it writes nothing but status.json.

workers.json:
  { "title": "…", "workers": [ { "key": "a", "title": "…", "tree": "/abs/worktree", "branch": "…",
      "engine": "codex",                                                     codex or agy (the default)
      "checks": [ { "name": "…", "file": "rel/path" },                      the file exists
                  { "name": "…", "file": "rel/path", "absent": "TODO" },    … and does not hold this text
                  { "name": "…", "file": "rel/path", "contains": ["a"] },   … and holds all of these
                  { "name": "…", "changed": "rel/path" },                   git sees it changed or new
                  { "name": "…", "changedGlob": "src/i18n/*.json", "count": 10 } ] } ] }
"""
import fnmatch, glob, http.server, json, os, re, subprocess, sys, threading, time

BRAIN = os.path.expanduser("~/.gemini/antigravity-cli/brain")
TRANSCRIPT = ".system_generated/logs/transcript.jsonl"
VERBS = {"read_file": "reading", "view_file": "reading", "write_file": "writing", "write_to_file": "writing",
         "replace_file_content": "editing", "multi_replace_file_content": "editing", "edit_file": "editing",
         "grep_search": "searching", "search": "searching", "list_dir": "listing", "find_by_name": "finding"}


def read(path):
    try:
        with open(path, errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def changed(tree):
    try:
        out = subprocess.run(["git", "-C", tree, "status", "--porcelain", "-uall"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return []
    files = []
    for line in out.splitlines():
        rel = line[3:].strip().strip('"')
        full = os.path.join(tree, rel)
        try:
            with open(full, errors="replace") as handle:
                lines = sum(1 for _ in handle)
            at = os.path.getmtime(full)
        except OSError:
            lines, at = 0, 0
        files.append({"path": rel, "state": "new" if line.startswith("??") else "changed", "lines": lines, "at": at})
    return sorted(files, key=lambda item: -item["at"])


def holds(check, tree, names):
    if "changed" in check:
        return check["changed"] in names, check["name"]
    if "changedGlob" in check:
        got = sum(1 for name in names if fnmatch.fnmatch(name, check["changedGlob"]))
        want = int(check.get("count", 1))
        return got >= want, f'{check["name"]} ({got}/{want})'
    text = read(os.path.join(tree, check.get("file", "")))
    if not text:
        return False, check["name"]
    if check.get("absent") and check["absent"] in text:
        return False, check["name"]
    wanted = check.get("contains") or []
    if isinstance(wanted, str):
        wanted = [wanted]
    return all(item in text for item in wanted), check["name"]


_conversation = {}


def conversations(run, workers):
    """Each worker's newest conversation: by the marker agy_run.sh puts first in its prompt, else by its worktree's path."""
    name = os.path.basename(run.rstrip("/"))
    for folder in glob.glob(os.path.join(BRAIN, "*")):
        cid = os.path.basename(folder)
        if cid in _conversation:
            continue
        path = os.path.join(folder, TRANSCRIPT)
        head = read(path)[:6000]
        if not head:
            continue
        for worker in workers:
            if f'AGY-WORKER {name}/{worker["key"]}' in head or (os.path.abspath(worker["tree"]) + "/") in read(path):
                _conversation[cid] = (worker["key"], os.path.getmtime(path))
                break
    newest = {}
    for cid, (key, at) in _conversation.items():
        if key not in newest or at > newest[key][1]:
            newest[key] = (cid, at)
    return {key: cid for key, (cid, _) in newest.items()}


def activity(cid, tree):
    steps = fresh = out = cached = 0
    last = thought = model = ""
    prefix = os.path.abspath(tree) + "/"
    for line in read(os.path.join(BRAIN, cid, TRANSCRIPT)).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        steps += 1
        if row.get("type") != "PLANNER_RESPONSE":
            continue
        fresh += int(row.get("input_tokens") or 0)
        out += int(row.get("output_tokens") or 0)
        cached += int(row.get("cache_read_tokens") or 0)
        model = row.get("model") or model
        if row.get("thinking"):
            thought = str(row["thinking"])[:240]
        calls = str(row.get("tool_calls") or "")
        tools = re.findall(r"'name': '([A-Za-z_]+)'", calls)
        paths = re.findall(r"'[A-Za-z]*(?:Path|File)': '\"?([^'\"]+)", calls)
        if tools:
            last = VERBS.get(tools[-1], tools[-1]) + (" " + paths[-1].replace(prefix, "") if paths else "")
        elif row.get("content"):
            last = "writing its report"
    return {"steps": steps, "in": fresh, "out": out, "cached": cached, "last": last, "thought": thought, "model": model}


def codex_activity(run, key, tree):
    """Progress, report and end state of a Codex worker, read from the JSONL that codex_run.sh saves."""
    steps = fresh = out = cached = 0
    last = thought = report = ""
    ended, failure, errors = None, "", []
    prefix = os.path.abspath(tree) + "/"
    for line in read(os.path.join(run, f"out-{key}.jsonl")).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        kind, item = row.get("type"), row.get("item") or {}
        if kind == "turn.completed":
            usage = row.get("usage") or {}
            cached += int(usage.get("cached_input_tokens") or 0)
            fresh += int(usage.get("input_tokens") or 0) - int(usage.get("cached_input_tokens") or 0)
            out += int(usage.get("output_tokens") or 0)
            ended = "finished"
        elif kind == "turn.failed" or kind == "error":
            problem = row.get("error") or row.get("message") or ""
            ended, failure = "failed", str(problem.get("message") if isinstance(problem, dict) else problem)[:300]
        if not item:
            continue
        what = item.get("type")
        if kind == "item.started" or kind == "item.completed":
            steps += kind == "item.completed"
        if what == "command_execution":
            command = str(item.get("command") or "")[:160]
            last = ("running " if item.get("status") == "in_progress" else "ran ") + command
            if item.get("status") == "completed" and item.get("exit_code") not in (0, None):
                last += f" (exit {item.get('exit_code')})"
        elif what == "file_change":
            paths = [str(change.get("path", "")).replace(prefix, "") for change in item.get("changes") or []]
            last = "editing " + ", ".join(paths[:3])
        elif what == "reasoning":
            thought = str(item.get("text") or "")[:240]
        elif what == "agent_message":
            if item.get("phase") == "final_answer":
                report, last = str(item.get("text") or ""), "writing its report"
            else:
                thought = str(item.get("text") or "")[:240]
        elif what == "error":
            errors.append(str(item.get("message") or "")[:300])
        elif what in ("web_search", "mcp_tool_call"):
            last = what.replace("_", " ")
    report = read(os.path.join(run, f"last-{key}.md")).strip() or report
    act = {"steps": steps, "in": max(fresh, 0), "out": out, "cached": cached, "last": last, "thought": thought, "model": ""}
    return act, ended, failure, report, errors


def quota():
    try:
        out = subprocess.run(["agy", "usage"], capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            rows.append({"name": f"{parts[0]} · {parts[1]}", "left": parts[2]})
    return rows


def snapshot(run, manifest, left):
    try:
        alive = subprocess.run(["pgrep", "-fl", "agy .*-p"], capture_output=True, text=True, timeout=10).stdout
        codex_alive = subprocess.run(["pgrep", "-fl", "codex.* exec"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        alive = codex_alive = ""
    name = os.path.basename(run.rstrip("/"))
    talks = conversations(run, [w for w in manifest["workers"] if w.get("engine", "agy") == "agy"])
    workers = []
    for worker in manifest["workers"]:
        key, tree = worker["key"], worker["tree"]
        files = changed(tree)
        names = {item["path"] for item in files}
        checks = []
        for check in worker.get("checks", []):
            done, label = holds(check, tree, names)
            checks.append({"name": label, "done": bool(done)})
        engine = worker.get("engine", "agy")
        act, problems = None, []
        if engine == "codex":
            act, ended, failure, report, problems = codex_activity(run, key, tree)
            act["model"] = worker.get("model") or "codex"
            denied = []
            stream = os.path.join(run, f"out-{key}.jsonl")
            quiet = time.time() - os.path.getmtime(stream) if os.path.exists(stream) else 1e9
            if ended == "finished":
                state = "finished"
            elif ended == "failed":
                state = "stopped: " + (failure or "failed")
            elif not os.path.exists(os.path.join(run, f"out-{key}.jsonl")):
                state = "not started"
            elif "exec" not in codex_alive and quiet > 300:
                state = "not running"
            else:
                state = "running"
            report = report[:2000]
        else:
            result = read(os.path.join(run, f"out-{key}.json")).strip()
            state, report, denied = "running", "", []
            if result:
                try:
                    parsed = json.loads(result.splitlines()[-1])
                    report = str(parsed.get("response") or "")[:2000]
                    denied = [str(item.get("display_name") or item.get("action")) for item in parsed.get("denied_actions") or []]
                    state = "finished" if parsed.get("status") == "SUCCESS" else "stopped: " + str(parsed.get("status"))
                except ValueError:
                    state, report = "stopped", result[-800:]
            elif not os.path.exists(os.path.join(run, f"out-{key}.json")):
                state = "not started"
            elif f"AGY-WORKER {name}/{key}" not in alive and "agy" not in alive:
                state = "not running"
            act = activity(talks[key], tree) if key in talks else None
        workers.append({
            "key": key, "title": worker.get("title", key), "branch": worker.get("branch", ""), "state": state,
            "checks": checks, "files": files[:16], "lines": sum(item["lines"] for item in files),
            "engine": engine, "activity": act,
            "report": report, "denied": denied,
            "error": "\n".join(problems + [read(os.path.join(run, f"err-{key}.log")).strip()[-600:]]).strip(),
            "note": read(os.path.join(run, f"note-{key}.txt")).strip(),
        })
    return {"at": time.time(), "title": manifest.get("title", name), "workers": workers, "quota": left,
            "integrator": read(os.path.join(run, "note-main.txt")).strip()}


def serve(run, port):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=run, **kwargs)

        def log_message(self, *args):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"dashboard: http://127.0.0.1:{port}/", flush=True)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    run = os.path.abspath(sys.argv[1])
    if "--serve" in sys.argv:
        serve(run, int(sys.argv[sys.argv.index("--serve") + 1]))
    left, asked = [], 0.0
    while True:
        try:
            manifest = json.loads(read(os.path.join(run, "workers.json")))
        except ValueError as error:
            sys.exit(f"workers.json: {error}")
        if time.time() - asked > 120 and any(w.get("engine", "agy") == "agy" for w in manifest.get("workers", [])):
            left, asked = quota(), time.time()
        data = snapshot(run, manifest, left)
        with open(os.path.join(run, "status.json.tmp"), "w") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(os.path.join(run, "status.json.tmp"), os.path.join(run, "status.json"))
        if "--once" in sys.argv:
            done = sum(check["done"] for worker in data["workers"] for check in worker["checks"])
            total = sum(len(worker["checks"]) for worker in data["workers"])
            for worker in data["workers"]:
                act = worker["activity"] or {}
                print(f'{worker["key"]}: {worker["state"]} · {sum(c["done"] for c in worker["checks"])}/{len(worker["checks"])} · {worker["lines"]} lines · {act.get("last", "")}')
            print(f"all: {done}/{total}")
            return
        time.sleep(4)


main()
