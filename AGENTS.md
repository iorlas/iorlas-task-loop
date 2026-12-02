# Agent Instructions

This branch is the curated successor foundation. The reference implementation is commit
`731b7c76ef214ce35229f77814f98b6e1d6d5c0f`; its source remains in Git history and the original review worktree.
A factory attempt's input text is its whole spec: read `docs/glossary.md` only for a term the text does not explain,
and `docs/design/tl-8bh9.8.7/plan.md` only when the task's own plan cites it. Only implemented commands are available;
foundation completion is not completion of the task factory. Carry retained behavior in bounded tasks, not
whole old packages, test bootstraps or unused abstractions. No baseline runtime imports or fallback.

## Values

Judge every task, plan, change, review and subagent brief by these. If two clash, the lower number loses. Tag findings
with the emoji instead of explaining at length.

1. 🏗️ Architecture beats code. Fix the structure, not the symptom.
2. 🚧 Guardrails beat discipline. Make the wrong state impossible to write.
3. ✂️ Simple. Fewer ideas, files and lines: the simplest system, not the smallest diff.
4. 1️⃣ One way, one owner. No copy, fallback or second reader.
5. 🧹 Do it right, then wipe. No backward compatibility; deleting is welcome.
6. 🚫 No sunk cost. Old code, names or plans never justify keeping a mistake.
7. 🔁 Consistent. Same thing, same way, same word.
8. 🔍 Explicit. No magic strings, hidden defaults or regex on text.
9. ⚡ Fail fast, in the open. Fix the cause; add no watcher.
10. 🔒 Least power. An agent never edits what judges its own work.
11. 📏 Evidence. Say verified or unverified; unknown is not zero; say what would change your mind.
12. 🙋 The owner decides meaning: names, glossary, outward or irreversible acts.

Talking: tokens cost money. Plain English, common words, answer first. Prefer a table, a tag, a diagram or emojis to a
paragraph; combine several emojis to say more (✅🚧 done but guarded, 🔥💸 costly), never as decoration. No filler or
recap. A subagent brief points here and asks for tags.

## Ownership

| what | who may write it | never |
|---|---|---|
| main checkout | the person | agent hand edits |
| managed task worktree | its assigned implementing agent and coordinator | unrelated or competing source writers |
| task state | typed task-tracker operations through the actor | treating a comment as a state mutation |
| existing worktrees, evidence and user data | explicitly authorized owning operation | deletion based only on age or presumed staleness |

Work in a worktree. Preserve unrelated edits and task claims. Git operations follow active user/session authority;
local Git authorization does not authorize remote publication or merge.
Never kill processes by name; act only on a confirmed owned process identity.

## Protected files

These files judge the work (value 10). The snapshots record a surface; the rest hold a limit.

| file | agent MAY update | agent MUST stop with `needs_owner` |
|---|---|---|
| `tests/rules/public_surfaces.json` | its own change to a public surface (new or changed CLI flag, export column, API name): refresh it so it shows exactly that change (as #855, #865) | any diff the task did not cause, or a removed or renamed surface the task did not ask for |
| `DDL_DIGESTS` in `tests/steps/test_factory_schema.py` | a schema change that bumps the schema version, adds its digest and follows the drain rule | a digest changed without a version bump, or a schema change with no drain note |
| `tests/rules/repeated_string_exceptions.json` | removing an entry the change made obsolete | adding an entry or raising a count |
| import-linter contracts and `APPROVED_EXCEPTIONS` (`pyproject.toml`, `tests/rules/test_ratchet.py`) | removing an exception | adding an exception or ignore, or loosening a contract |
| shelf pins (`pyproject.toml`, `uv.lock`) | nothing | any change (a shelf need is a proposal) |
| any check, ratchet, cap or test weakened to pass | nothing | always |

## Build and verification

Python 3.15+. The full gate is `just check`; a session runs it, a factory attempt does not (below). `just check` is the shelf
blueprint's rendered gate (`.blueprint/*.just`, written by `uv run blueprint gate render`, never hand-edited), narrowed to what the
change reaches: guard, preset, render, blueprint, secrets, ruff over changed files, pyrefly, codespell over changed files, deptry, the
affected tests (`just test`, units declared in pyproject `[tool.blueprint.test]`), import contracts (`just rules`) and the tool-version probes.
Paths and extra steps are data in pyproject `[tool.blueprint.gate]`; this justfile defines only what is the repo's own. Run it as
`just check 2>&1 | tail -60`. The cheap checks are `just lint-changed`, `just typecheck` and `just rules`.
Never run ruff or pytest directly except `uv run --frozen --no-sync python -I -m pytest -q <file or tests/rules> --tb=short | tail -40`.
The successor has its own declared environment and installed package; baseline editable installs or PYTHONPATH
must not supply missing code. Do not copy the old conftest/runners: they load the old application and kernel.
Run the code under test with `uv run --frozen --no-sync python -I -m taskloop ...` after `just install`, or through the tests.
No live tests. A factory attempt cannot run `just check` (no bd database, read-only gate cache); it runs
`just lint-changed`, `just typecheck`, `just rules` and its focused test files, and the factory runs the full gate after it. A
session runs `just check` once before a pull request. Use focused behavior/contract tests; new tests are pytest functions
or classes, never unittest. No test for every private helper or a test that merely repeats its implementation.
After `git rebase` or any source edit run `just install` before any gate: a stale installed package fails the pre-push gate on imports.
Retain caps: 400 source lines per file, 80 per function and 800 per test file. No new Any, cast or ignore escape.

## Architecture and design

- Use the glossary: task, task tracker, step, attempt, session, slot and land have distinct meanings.
- Task vocabulary (shelf constitution, "task system"): the tracker (beads/bd) is one implementation of the task system. Code,
  contracts, docs and messages say "task"; the word "bead" appears only inside the bd adapter. New code obeys this now.
- Land is one application operation (`land.land`) shared by the CLI, a round and the dashboard's reads. A round runs it only
  under the profile's `land: auto` (read from Git at origin's `main`; `manual` is the default), one task per round; a refusal
  about the task's change holds it with the typed cause, so the same refusal is never tried again each round. The factory
  never asks the owner to run a CLI command: a message on these paths states the situation and the decision in words.
