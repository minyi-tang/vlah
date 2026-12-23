# Agent guidelines

These rules apply to every coding agent working in this repository, including Copilot, Claude Code, and Codex. `CLAUDE.md` is a symlink to this file.

## About VLAH

VLAH runs many LLM agents on one hard optimization problem, where the only trustworthy judge is slow and scarce. The bet (H1) is that agents who share as they go beat the same agents working in isolation and merged the same way, with the same time and the same judge budget.

**Where we are:** the Foundation (#4), the 13 Wave-1 components (#11–#23) and the local infrastructure track Wave L (#127–#131: Docker, kind, the blackboard over HTTP, Redis, the `infra` tests) are done, and real runs work end to end on one machine, in containers and on kind. Wave 2 (#117–#124) has two tracks: Track A (#117–#121) makes every component work on a real problem and comes first (#119–#121 done; #117, #118 open); Track B (#122–#124) leads to the H1 comparison on the testbed (#122, #123 done; #124 open). #132 (scale, the H12 check) is Wave L's last issue and is open. A 12-worker run with LLM workers in containers has finished cleanly; #169 (the quickstart on a clean machine) is the alpha exit. The README's "Status" section has the current state, and [docs/field-notes.md](docs/field-notes.md) has what each real run showed. The testbed (#10) is the herd's guardrail and semi-CI. The plan is the roadmap, #3.

## Start here

0. **Claim it first.** If the issue already has the `in-progress` label, someone else has it: pick another, or ask. Otherwise add the label and comment with your branch name before you write any code.
1. Find **your issue**. Its "Start here" block gives:
   - what it's blocked by;
   - your branch name;
   - the issue to close;
   - the exact tests that must pass.
2. Read the issue completely. It quotes the spec you need. For full context, see the English specs in `docs/spec/` (index: `docs/spec/README.md`; the Chinese originals are in `docs/spec/zh/`).
3. Read `docs/interfaces.md` and your package's `api.py` once they exist. They are authoritative over the issue text. In particular, the issue sketches use short parameter names; `api.py` follows [docs/coding_style.md](docs/coding_style.md) (`merged_commit`, not `mc`).

## Coding style

Before writing, modifying, or reviewing code, read and follow [docs/coding_style.md](docs/coding_style.md).

## Lint

Before every commit, run `pre-commit run --all-files` and fix every failure. [CONTRIBUTING.md](CONTRIBUTING.md#set-up-lint) explains the checks.

- Never skip or weaken a check to get it to pass: no `--no-verify`, no `SKIP=`, and no edits to `.pre-commit-config.yaml`, `scripts/check_*.py` or the lint and type settings in `pyproject.toml` unless that is the task.
- A comment that switches a check off, such as `# noqa` or `# type: ignore`, is for a rule that is wrong for that one line. Give the code and the reason, and list each new one under Open Questions in the pull request.
- Fix violations of the custom checks by hand. Don't run `scripts/check_leading_underscore.py --fix` (it misses callers in other files), and use `else: pass` only when the other branch really does nothing.
- When `scripts/check_unused_contracts.py` reports a setting or contract member, connect it. If a later pull request will do that, or the script can't see the use, you may add it to `KNOWN_EXCEPTIONS` in that script instead. Give the reason, and the issue if there is one.

## Commands

```bash
uv sync                                    # install, including dev tools
uv run pre-commit run --all-files          # lint and format: black, isort, ruff, autoflake, repo checks
uv run pyright                             # types in vlah, tests and scripts (strict on vlah/core/types and vlah/ports)
uv run pytest                              # default selection: -m "not slow"
uv run pytest --cov                        # the same, with line and branch coverage; CI's coverage job enforces a floor on the total
uv run pytest -m "l0 and <component>"      # your L0 assertions, e.g. -m "l0 and queue"
uv run pytest -m smoke                     # must stay green on every PR
uv run pytest -m slow                      # long or real-time tests, run on purpose; some start real model sessions if a model CLI is installed
uv run pytest -m slow tests/e2e            # a scripted herd through vlah run: about three minutes, no model
uv run pytest -m infra                     # the local track's stack tests; need Docker (kind for the Kubernetes ones)
```

Component markers: `blackboard indexer queue eval router tools executor harness integrator budget runtime egress cli`.

## Layout and ownership

**Edit only what your issue owns.** Paths are under the package folder `vlah/` unless they say "repo root".

| Path | Owner |
|---|---|
| `core/types/`, `ports/`, `arms/config.py`, every `api.py`, `adapters/memory/`, `testing/` | **Foundation** (#4–#9): frozen contracts |
| `core/blackboard/`, `adapters/store/git/` | W1-01 #11 |
| `core/indexer/`, `adapters/store/sqlite_vec/`, `adapters/model/embed_local/` | W1-02 #12 |
| `core/queue/`, `adapters/store/redis/` | W1-03 #13 |
| `core/eval/`, `adapters/signal/testbed_http/` | W1-04 #14 |
| `core/router/` | W1-05 #15 |
| `tools/` | W1-06 #16 |
| `adapters/executor/local/` | W1-07 #17 |
| `adapters/harness/claude_code/`, `core/worker/`, `prompts/worker/` | W1-08 #18 |
| `core/integrator/` | W1-09 #19 |
| `core/budget/`, `core/stop/`, `core/metrics/` | W1-10 #20 |
| `runtime/`, `arms/` (except `config.py`) | W1-11 #21 |
| `adapters/executor/sandbox/` | W1-12 #22 |
| `cli/`, `core/problem/`, `adapters/human/cli/`; `examples/` (repo root) | W1-13 #23 |
| `spikes/checkpoint/`, `docs/spikes/h11.md` (repo root) | S-01 #24 |
| `roles/critic/` | W2-05 #121 |
| `roles/` (other roles) | later waves (no issues yet) |
| `experiment/` | W2-08 #124 |
| `adapters/signal/command/` | W2-01 #117 |
| `adapters/store/sqlite/` | W2-04 #120 |
| `examples/testbed-sched/` (repo root) | W2-07 #123 |
| `testing/scripted_worker.py`, `testing/boundary.py`, `adapters/harness/scripted/`; `deploy/worker/`, `tests/infra/conftest.py` (repo root) | L-00 #127 (coordinating session) |
| `adapters/executor/docker/`, `adapters/executor/sandbox/container_egress.py` | L-01 #128 |
| `adapters/store/git_http/`, `runtime/stack_assembly.py`, `runtime/stack.py`, `cli/stack.py`; `deploy/compose/` (repo root) | L-02 #129 |
| `adapters/store/redis/` (from Wave L on) | L-03 #130 |
| `adapters/executor/kubernetes/`; `deploy/k8s/`, `deploy/kind/`, `deploy/herd/` (repo root) | L-04 #131 |
| `tests/infra/test_<topic>.py` (repo root) | the Wave L issue that names it |
| Wave-1 paths a Wave-2 issue lists under **Owns** | that issue, for the files it names |
| `testbed/`, `problems/`, `tests/testbed/` (repo root) | **testbed agents** (#10) |
| `tests/unit/<component>/` (repo root) | that component |
| `tests/l0/test_l0_<NN>.py` (repo root) | the component listed in #9's table (the Foundation creates them as stubs) |
| `tests/smoke/`, `tests/contract/`, `tests/fixtures/` (repo root) | Foundation |
| `tests/e2e/` (repo root) | maintainers: whole runs through the command line, marked `slow` |
| `AGENTS.md`, `CONTRIBUTING.md`, `docs/coding_style.md`, `docs/spec/`, `docs/interfaces.md`, CI, pre-commit, `scripts/check_*.py` and `tests/unit/checks/` (repo root) | maintainers (open an issue to change them) |
| `docs/DECISIONS.md` (repo root) | everyone (append rows) |
| `docs/designs/<date>-<name>.md` (repo root) | the author of the change it describes |

## House rules

1. **Stay in your paths.** If you need a change elsewhere, open an issue or a separate small PR.
2. **Contracts are frozen.** Every `api.py`, `vlah/core/types/`, `vlah/ports/` and `vlah/arms/config.py` change only in a **contract-only PR** labelled `contract`. If a contract doesn't fit, open that PR and wait. Never work around it.
3. **Components talk only through `api.py` and events.** Never import another component's internals. Test against `vlah.adapters.memory` and the shared fakes in `tests/fixtures/`.
4. **Inject the clock and the random generator.** Never read wall-clock time or global randomness directly. Tests must be deterministic.
5. **`[spec …]` vs `[proposed]`.**
   - `[spec]` items are fixed by the design.
   - `[proposed]` items are gap-fills in the issues. Keep or change them, but record each one in `docs/DECISIONS.md`.
   - For anything else undefined, check v2.2 §15. If it isn't there, add a DECISIONS row and list it under Open Questions in the PR. **Never decide silently.**
6. **Plain code keeps the books (D13).** The Indexer, Router, merge queue, Eval client, Budget meter and Integrator make no model calls.
7. **Tokens are not a constraint (P10).** Don't add mechanisms that save tokens, and don't use weaker models. Every role uses the same strongest model. What we ration is judge runs, wall-clock time, context windows and human attention.
8. **Done means:**
   - pre-commit, pyright, your unit tests and the smoke test pass;
   - your L0 assertions pass and are no longer `xfail`.

9. **Crucial changes come with a design doc.** Write `docs/designs/<date>-<name>.md` before the code and link it in the pull request. [docs/designs/README.md](docs/designs/README.md) says which changes are crucial. If the code ends up different, update the design doc in the same pull request. Never add the `design-waived` label yourself: ask the maintainer.

## Invariants that never bend

- **Append-only.** No one modifies or deletes a blackboard file, and workers write only under their own prefix (D31).
- **Merge sequence numbers only ever increase.** Only the merge queue assigns them (D56).
- **Workers never see** eval definitions, hidden data, `herd.yaml` or `private/` (D10, D63). Git has no per-path read permissions, so anything hidden stays out of the blackboard repo entirely.
- **Workers have no push credentials.** Only the tool server pushes (D68).
- **The executor sends heartbeats, not the agent** (D32, D60).
- **Only the Eval client spends judge runs, applies quota and deduplicates.** Every score carries its sample count (C3).
- **Every arm uses the same Integrator config.** Arms differ only in what workers can see (D58, D74).
- **Hidden testbed material is never committed** (#10). CI enforces this.

## The testbed boundary

- `vlah` talks to the testbed only over its HTTP API and CLI. The one exception is the shared merger, `testbed.integrator`.
- The testbed never imports `vlah`.
- Tests may import both.

## Pull requests

Before you open a pull request, read [Pull requests in CONTRIBUTING.md](CONTRIBUTING.md#pull-requests) and follow it. In short:

1. Work on a branch and never commit to `main`. Keep one change per pull request.
2. Make sure `pre-commit run --all-files` passes and that tests and docs are updated.
3. Write the title as a plain imperative sentence that says what the pull request does.
4. Fill in every required section of [the pull request template](.github/pull_request_template.md). Delete its comments and any optional section you don't use.
5. Before you submit, reread the description as a reviewer who has not seen your session. If they couldn't tell what changed and why within 30 seconds, rewrite it.
6. After creating the pull request, open it and check that the description renders: real line breaks rather than literal `\n`, and no leftover template comments.
7. When later commits change the scope, update the title and description.
8. Comment `@codex review` once the pull request is open; Copilot starts by itself. Wait for a review of your latest commit before you merge or ask for a merge. Answer every comment in its thread: say what you changed, or why you disagree. Then resolve the thread. Never merge over a person's request for changes, and never add the `review-waived` label yourself: ask the maintainer.

For VLAH components, also:

- One component, or one contract change, per PR. Put `Closes #N` (your issue) under Related Issues.
- Use the branch name from your issue.

Agents get these wrong most often:

- **Narrating your process.** Describe the result, not the steps you took ("First I explored the repo...").
- **Pasting tool output.** Don't paste transcripts, raw logs, or full diffs. Quote only the lines that matter.
- **Unverified claims.** Name the commands you ran. Never write "all tests pass" unless you ran them, and say what you could not run.
- **Hidden decisions.** List every assumption or choice the user didn't make explicitly under Open Questions.
- **Filler.** Leave out praise, hype words, emoji headings, and closing summaries that repeat the sections above.

## Code Review Rules

These rules are for every reviewer: Copilot, Codex, other agents and people. Authors, go through them before you open a pull request.

Report a problem when you can name the input, the timing or the failure that triggers it, and what goes wrong then. Read the code around the diff too, because many past bugs were in what a change left out. Skip formatting, naming, type hints and import order: lint checks them.

Each rule comes from a kind of bug that has reached `main`, most frequent first. If you rank findings, a problem under any of these rules is a P1, and a break of one of the "Invariants that never bend" is a P0.

1. **Restart, replay and undo.** The driver can die between any two writes, and an event can arrive twice. After `vlah run --resume`, do the queue, the leases, the workspaces and the Indexer still agree? When a merge is reverted or a dead end is reinstated, is everything it caused undone as well?
2. **Tests that can fail.** For each new test, find the line of code whose removal turns it red. If there is none, the test checks nothing. A new test folder or marker needs a CI job that runs it and does not skip it.
3. **Workers are not trusted.** A worker chooses its files, paths, links, git config, commit messages and tool arguments. Herd code must check these before it follows a link, runs a file or acts on an id. An error message must not tell a worker that a hidden file exists.
4. **Shared state.** Find every thread and process that touches it. Reading a value and then acting on it has to be one `compare_and_set`, or happen under one lock.
5. **One slow or failing item.** Nothing on the supervisor's loop or under a lock may wait for git, HTTP or a judge. One failing job must not stop the others. Every retry needs a pause and a limit.
6. **A missing measurement is not a result.** A judge run can fail, return nothing, come from the cache or show no spread. None of these may become a score, a refutation or a reason to merge or revert.
7. **Both sides of a rule.** Many rules exist twice: in the testbed's API and its client in `vlah/`, in the path rules and the code that writes the file, in the worker prompt and the tool that checks the answer, in a real adapter and the in-memory one. When a change touches one side, read the other.
8. **Connected to something.** Each new field, parameter, setting or method needs a caller in production code, usually in `vlah/runtime/local_assembly.py` and `vlah/runtime/stack_assembly.py`. A setting that nothing reads is a bug. Lint reports a setting or contract member whose name no code reads. Look for what it can't see, such as a parameter no caller passes or a value that is read and then ignored, and question every new entry in its list of exceptions.
9. **The herd's own work.** Work by `worker-00`, tasks in the external pool and remeasure claims belong to the herd, not to a worker of the arm. Check what the change does to them in the arms B1, S1 and S2.
10. **Other machines.** A path, a command or a library that exists on the author's machine may be missing on Linux, on macOS with Homebrew's Python, or in an installed wheel.

If the pull request links a design doc, compare the two. Report where the code does something else, and every failure mode in the design that has no code or no test.

## Don't

- Don't build every component before running anything. Run the smoke loop, then B1, as early as possible.
- Don't start a comparison between arms without preregistration (D42, D72).
- Don't choose the PoC problem, the model id, the API limits or the preregistration numbers. Those are @minyi-tang's (see `docs/open-questions.md` once it exists).
- Don't change the testbed scorecard or its anti-cheat rules (TB§11.5).
- Don't commit secrets, judge scripts or hidden data.
