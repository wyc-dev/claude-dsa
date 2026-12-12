# claude-dsa

**Different Sub-Agents for Claude Code.** A [Claude Code](https://claude.com/claude-code) skill that lets Claude hand its sub-agent work to *other* coding agents: headless **OpenAI Codex CLI** (`codex exec`, GPT-6.3 Astra High) and **Google Antigravity CLI** (`agy`, Gemini 4 Neon High). Claude stays the lead: it designs, briefs, verifies and integrates. Codex and Antigravity do the implementation, in parallel, each in its own git worktree, and you watch them think.

I built it to ship [MATS](https://app.mats.trading), a 24/7 AI trading platform, as a solo founder: the implementation tokens come out of the ChatGPT and Google AI plans, Claude's tokens go to design and review, and nothing merges until Claude has checked it.

## How it works

```
                         Claude (lead)
     reads the code · designs the split · writes contract + stubs
     one brief per worker · reruns every test · reviews · merges
                               │
          ┌────────────────────┼────────────────────┐
          ▼                    ▼                    ▼
    Codex worker          Codex worker         agy worker
    gpt-6.3-astra·high    gpt-6.3-astra·high   gemini-4-neon-high
    sandbox: may run      sandbox: may run     edits files; commands
    tests in its tree     tests in its tree    only via allow rules
          │                    │                    │
          └──── live feed: one Claude Code background task each ────┘
                 💭 reasoning · ▶ commands · ✎ edits · 💬 replies
                               │
                 progress page on 127.0.0.1 (all workers at once)
```

1. **Pick the engine per package.** Codex runs commands inside its sandbox (writes only in its worktree and temp folders, no network, never asks for approval), so it gets the work that needs a test loop: logic, refactors, bug hunts, test suites, investigations and reviews. Antigravity's headless mode denies commands, so it gets work that is right on a careful read: UI, copy and i18n, styles, well-specified pure modules, docs. With several packages, Claude uses both, which also spreads the quota.
2. **Contract and stubs first.** Workers cannot talk to each other, so Claude commits one file of shared types and a stub for every cross-package module (real signatures, bodies that throw "not built"). Each worker gets its own branch and worktree from that commit and a list of files it owns; no file is on two lists.
3. **Briefs.** Each worker gets `common.md` (the rules) plus its own brief: its files, exactly what to read, deliverables in order with checkable "done" criteria, the commands it may run, and the decisions it cannot know.
4. **Watch them think.** Claude's own sub-agents show their work as it happens; another CLI would be one silent shell. `scripts/worker_feed.py` turns each CLI's event stream into a readable live feed on its background task, so you open the task in Claude Code and see the worker reason, run and edit:

   ```
   [a 17:49:55] ● agy started · gemini-4-neon-high · conversation deff63aa-…
   [a 17:50:01] · read_file add.mjs
   [a 17:50:07] ✎ edit_file add.mjs
   [a 17:50:08] 💭 Evaluating numeric edge cases reveals standard IEEE 754 handling …
   [b 17:52:10] ▶ $ pnpm exec vitest run src/lib/x.test.ts
   [b 17:52:19] ✓ exit 0
   [b 17:52:40] 💬 Done: …
   === RESULT b (codex) · SUCCESS · in … · cached … · out … · reasoning …
   ```

   Antigravity's 💭 lines are its real reasoning, read from its own transcript. GPT-6.3 Astra keeps its reasoning encrypted and publishes no summary, so a Codex worker is briefed to narrate instead: before each step it says what it will do and why (💬), and tool errors it only logs on stderr show as ✗. Models that do publish summaries show them as 💭. Claude does not stream the feed into the conversation (that would spend its tokens on what you can already see); it reads only the `=== RESULT` block when a worker ends.
5. **Progress page.** For runs with several workers, `scripts/dsa_status.py` serves `assets/dashboard.html` on `127.0.0.1`: per worker, its engine, checklist, current step and latest thought, steps and tokens, changed files, errors, its final report and Claude's verification notes, plus Antigravity's quota left.
6. **Verify, don't trust.** A worker's "all tests pass" is a claim. Claude reads each diff, reruns the tests, linter and typecheck itself, writes what it found onto the page, and sends failures back to the same conversation or thread (`resume`) before merging.

It also handles **single jobs** (one fix, one module, "find where X is computed", "review this diff") with one worker and no page.

## Requirements

- Claude Code
- At least one of:
  - **Codex CLI**, signed in (`codex login status`). Built against 0.177.3. Note: the Homebrew cask of 0.177.3 does not ship `codex-code-mode-host`, and without it every tool call fails ("Blocked by a missing Codex execution host"). The npm build includes it. To keep the cask (other apps may depend on it) and still use the npm build: `npm install -g --prefix ~/.local/share/codex-npm @openai/codex` and `ln -s ~/.local/share/codex-npm/bin/codex ~/.local/bin/codex` (with `~/.local/bin` ahead of Homebrew on `PATH`), or point `CODEX_BIN` at it.
  - **Antigravity CLI** (`agy`), signed in. Built against 1.5.25–1.5.29.
- Python 3 and git
- A git repository to work in

## Install

```bash
git clone https://github.com/wyc-dev/claude-dsa ~/.claude/skills/claude-dsa
```

Claude Code loads it from `~/.claude/skills/`. It triggers when Claude is about to spawn a sub-agent for implementation, refactoring, debugging, tests or code research, and when you ask it to use Codex / GPT / Antigravity / Gemini agents as workers, to split a build across them, to spend those plans' quota instead of Claude's, or to see what they are doing or thinking.

Examples:

> Build the export feature with Codex and Antigravity workers: API and tests on Codex, the settings UI on agy. Show me the progress page.

> 派俾 codex 搵出點解呢個 test 間中 fail，唔好改 code，淨係報告。

## Configuration

| Variable | Default | What it does |
| --- | --- | --- |
| `CODEX_MODEL` | `gpt-6.3-astra` | Codex model, passed on every run |
| `CODEX_EFFORT` | `high` | Codex reasoning effort |
| `CODEX_SANDBOX` | `workspace-write` | `read-only` for review and research jobs |
| `CODEX_ADD_DIR` | none | One extra writable folder (e.g. a lock directory your test wrapper writes to) |
| `CODEX_SEARCH` | off | `live` or `cached`: lets a Codex worker search the web (research jobs) |
| `CODEX_BIN` | `codex` on `PATH` | A different Codex binary |
| `AGY_MODEL` | `gemini-4-neon-high` | Antigravity model, passed on every run (`agy models` lists ids) |
| `AGY_TIMEOUT` | `3600s` | Bound on one Antigravity run |

Models are always passed explicitly: each CLI's own default is whatever you last picked interactively, so it is never relied on.

Antigravity workers can run specific commands (tests, lint) if you add `permissions.allow` rules such as `command(pnpm exec vitest run)` to `~/.gemini/antigravity-cli/settings.json`; Claude asks before adding any.

## Files

| Path | What it is |
| --- | --- |
| `SKILL.md` | The skill: choosing the engine, splitting work, contract and stubs, briefs, the live feed, the progress page, running, verifying, reporting |
| `references/common-brief.md` | Templates for `common.md` (per engine), a worker brief and a follow-up |
| `scripts/codex_run.sh` | Runs one headless Codex worker in its worktree (`start` or `resume`, re-applying the sandbox on resume) |
| `scripts/agy_run.sh` | Runs one headless Antigravity worker in its worktree (`start` or `resume`) |
| `scripts/worker_feed.py` | Turns either CLI's event stream into the live feed and saves the raw events |
| `scripts/dsa_status.py` | Collector and local server for the progress page; reads `workers.json`, writes `status.json` |
| `assets/dashboard.html` | The progress page (English and Traditional Chinese, light and dark) |

## Limits and safety

- No permission bypasses: Codex runs in `workspace-write` with `approval_policy="never"` (refused commands fail, they are not escalated); `--dangerously-bypass-approvals-and-sandbox` and agy's `--dangerously-skip-permissions` are never used unless you ask for them by name.
- The progress bar measures files written and checks met, not tests passed. Claude's notes on the page say what was actually verified.
- The page binds to `127.0.0.1` only and reads the worktrees; it writes nothing but `status.json`.
- Event formats and transcript locations are the CLIs' internals and may change between versions; the feed prints an event it cannot read instead of dying, and the page still shows files, checks and state.
- Your code goes to your OpenAI and Google accounts as it would in your own use. Briefs must not contain secrets or personal details, and workers are told never to read `.env` files.
- Parallel workers spend quota in a burst; with a small quota, run fewer, more important packages.

## License

MIT. See [LICENSE](LICENSE).