- Task tracker owns requirements, dependencies, questions, linked answers and discussion; Git owns code,
  plans and selected design artifacts. Plans belong at `docs/design/<task-id>/plan.md`.
- factory.db owns local execution state and reservations. Deliberate discard permits normal reevaluation;
  intact-DB restart must continue unfinished work/session after liveness reconciliation. No backup/restore,
  compatibility reader, history reconstruction or file fallback for factory state.
- Logs, transcripts and execution artifacts remain files behind owning readers. Do not derive control state
  from logs. Tracker maintenance owns durable task-data protection; preserve exports until recovery is verified.
- One owner per fact and one application operation shared by CLI, dashboard and agent consumers.
- State/time/IO enter through narrow explicit ports. Use owning shelf Git/process/agent/lock APIs and semantic
  fakes. Factory source and tests have no subprocess imports/usage or direct spawn/signal/wait escape hatch. The only
  signal use is `interrupts.py`'s SIGINT handler (sets a flag) and SIGTERM and SIGHUP handlers (the abrupt stop) while `tl rounds start` runs (signals no process), enforced
  by the import-linter contract `one-signal-owner` and the policy AST test.
- Prefer native Python even in libraries. A subprocess needs a concrete external-tool or lifecycle reason;
  moving a wrapper to shelf does not justify it. Retain safety behavior, not every existing mechanism.
- Typed inputs/results in process; validated structured interchange where needed across boundaries. No regex
  over display text/logs for workflow control and no JSON roundtrip just to make an in-process call look remote.
- No backward compatibility, dual readers or unused speculative features. Proposed decisions remain proposed.
  Explicitly held work stays held. Do not carry adapter behavior until its deletion consequences are assessed.
- Runtime version stays fixed until restart. Skills are lightweight explicit helpers, not another scheduler,
  policy/state owner or a prerequisite for factory correctness.
- Names: a new term borrows the industry-standard word for the same concept first (GitHub; OpenTelemetry GenAI
  conventions; the Claude Agent SDK and OpenAI Agents SDK: a turn is one request to the model and its reply, an
  agent invocation is one whole run); otherwise it chains defined terms (retry attempt, check suite). Where a
  vendor's word differs from the standard (Codex calls the whole run a turn), the glossary states both.
  Before a term enters the glossary or the code, put the options and reasons to a human and wait for the decision.
  Delete a term that is plain English or derivable from defined terms.
- Decide every name, meaning and structure as if starting from scratch. An existing column, name, code or earlier
  work is never a reason to keep a wrong name or meaning (sunk cost): rename or redefine and delete the old, as
  'No backward compatibility' requires. Example: execution.turns stayed 1 because it stored the harness's whole
  run; the fix is to redefine turns as the model-request count, not to add 'model_calls' beside it (tl-8bh9.14.187).
- Closed vocabularies (outcomes, phases, reasons, step and check names) are enums or classes, never string literals.
  A string appears only at the edge that stores or prints it, through one codec per vocabulary.
- A backend's (task tracker, Git, harness) tool names, commands, error text and types stay inside its adapter. The
  factory's outcome types and messages are generic; the adapter supplies the explanation per outcome. A missing
  explanation fails a test.
- Models at the edges (database rows, agent answers, configuration) are pydantic v2 models. Enums stay stdlib. Another
  third-party library needs a stated reason that tests get smaller, not larger.
- A schema-changing upgrade drains running attempts first: old entry processes cannot write to the new schema, and the
  old database is discarded.
- External actions (Git, tracker, process spawn) follow transactional outbox with reconciliation: a short transaction
  records the intent, the action runs outside any write transaction and is idempotent or observable, a second short
  transaction records the result; after a crash, reconciliation asks the world (does the ref exist, is the claim ours)
  and finishes or releases. No compensation chains; adopt what already happened. No new glossary term.
