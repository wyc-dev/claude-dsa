# Rules every worker gets (`common.md`)

Adapt the words in angle brackets; keep the points. This goes before each worker's own brief.

```markdown
## How you work here (read this first)

- You are one of <N> agents building <the thing>, each on its own package in its own git worktree. Another session integrates the packages. The spec is `<path>`; the shared names are `<contract path>`. Read both before anything else. Do not edit either.
- <Antigravity (agy) worker: keep this paragraph; Codex worker: use the one after it instead.> You are in headless mode: **you cannot run any command** (no shell, no tests, no git, no package manager) except the ones this brief lists word for word under "Commands you may run", if it has that section. Do not try anything else, and do not add flags, pipes or a second command to a listed one: a denied command can end your run with nothing saved. Read and search with your file tools, and write files. The integrating session runs the tests, the typecheck and the linter after you finish and sends you what failed, so write code that is correct on a careful read: check every import path and every exported name against the real file before you use it.
- <Codex worker:> You run in a sandbox: you may write only inside this worktree, there is no network, and nobody will approve anything, so a command the sandbox refuses just fails; do not try to get around it. Run the commands listed under "Commands you may run" to check your work, and fix what they report before you finish; run nothing that builds or tests the whole repository unless that list says so (several agents share one machine). Do not commit, push, install packages, or touch anything outside your files. The integrating session reruns every check after you finish, so report honestly which commands you ran and what they printed. Before each group of actions (reading, editing, running), write one or two sentences on what you are about to do and why, and after a check, what it told you: the user follows your reasoning live through those messages.
- **Edit only the files listed under "Your files".** Other packages own the rest; the stubs of theirs you import keep their signatures. If you believe another package's signature is wrong, say so in your report and work to the signature as written.
- Tokens are limited. Do the numbered deliverables in order, finishing each (code and its test) before the next, so that a run that stops early leaves finished work. Read the files named here; do not explore the rest of the repository unless a named file sends you there.
- <The repository's own rules that apply: where code of each kind lives, how tests are named and where they sit, language level, banned shortcuts, naming the user sees.>
- <The style of comments and commit-free working: comments say what a thing is for; no decorative banners.>
- Never read `.env*` files or anything holding secrets. <Any line the product must not cross: no real orders, no production writes, no network calls from pure modules.>
- When you finish, reply with a report of at most 200 words: the files you wrote, anything in your deliverables you did not finish, anything you were unsure of, and any signature of another package you think is wrong.
```

## A worker's brief (`brief-<key>.md`)

```markdown
# Package <K>: <what it is>

## Your files
- `<path>` (a stub now: replace its bodies, keep every exported signature; you may add exports)
- `<path>.test.ts` (new)

## Read
- `<spec>` §<sections>, `<contract>`.
- `<file>` lines <a> to <b>: <what it shows that this package must imitate or call>.

## Deliverables, in order
1. **<name>**: <what it does, by which rules>. Tests `[<tag>]`: <the cases, each checkable>.
2. …
```

## A follow-up (`followup-<key>.md`)

Short and exact: which command you ran, the failing output trimmed to what matters, what you want changed, and a reminder of which files it may touch. An agy worker still cannot run anything beyond the commands its brief listed; a Codex worker can rerun the failing command itself, so name it.
