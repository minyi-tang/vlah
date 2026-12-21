# Review every change before it merges

- **Status:** Proposed
- **Issue:** none

## Problem

Code reaches `main` without anyone but its author having looked at it. Of the first 116 merged pull requests:

- 5 have a review on GitHub, and each of those was written from the account that opened the pull request.
- Half were merged within 16 minutes of being opened.
- 34 added more than 1,000 lines, and 21 of those were merged within an hour.

An agent went through the issues and pull requests and listed 107 code defects that had reached `main`. The table says what brought each one to light. The sorting is the agent's judgment. 13 of the entries were compared with GitHub, and all 13 held.

| Found by | Defects |
| --- | --- |
| a review, after the code had merged | 64 |
| someone working on something else | 19 |
| a real run | 18 |
| CI | 6 |

So reviews work here, but they come after the merge. A reviewer also has to guess the intent of a large change, because most have no written design. And much of what a reviewer should notice is prose in `docs/coding_style.md` and `AGENTS.md` that nothing checks.

## Goals and non-goals

Goals:

- A crucial change links a design doc, so a reviewer can compare the code with what was intended.
- Someone or something other than the author reviews the latest commit of every pull request before it merges.
- What a script can check, a script checks. Review time goes to the rest.
- The maintainer can waive a rule for one pull request, and the waiver is visible.

Non-goals:

- **A human review for every change.** One maintainer and two collaborators can't keep up with the agents.
- **Replacing real runs.** By the same agent's count, 8 of the 107 defects could only have shown up in one.
- **Stopping a hostile author.** All agents use the maintainer's account, so a label or a comment never proves who wrote it. The rules catch mistakes and haste.
- **Holding the testbed to the full lint.** It keeps ruff's basic rules until its own cleanup.

## Design

### Design docs

[README.md](README.md) defines which changes are crucial: any change to a frozen contract, 100 changed lines of the trusted core, or 400 changed lines of source. The `pull-request` check in CI (`scripts/check_pull_request.py`) counts the lines and fails when such a pull request links no design doc. Two rules that were only prose are in the same check: the description's required sections have text, and a frozen contract changes on its own under the `contract` label.

The limits come from replaying the check on 112 merged pull requests. It asks for a design in 61 of them. Among the latest 45 it asks for 16, and for none of their 11 small bug fixes.

### Reviewers

Two independent products review every pull request: GitHub Copilot and OpenAI's Codex. Both read `AGENTS.md`, so the rules they apply are in one place, under "Code Review Rules". The rules are the kinds of defect in the list above, most frequent first, each written as something to check in a diff.

| Kind of defect | Count | Example |
| --- | --- | --- |
| Only the forward path is handled: no restart, replay or undo | 22 | #166 |
| A worker's file, path or id is trusted | 17 | #46 |
| Two threads change the same state | 12 | #51 |
| One slow or failing item stalls a loop, or is retried forever | 11 | #196 |
| A failed or missing measurement is read as a result | 10 | #114 |
| Two sides of one rule disagree | 9 | #108 |
| Something is built but nothing calls it | 9 | #167 |
| The herd's own work is treated as a worker's | 9 | #183 |
| It works on one machine only | 7 | #213 |
| Other | 1 | #198 |

Another 20 entries were tests that could not fail or CI jobs that skipped them, so the rules cover those too.

Enabling a reviewer is not enough while pull requests merge within minutes. A second check, `independent-review`, waits for a review of the latest commit by Copilot, Codex or a collaborator who is not the author, and fails if none arrives. The author answers each comment with a fix or a reason and resolves the thread.

### Lint

Rules of the coding style move into ruff where ruff has them. Two scripts cover the rest: `scripts/check_python_style.py` for style, and `scripts/check_boundaries.py` for which module may import which. Exceptions are listed in the code, each with its reason. The workflow files get their own lint, because a mistake there can switch a check off or leak a token.

## Failure modes

- **No review arrives**, because Copilot's credits are used up or GitHub is slow. The check fails after its waiting time. Running it again, asking the other reviewer, a review by a collaborator or the `review-waived` label gets the pull request moving.
- **One reviewer gets stuck.** Once the waiting time is over, the other one's finished review is enough.
- **A reviewer is wrong.** The author says why in the thread and resolves it. What Copilot or Codex thinks never blocks a merge, only an unanswered comment does. A person is different: when a collaborator requests changes, the check fails until they approve or a new commit is pushed.
- **A design doc is written to satisfy the check.** The check sees only that every section has text. The review rules ask the reviewer to compare the design with the code.
- **A pull request changes the rules it is judged by.** Copilot reads `AGENTS.md` from the pull request's own branch. The change is visible in the diff, and those files belong to the maintainers.
- **A check itself is broken.** The two labels skip the design rule and the review rule. For anything else the maintainer removes the check from the required list.

None of this touches the running herd, so the invariants in `AGENTS.md` are unaffected.

## Alternatives considered

- **A design doc for every change.** About half of the merged pull requests would have carried a document that says less than their description. People stop reading documents like that.
- **Asking for reviews in the guide only.** The guide already tells authors how to answer review comments, and 5 of 116 pull requests had any.
- **Requiring an approval in GitHub's branch protection.** An author can't approve their own pull request, and every agent opens them from the maintainer's account, so only the two collaborators could approve. GitHub can count Copilot's approval, but then a single model decides alone.
- **Running our own review agent in CI.** It needs a model key as a secret in a public repository, and someone has to maintain it. The hosted reviewers need neither.
- **`import-linter` for the import rules.** It is one more dependency, and it has no place for the reason behind an exception.

## Testing

- Each script has unit tests with pull requests, documents and code that must fail and ones that must pass.
- The pull request check was replayed on 112 merged pull requests, as described above.
- The pull requests that add these rules are the first to go through them.
- After a month, look at two numbers: how many review comments led to a fix, and how many defects still reached `main`.

## Rollout

1. Design docs and the pull request check.
2. The lint rules.
3. The review rules and the `independent-review` check. Copilot is switched on with a repository ruleset. Codex was already connected and starts when someone comments `@codex review`. The maintainer can have it start by itself in Codex's settings.
4. Lint for the workflow files.
5. The maintainer makes `pull-request` and `independent-review` required on `main` and turns on "Require conversation resolution before merging". Until then both checks report without blocking.

To undo it, take the checks off the required list and delete the ruleset.

## Open questions

- **What a review may cost.** A Copilot review averages $1.50 in AI credits at the default effort, by GitHub's own figure, charged to the account that opened the pull request. With a review on every push, the last 45 pull requests would have had about 104 reviews in eight weeks. Reviewing only on request costs less but leaves the final commit unreviewed unless someone asks.
- **Whether 100 and 400 lines are the right limits.** Change them in `scripts/check_pull_request.py` if they ask too often or too rarely.
