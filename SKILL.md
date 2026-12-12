---
name: claude-dsa
description: Delegate work to headless OpenAI Codex CLI (`codex exec`, GPT-6.3 Astra High) and Google Antigravity CLI (`agy`, Gemini 4 Neon High) agents as sub-agents, several at once, each on its own package in its own git worktree, with each worker's reasoning, commands and edits streaming live into a Claude Code background task (like a native sub-agent's view) and a progress page in the browser, while Claude designs the split, runs the tests and integrates the result. Also for single delegated jobs (one fix, one module, a read-only investigation or review) handed to one Codex or agy worker. Use this whenever Claude is about to spawn a sub-agent for implementation, refactoring, debugging, test writing or code research and either CLI is installed, and whenever the user asks to use Codex / GPT / Antigravity / agy / Gemini agents as workers or sub-agents, to "派 / 指派俾 codex 或者 antigravity 做", to split a build across them, to spend their ChatGPT or Google AI plan's quota instead of Claude's, or to see what those agents are doing or thinking (CoT, 進度條, 工序, progress, visibility), even when they do not name this skill.
---

# claude-dsa: Codex and Antigravity workers (Different Sub-Agents)

Claude is the lead: it reads the codebase, decides the design, cuts the work into packages, writes each worker's brief, and afterwards tests and integrates everything. Headless agents are the hands, from two engines:

| | Codex (`codex exec`) | Antigravity (`agy -p`) |
|---|---|---|
| Model (passed every time) | `gpt-6.3-astra`, reasoning `high` | `gemini-4-neon-high` |
| Runs commands? | **Yes**, inside its sandbox: writes only under its worktree, the temp folders and `--add-dir`, no network, never asks approval (a refused command just fails) | **No**, every command is auto-denied except what a `permissions.allow` rule names |
| So it suits | work that needs a test loop: logic, refactors, bug hunts, test suites, call-site migrations, read-only investigation and review (`CODEX_SANDBOX=read-only`) | work that is right on a careful read: UI components, copy and i18n, styles, well-specified pure modules, docs |
| Script | `scripts/codex_run.sh` | `scripts/agy_run.sh` |
| Quota | the user's ChatGPT plan | the user's Google AI plan (`agy usage`) |

**Default.** The owner wants sub-agent work to go to these two rather than to Claude's own `Agent` tool wherever they can do it (2026-12-12). So when you would otherwise spawn a Claude sub-agent to write, fix, refactor or investigate code, hand it to a Codex or agy worker instead, and keep Claude for design, briefs, verification and integration. Keep a Claude sub-agent only for what these cannot do: work that needs this conversation's tools (MCP connectors, the browser, the user's accounts) or a judgment the user asked Claude for. With several packages, use both engines, to spread the quota and to put the test loop where it matters: by the table above, and when unsure, alternate.

Three facts shape everything below:

- A worker knows only its prompt. It has none of this conversation.
- Its final message is a claim, not a result. Workers have reported "all tests pass" for tests they could not run, and a Codex worker that did run its tests may have written tests that assert little.
- They spend the user's other quotas, and the user's code goes to those providers' accounts, as it would if the user used the tools themselves. No secrets, credentials or personal details in a brief.

## Before dealing work

1. **Are the CLIs there and signed in?** `command -v codex agy`; `codex login status`; `agy --version`, `agy usage` (quota left, per model family). If the user said a quota is low, say what you see and order the work so that an early stop still leaves something whole.
2. **Can Codex run tools here?** The Homebrew cask of Codex 0.177.3 does not ship `codex-code-mode-host`, and without it every tool call fails (`failed to spawn code-mode host …: host executable was not found`; the run ends "Blocked by a missing Codex execution host" having changed nothing). The npm package (`@openai/codex`) includes it. On the machine this was written on (2026-12-12, the owner approved) it is installed with `npm install -g --prefix ~/.local/share/codex-npm @openai/codex@<version>` and linked as `~/.local/bin/codex`, which comes before Homebrew on `PATH`; the cask stays because another app depends on it. If a Codex worker's feed shows that error, stop and tell the user; installing or switching the Codex build is theirs to approve. `CODEX_BIN` points the script at a different binary.
3. **Is the task worth splitting?** It is when it falls into parts whose files do not overlap and whose meeting points can be written down first. One file everyone must edit, or a design nobody has settled, is not: do that part yourself (or give it whole to one worker), or settle it first. Two to four workers is the useful range; more than four mostly adds integration work.
4. **Understand the code yourself first.** Read enough to name, for each package, the exact files to read (with line ranges where a file is long) and the conventions to follow. A worker that has to explore spends quota finding what you already know.

## Small jobs: one worker, no page

For a single delegated job (fix this failing test, write this module, find where X is computed, review this diff), skip the contract and the page:

1. Make a run directory in the session's scratch space and, for edits, a worktree and branch off the right commit (never the user's main checkout). For a read-only investigation the user's checkout is fine with `CODEX_SANDBOX=read-only`. For **web research**, give each Codex worker an empty folder as its worktree (a non-git folder is fine) and run it with `CODEX_SANDBOX=read-only CODEX_SEARCH=live`: its final message is the report, each 🔎 search shows in the feed. Split a broad question into two or three briefs that do not overlap (for example the facts; the angle for this user), run them together, then check the key facts yourself before reporting.
2. Write `brief-<key>.md` (and `common.md` if the rules below apply), start the script as a background task (see "Watching them think"), and do something else meanwhile.
3. Treat the result as for any worker: read the diff, run the checks yourself, then integrate.

