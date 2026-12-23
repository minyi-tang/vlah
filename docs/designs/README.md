# Design docs

A design doc explains a change so a reviewer can judge the idea before reading the code: what is wrong today, how the new behavior works, what can go wrong, and what else was considered. Every crucial change links one.

## When a change needs one

A change is crucial when any row applies. Lines added and lines removed both count.

| The pull request | Why it matters |
| --- | --- |
| changes a frozen contract: an `api.py`, `vlah/core/types/`, `vlah/ports/` or `vlah/arms/config.py` | Every component depends on it |
| changes 100 or more lines of the trusted core: `vlah/core/`, `vlah/runtime/`, `vlah/tools/`, `vlah/adapters/executor/`, `vlah/adapters/store/`, and the testbed's `slow_eval/`, `integrator/` and `sandbox/` | A mistake here loses results, spends judge runs or breaks a worker's isolation |
| changes 400 or more lines of source in `vlah/`, `testbed/`, `ui/src/`, `scripts/` or `deploy/` | It is too large to review without knowing the intent |

Tests, Markdown, JSON, CSS and lock files don't count. CI applies these rules to every pull request (`scripts/check_pull_request.py`).

A smaller change doesn't need a design doc. Write one anyway if it makes a choice that a later reader will question.

A mechanical change, such as a rename across many files, can go without one. The maintainer adds the `design-waived` label. An agent asks for the label and never adds it on its own.

## How to write one

1. Copy [TEMPLATE.md](TEMPLATE.md) to `docs/designs/<date>-<name>.md`, for example `2026-12-21-review-guardrails.md`. The date is the day you start. Dates instead of numbers let several agents write designs at once without a clash.
2. Write it before the code. Finding out that the idea is wrong costs minutes at this point and days later.
3. Fill in every section in plain words. Aim for one to two pages. If it needs more, it is probably two designs. pre-commit checks the file's name, its status line, and that every section has text.
4. Link it under **Design** in the description of every pull request that builds it. One design can cover several pull requests. It can land before the code or together with it.
5. Add one row to [the decision log](../DECISIONS.md) that links to it. The reasoning stays in the design doc.

## After it lands

- **Keep it true.** If the code ends up different, change the design doc in the same pull request. Reviewers compare the two.
- **Status.** A design is `Proposed` until the maintainer agrees to it or its code is merged, and then `Accepted`.
- **Don't rewrite history.** When a new design replaces an old one, set the old one's status to `Superseded by [title](file.md)` and leave the rest.

Designs written before this folder existed are in [docs/spec](../spec/README.md) (the full specification) and [docs/ci.md](../ci.md).