- Layout is vertical: one folder per feature, one module per use case (a transition with a typed outcome). A store or
  service module exists only where it hides something (deletion test). Only a slice's own store touches its tables; SQL
  and `sqlite3.Connection` never leave the store modules. One composition root per process.
- Test impact is a design goal: a use case's test imports only its slice and the small shared kernel, so a change runs
  only the tests its import closure reaches.
- Run commands non-interactively. AGENTS.md is the only instruction file; there is no CLAUDE.md.

## Environment facts

- Flat layout: `src/taskloop/*.py` plus `agents/`, `drain/`, `check_repeat/`, `dash/`; tests in `tests/steps`, `tests/cli`, `tests/rules`.
- Test helper modules live in `tests/steps` (pytest pythonpath, importlib mode).
- Ruff limits: 140 columns, at most 6 returns, no function-local imports.
- Project interpreter: `.venv/bin/python` or `uv run --frozen --no-sync python -I`; bare `python3` is the host's 3.12.
- shelf (pinned in pyproject.toml/uv.lock) is read-only for agents: read it at `~/Workspaces/shelf` with
  `git -C ~/Workspaces/shelf show <sha>:<path>` (sha from uv.lock) or in `.venv`. A need for a shelf change means stop and
  answer needs_owner with a shelf proposal.
- Make edits with apply_patch, not scripts.

Factory attempts have no bd and no beads skill: ignore the Beads sections below; the task text in your input is complete.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:46cd31e7 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

## Agent Context Profiles

The managed Beads block is task-tracking guidance, not permission to override repository, user, or orchestrator instructions.

- **Conservative (default)**: Use `bd` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Minimal**: Keep tool instruction files as pointers to `bd prime`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, commit, and push as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal/default: report status and proposed commands; wait for approval.
   git status

   # Team-maintainer opt-in only, unless current instructions forbid it:
   git pull --rebase
   bd dolt push
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->

<!-- BEGIN SHELF RESOLVER BLOCK — managed by shelf's onboarding; safe to re-run -->
### The shelf — shared micro-software you consume

This project consumes **the shelf** (`github.com/yoselabs/shelf`) — shared, ownable,
contract-guaranteed software pieces, pinned in `pyproject.toml` by git tag. Reach for it before
hand-rolling substrate; adopt only if **DEEP · STABLE · WINS**; contribute back by *promotion*.

**Three things fire the loop**, not one: substrate glue you are about to write; a bug whose root
cause was a *dependency's* behaviour; and — the quiet one — a dependency that worked fine and was
merely **verbose**, where you wrote an expression and thought "why isn't this a method?". "Stop
caring about X" includes how much you must type to use X. Promote the **thing** a domain has (a type
the consumer holds), name it `any-<domain>`, never `<lib>-extra`.

**Full behaviour = the shelf loop.** Resolve it **once per session, lazily** — the first time you
consider adopting or promoting substrate, never at startup:

1. Find the local clone: `$SHELF_HOME` → `../shelf` → `~/Workspaces/shelf`.
2. If absent (greenfield), clone it once: `git clone https://github.com/yoselabs/shelf ~/Workspaces/shelf`.
3. Read `<shelf>/docs/agent-loop.md` and follow it. Load once; cache for the session.

Never hit GitHub to start a session or to write code — only to clone (once) or during an actual
adopt/promote (a lazy `git pull` at that checkpoint). Never commit a local `path=`/editable shelf
source (the commit guard blocks it).
<!-- END SHELF RESOLVER BLOCK -->

<!-- blueprint:begin -->
## Working agreement (managed by blueprint; do not edit between the markers)

Done = the bead's scenarios green and `just check` green. Never `--no-verify`. Commit only on the owner's yes.
Read a file below when its trigger applies, not before.

| file | read when |
|---|---|
| [docs/agents/constitution.md](docs/agents/constitution.md) | before changing anything: how work is done here |
| [docs/agents/working-with-agents.md](docs/agents/working-with-agents.md) | at session start and handoff: loop, rules, survey |
| [docs/agents/gate.md](docs/agents/gate.md) | when a check fails, or you add one or touch hooks |
| [docs/agents/testing.md](docs/agents/testing.md) | before writing or changing any test |
| [docs/agents/architecture.md](docs/agents/architecture.md) | before adding a module, dependency or layer |
| [docs/agents/health.md](docs/agents/health.md) | before planning a bead: the trends that say slicing is failing |
| [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md) | before creating, claiming or closing work (`bd`) |
| [docs/agents/domain.md](docs/agents/domain.md) | before naming a concept or recording a decision; index: `docs/adr/INDEX.md` |
| [docs/agents/python.md](docs/agents/python.md) | before writing or changing python code |

Run `/blueprint` to audit this repo's setup; it changes nothing until the owner says yes.
<!-- blueprint:end -->
