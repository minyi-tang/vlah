# Contributing to VLAH

The most useful contribution right now is a real problem; see [Contributing](README.md#contributing) in the README. This page covers changes to code and docs. The rules apply to people and to coding agents. Agents also follow [AGENTS.md](AGENTS.md).

## Set up lint

All checks live in [.pre-commit-config.yaml](.pre-commit-config.yaml). CI runs the same checks on every pull request, and a pull request with a failing check is not merged.

```bash
pip install pre-commit    # or: uv tool install pre-commit
pre-commit install        # run the checks on every commit
pre-commit run --all-files
```

The formatters are black, isort and autoflake. The checks below enforce what a script can check of [the coding style](docs/coding_style.md) and the house rules, so that review time goes to what a script can't see.

ruff's rules are listed one by one in [pyproject.toml](pyproject.toml), next to the settings for pyright. ruff rejects, among others:

- a function without full type hints, and vague types such as `Any` and `Callable`;
- a direct read of the clock or of global randomness;
- an error that is caught and dropped;
- an import inside a function, or a relative one;
- `print` outside a command-line program.

These checks are specific to this repository:

| Check | Rule | Scope |
| --- | --- | --- |
| `scripts/check_leading_underscore.py` | No leading `_` on class, function, or attribute names | `vlah/`, `tests/` |
| `scripts/check_if_else.py` | Every `if` ends in an `else` | `vlah/` |
| `scripts/check_python_style.py` | No backticks in comments or docstrings, and a reason on every comment that switches a check off, such as `# noqa` | `vlah/`, `tests/`, `scripts/` |
| `scripts/check_python_style.py` | No clipped names such as `cfg`, no `del`, and no `hasattr` or `getattr` default | `vlah/` |
| `scripts/check_boundaries.py` | Components import each other only through `api.py`, core code imports no adapter, and the other import rules in [AGENTS.md](AGENTS.md) | `vlah/`, `testbed/`, `tests/` |
| `scripts/check_doc_headings.py` | Exactly one `#` heading and nothing deeper than `###` | `docs/` |

The testbed keeps ruff's basic rules only.

When a rule is wrong for one line, switch it off on that line and say why: `# noqa: BLE001 - a broken hook never blocks a worker`. Reviewers read each of these.

The checks only report. Fix the code by hand. The `--fix` options are a last resort: the underscore fix misses callers in other files, and `else: pass` is not a substitute for a real `else` branch.

## Coding style

Before you write or review code, read [docs/coding_style.md](docs/coding_style.md).

## Pull requests

For package version updates and operator-only publication, follow
[Releasing the Python packages](docs/releases.md).

### Before you open one

- Work on a branch. Never commit to `main`; a pre-commit check blocks it.
- Keep one change per pull request. Split unrelated fixes and refactors into their own pull requests.
- Run `pre-commit run --all-files` and fix every failure. Don't skip hooks.
- Add or update tests for changed behavior, and update docs that describe it.
- For a crucial change, write a design doc first. [docs/designs](docs/designs/README.md) says which changes are crucial and how to write one.

CI also checks the pull request itself: the required sections have text, a crucial change links its design doc, and a frozen contract changes on its own under the `contract` label. To run that check before you open the pull request, commit your work, write the description to a file, and run:

```bash
python3 -m scripts.check_pull_request --body-file description.md
```

Editing the description or a label runs the check again. You don't need to push a commit.

### Title

Write the title as a plain sentence that says what the pull request does, in the imperative.

- Good: "Skip judge runs for candidates that repeat a dead end"
- Not: "Dedup fix", "Update eval_service.py", "[WIP] misc changes"

Use sentence case and no trailing period, and keep it under about 70 characters.

### Writing the description

Fill in [the template](.github/pull_request_template.md). The reader is a reviewer who has not seen your conversation, notes, or earlier attempts. After 30 seconds they should know what changed, why, and what they need to check.

- **Start with why.** Motivation states the problem before the solution.
- **Describe behavior, not files.** Group changes by idea, and lead each point with its effect. Name a file only when it helps the reviewer find something.
- **Use plain words.** Write short sentences in the active voice, and use full words instead of abbreviations. Define any term the reader may not know. Don't use internal shorthand such as design-point IDs or branch names without saying what it means.
- **Be concrete and honest.** Say exactly what you ran and what you saw. Give numbers with units and a baseline. Never claim a test or check you did not run, and say what is not covered.
- **Surface what needs a decision.** Put assumptions, risks, breaking changes, and open choices under Open Questions, where the reviewer can't miss them.
- **Keep it short.** Most descriptions fit on one screen. Don't restate the diff, paste long logs, or narrate how you worked.
- **No filler.** Leave out hype words ("comprehensive", "robust", "seamless", "successfully"), emoji headings, and sign-offs.
- **Format for scanning.** Use the template's sections, short bullets, and code formatting for commands, paths, and identifiers. Delete the template comments and any optional section you don't use.

[#1](https://github.com/minyi-tang/vlah/pull/1) and [#2](https://github.com/minyi-tang/vlah/pull/2) show the tone to aim for.

### Example

Here is a description for a made-up change:

```markdown
## Motivation

Workers sometimes submit a candidate that is identical to one already recorded
as a dead end. Each repeat costs a 30-minute judge run and teaches us nothing.
In last week's testbed run, 9 of 28 judge runs went to repeats.

## Modifications

- The eval service now compares each candidate with the recorded dead ends
  before it books a judge run. A repeat is rejected with a link to the
  earlier result.
- The worker sees the rejection on the blackboard, so it moves on instead of
  retrying.
- "Identical" means the same normalized patch. Near-duplicates still go
  through, because that needs a similarity threshold we haven't agreed on.

## Testing

- `pytest tests/test_eval_service.py` passes, including a new case that
  submits a repeat and checks that no judge run is booked.
- Replayed last week's testbed log: judge runs dropped from 28 to 19, and
  the final score was unchanged.

## Open Questions

- Should a rejected repeat count against the worker's budget? This PR says no.
```

The same change described badly:

```markdown
## Summary

I have successfully implemented comprehensive deduplication logic! 🎉

- Modified eval_service.py
- Modified blackboard.py
- Added tests/test_dedup.py

All tests pass.
```

It never says why the change is needed or how it behaves. It lists files instead of effects, and "All tests pass" doesn't say which tests ran.

### Keep it current

If later commits change what the pull request does, update the title and description to match.

### Review

GitHub Copilot and Codex review pull requests by the [Code Review Rules](AGENTS.md#code-review-rules) in AGENTS.md. Copilot starts when a pull request opens and again after every push. Codex starts when someone comments `@codex review`; ask it once the pull request is open.

- **Wait for a review of your latest commit.** The `independent-review` check waits up to 20 minutes for one by Astra, Copilot, Codex or a collaborator who is not the author. A collaborator's review counts if it approves, requests changes or has a summary.
- **Answer every comment in its thread.** Say what you changed, or why you disagree. Then resolve the thread. Don't answer by editing the description.
- **Don't merge over a person's request for changes.** Wait until they approve.
- **Ask again if no review came.** Run `gh pr edit <number> --add-reviewer @copilot`, or ask Codex. Then run the check again.

If no reviewer is available, the maintainer can skip the review for one pull request with the `review-waived` label.

### Automatic Astra review

For pull requests into `main` from this repository, GPT-6.3 Astra reviews
each new commit at high reasoning effort. Opening, reopening or marking a
pull request ready also starts a review. Drafts, forks and runs triggered by
Dependabot skip this workflow. Copilot and the manual Codex command still work.

A maintainer enables paid reviews in **Settings → Secrets and variables →
Actions** by adding the repository secret `OPENAI_API_KEY`. Use a dedicated
OpenAI project with access to `gpt-6.3-astra` and the Responses API. Check
its billing and usage alerts first. Each review sends the description,
patches, file names, review rules, style guide and any requested source files
to OpenAI. It can make up to three requests, each limited to 500,000 bytes of
input context plus instructions and 16,384 output tokens including reasoning.
A cancelled request may already have incurred a charge.

The workflow uses the reviewer on the base commit. It starts working after
the change that adds it lands on `main`. Missing credentials skip the review.
A missing patch (including a binary file), an oversized diff or an API error
fails the Astra job without satisfying the review check. Fix the cause and
rerun **Astra review** from Actions, or use another reviewer. Removing the
secret stops new paid reviews. Treat anyone who can edit workflows on a
repository branch as trusted with repository secrets.