## The base commit: contract and stubs

Workers cannot talk to each other, so what they share must exist before they start.

- Make a branch and worktree for the integration (never the user's main checkout).
- Write the **contract**: one file of shared types and constants that every package imports and nobody but you edits.
- Write a **stub** for every module another package will import: the real signatures, bodies that throw "not built" (or return a refusal). The owning worker replaces the bodies; the others code and write tests against the signatures and mock them.
- Write the plan or spec the briefs point to, if the work needs one, so the briefs stay short.
- Lint the stubs, commit, then cut one worktree and branch per worker from that commit, and install dependencies in each (you will run tests there, and a Codex worker has no network to install them itself).

Give each package a list of files it owns; no file appears on two lists. Shared files that many features touch (i18n catalogs, route tables, docs indexes) go to exactly one package, or stay with you for integration.

## Briefs

A run directory (in the session's scratch space, not the repository) holds everything: `common.md`, `brief-<key>.md` per worker, `workers.json`, and what the scripts write. Use short keys (`a`, `b`, `ui`).

`common.md` is the rules every worker gets. Adapt `references/common-brief.md`; it covers: what the worker may run (it differs per engine: keep the paragraph that applies); edit only your files; the stubs' signatures stand; do the deliverables in order and finish each before the next; the repository's own rules that matter; no secrets; the shape of the final report.

Each `brief-<key>.md` has these parts:

- **Your files**: the exact paths it may write.
- **Read**: the exact files (and line ranges) that show the conventions and the APIs it needs. Say what each is for.
- **Deliverables, in order**: each one a piece of code with its test, most important first, so a run that dies on quota leaves finished pieces. Say what "done" means in checkable terms (the tests to write, the cases they cover, the limits to hold).
- **Commands you may run**, word for word. For Codex: the test and lint commands scoped to its files (it can run anything its sandbox allows, so also say what it must not run: whole-repo builds on a small machine, anything needing the network, git commits). For agy: only commands an allow rule names.
- Anything the worker cannot know: decisions already made, traps you found, numbers to hit.

Write the brief as you would for a capable contractor who has never seen the project. Ask the worker to verify every import and name against the real file before using it, and tell it you will rerun every check and send back what fails.

## Watching them think

Claude Code shows its own sub-agents' work as it happens; a worker on another CLI would otherwise be one silent shell. So both run scripts pipe the CLI's event stream through `scripts/worker_feed.py`, which prints a readable live feed on the task's output:

```
[a 17:50:01] · read_file src/lib/x.ts
[a 17:50:08] 💭 Evaluating numeric edge cases … (the worker's reasoning)
[a 17:50:13] ▶ $ pnpm exec vitest run src/lib/x.test.ts
[a 17:50:20] ✓ exit 0        (last lines of the output underneath)
[a 17:50:21] ✎ update src/lib/x.ts
[a 17:50:30] 💬 Done: … (what it says)
=== RESULT a (codex) · SUCCESS · in … · out … · reasoning …
```

Where the thinking comes from differs:

- **agy**: its real reasoning, read from its transcript under `~/.gemini/antigravity-cli/brain/`. The transcript lags the stream by a few seconds, so a thought can print just after the step it led to.
- **Codex**: `gpt-6.3-astra` publishes no reasoning summary (its model entry lacks `supports_reasoning_summary_parameter`; Codex records `summary: none` and keeps the reasoning encrypted), so there are no 💭 lines. Its 💬 commentary is what shows its thinking: before each step it says what it will do and why, and after a check what it learned. The Codex paragraph of `references/common-brief.md` asks for exactly that, so keep it in the brief. `codex_run.sh` still requests a detailed summary, which shows as 💭 for models that publish one.
- Codex tool errors it only logs on stderr (a patch that did not apply) print as ✗, read live from `err-<key>.log`.

- Start every worker with the Bash tool's `run_in_background`, one call per worker, all in one turn, with a description that names the engine and the package (for example `Codex · 回測引擎` or `agy · 設定頁 UI`). Each then appears in Claude Code's background-task list, where the user opens it to watch that worker's feed live, much as they would expand a Claude sub-agent. Tell the user that once, when the workers start.
- Do not stream the feed into this conversation (no `Monitor` on it, no polling): that spends Claude's tokens on what the user can already see. When a task ends you are told; then read only its tail: `sed -n '/^=== RESULT/,$p' <task output file>`, plus the lines after it (exit, stderr, changed files).
- The raw events stay in `<run>/out-<key>.jsonl`; read them when you need the detail of a step.

## The progress page

For a run of two or more workers, also start the browser page **before** the workers, so the user sees all of them on one screen from the first second.

1. Write `<run>/workers.json` (the format is at the top of `scripts/dsa_status.py`): for each worker its key, `engine` (`codex` or `agy`), a title in the user's language, its worktree and branch, `model` (shown on the card, e.g. `gpt-6.3-astra · high`), and `checks`: one line per thing it must produce, each tied to something a file check can see (a file exists; a stub marker is gone; a name appears; a path shows as changed). The bar is the share of checks that hold, so make the checks the deliverables, in order.
2. Copy `assets/dashboard.html` to `<run>/index.html`.
3. Run the collector in the background: `python3 -I <skill>/scripts/dsa_status.py <run> --serve <port>` (pick a free port; it binds to 127.0.0.1 only). It prints the address.
4. Give the user the address. If you can drive their browser, open it for them and look at it once to confirm it draws.

What the page shows for each worker: the engine, its state, the bar and checklist, what it is doing now and its latest thought, steps and tokens, the files changed with line counts, and after it finishes its own report, any denied actions or errors, and your note. The top shows agy's quota left (Codex has no headless quota command).

Be honest on the page and in chat about what the bar means: files written, not tests passed. Your own findings go on the page through two kinds of note file, which the collector picks up on its next pass: `<run>/note-<key>.txt` (what you found when you checked that worker's output) and `<run>/note-main.txt` (what you, the integrator, are doing now). Keep them current; they are how the user sees the half of the work the workers do not do.

Transcript locations and event formats are the CLIs' internals and may change with a version; when they are not found the feed and the page still show files, checks and state, and the feed prints an event it cannot read rather than dying.

## Running the workers

```bash
<skill>/scripts/codex_run.sh <run> <key> <worktree>      # Codex worker
<skill>/scripts/agy_run.sh   <run> <key> <worktree>      # Antigravity worker
```

**Codex.** `codex_run.sh` feeds `[marker] + common.md + brief` on stdin to `codex exec -C <worktree> -s workspace-write -m gpt-6.3-astra -c model_reasoning_effort="high" -c model_reasoning_summary="detailed" -c approval_policy="never" --json -o <run>/last-<key>.md`. Raw events go to `<run>/out-<key>.jsonl` (the first holds the `thread_id`; `turn.completed` carries token usage), the final message to `last-<key>.md`. On `resume` it runs `codex exec resume <thread>` from the worktree and passes the sandbox again as `-c sandbox_mode=…`: a resumed thread does not keep its sandbox and falls back to read-only (observed 0.177.3: the follow-up could not write). Overrides: `CODEX_MODEL`, `CODEX_EFFORT`, `CODEX_SANDBOX` (`read-only` for review or research), `CODEX_ADD_DIR` (one extra writable folder, for example a lock directory the project's test wrapper writes to), `CODEX_SEARCH` (`live` or `cached`: web search, off by default), `CODEX_BIN`. A worktree that is not a git repository gets `--skip-git-repo-check`. Never add `--dangerously-bypass-approvals-and-sandbox` unless the user asks for it by name, and say what it allows before you do. The script passes model and effort every time so a changed default in `~/.codex/config.toml` cannot slip through.

**Antigravity.** `agy_run.sh` prefixes the prompt with a marker (so the page can find the conversation), runs `agy -p … --mode accept-edits --output-format stream-json --model gemini-4-neon-high`, and leaves the raw stream in `<run>/out-<key>.jsonl` and the final result in `<run>/out-<key>.json` (`conversation_id`, `status`, `response`, `usage`, `denied_actions`). `AGY_MODEL` picks another model (`agy models` lists them; `gemini-4-carbon-high` is the stronger alternative the owner accepted for quality-critical rounds), `AGY_TIMEOUT` (default `3600s`) bounds a run. Do not rely on the CLI's own default model: it is whatever the user last chose interactively. The feed's first line names the model the run started on; say it in the report.

- agy's command rule: `permissions.allow` in `~/.gemini/antigravity-cli/settings.json` takes entries such as `command(pnpm exec vitest run)`, matched word by word as a prefix (each part of a `&&` or pipe chain must match on its own; deny beats allow). Headless runs honour it (observed 2026-12-08, agy 1.5.25). Adding or widening a rule changes the user's settings, so ask first and name the exact commands. Read the file before relying on it. `--dangerously-skip-permissions` is off limits unless the user asks for it by name.

While they run, do the integration work that is yours and touches no worker's files. Do not poll; each task's end is announced to you.

## When a worker finishes

Its report is unverified. For each one:

1. Read the tail of its task output (from `=== RESULT`): status, tokens, final message, stderr, changed files. For Codex also note any ✗ commands in the feed; for agy any ⛔ denied action (it tried to run something; check what it left half done) and the report's list of doubts.
2. `git status` and read the diff in its worktree. Check it stayed inside its files.
3. Run its tests, the linter and whatever typecheck is cheap, yourself, one worker at a time if the machine is small. Read the code as a reviewer would, not just the test results.
4. Write what you found to `note-<key>.txt`.
5. If something fails and the quota allows, send it back: write the failures (the exact output, trimmed, and what you want changed) to `<run>/followup-<key>.md` and start the same script with `resume` as the fourth argument (again in the background), which continues that worker's own conversation or thread. Small fixes are often cheaper to make yourself; say in your final report which you made.
6. Commit the package on its branch once it passes.

Then merge the branches into the integration branch, replace nothing by hand that a merge can do, run the project's full checks there, and only then call it built.

## When the quota runs out, or a worker dies

A worker that stops with an error, an empty response or a quota message has still left files. Stop dealing new work to that engine, check and keep what is whole, and tell the user plainly, per package: finished and tested, written but failing, half written, not started. If one engine is out and the other is not, offer to move the unstarted packages across. Do not quietly finish the rest yourself if the user asked for the workers to do it; ask, or follow what they said about that.

## Reporting to the user

Say separately what the workers wrote (and on which engine and model), what you checked and how, what you fixed yourself, and what was not run. Give the address of the progress page while the run is live, and stop the collector (and say so) when the run is over. Remove the worker worktrees only when their branches are merged or the user says to.

## Things to keep in mind

- A brief is the whole of what a worker knows. If you cannot write a clear one for a package, the package is not ready to hand off.
- Parallel workers spend quota in a burst. If a quota is small, say what you expect before starting, and prefer fewer, more important packages.
- Tell workers never to read `.env*` files. A Codex worker can run commands, so its brief also says what it must not run (anything touching production, deploys, real orders, the network).
