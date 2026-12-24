# Review the latest pull request commit with GPT-6.3 Astra

- **Status:** Proposed
- **Issue:** none

## Problem

On #219 and #220, pushes after the last manual Codex request left newer commits
without a Codex review. The hosted review settings let us choose when a review
runs. We also want to choose GPT-6.3 Astra with high reasoning effort and pay
for it through the Responses API.

## Goals and non-goals

Review each new head of a ready, same-repository pull request into main. Let
Astra check callers, implementations, tests and designs beyond the diff.
Keep Copilot, Codex and collaborator reviews eligible. Astra can leave comments.
It cannot approve, merge, run a worker or spend a judge run.

## Design

A separate workflow cancels older runs per pull request. It checks out the
base commit with full history and runs only the base's reviewer. The reviewer
reads the trusted review rules and style guide there. It numbers changed lines
in GitHub's patches and lists the regular files in the head tree. Astra can ask
for files by exact path. The reviewer reads the corresponding Git blobs by ID.
No pull request code runs and no model-supplied path reaches the filesystem.

The reviewer calls the Responses API with structured output. The first request
can finish the review or ask for context. At most two further requests can
use that context. The reviewer checks each finding against the numbered lines
and posts one COMMENT review on the exact commit. GitHub places findings on
the left for removals and on the right for additions.

The independent review check waits for an active Astra run just as it waits
for Copilot. It recognizes a submitted review from github-actions[bot] with
the Astra marker for this head. This trusts the repository's other workflows
with review write access. The original timeout and waiver still apply.

## Failure modes

- Forks and drafts never get the key. Without a key the job explains the skip.
  A failed or incomplete response, missing patch or exhausted context budget
  produces no review. The other reviewers can still satisfy the check.
- A fresh head check precedes publication. A push during publication can
  leave an outdated review, which cannot count for the new head. A rerun
  skips a commit that already has a submitted Astra review.
- Pull request content is untrusted. Only tracked text can enter a context
  request. The model has no shell, credentials or GitHub tools. The runner
  limits context and output and never logs prompts or response bodies.

## Alternatives considered

The hosted Codex reviewer already works here. It remains useful on forks.
Running Codex CLI with an API key would use separate billing. A direct
Responses request lets us choose the model and use eligible API credits.

## Testing

Use synthetic patches, a temporary Git tree and fake API replies to check
context reads, inline placement, reruns, stale heads, failures and recognition
by the existing check. After rollout, open a small same-repository pull request,
push a second commit and verify the review names the new head.

## Rollout

Merge the workflow and reviewer together. A maintainer sets the Actions
secret OPENAI_API_KEY for the intended API project. Removing it disables
paid calls on future runs. No changes to branch protection are needed.
