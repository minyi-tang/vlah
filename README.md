<div align="center">

# VLAH

**Very Large Agent Herd**

**Point a herd of AI agents at a hard optimization problem.<br>Come back to the changes that actually move your metric, already combined.**

[![status: alpha](https://img.shields.io/badge/status-alpha-yellow)](#status)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[The problem](#the-problem) •
[How it works](#how-it-works) •
[What it does today](#what-it-does-today) •
[Status](#status) •
[Use it](#use-it) •
[Contribute](#contributing)

</div>

---

> [!NOTE]
> **VLAH is alpha.** The herd runs end to end on one machine with real LLM workers, in Docker and on Kubernetes (kind). Interfaces still change, and some commands in the docs are not built yet. [Status](#status) says exactly what works. If it doesn't fit your problem, [tell us](#contributing) now, while it's cheap to change.

## The problem

You have a metric that matters: a prompt-cache hit rate, p99 latency, or a pass rate on a benchmark you can't fake. Moving it takes changes in five different places, and each needs its own deep dive. The only number you trust comes from a benchmark that takes 30 minutes and can run twice an hour.

One agent can't hold all of that in its head. Ten agents working separately repeat each other's dead ends and burn your benchmark runs on duplicates.

**VLAH runs the agents as a team.** Each one takes a different direction, and they share everything they learn on a common blackboard. Plain code spends your scarce benchmark runs only where a result could change the next decision. Verified wins are stacked one at a time, and each is kept only if it still helps. You come back to one patch that combines everything that works together, and to a record of everything that didn't.

### Is it right for your problem?

| Your problem looks like… | Reach for |
| --- | --- |
| One obvious lever, and a fast evaluation | One coding agent in a loop, for example [autoresearch](https://github.com/karpathy/autoresearch) |
| One program or function, scored by a fast automatic evaluator you can call hundreds of times | LLM-guided evolutionary search: [AlphaEvolve](https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/), [OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve), [ShinkaEvolve](https://github.com/SakanaAI/ShinkaEvolve) |
| **Many areas of a real codebase, more context than one agent can hold, and a trusted evaluation that is slow and rationed** | **VLAH** |

Good fits include:
- prompt-cache hit rate of an agent harness;
- end-to-end latency of a service;
- pass rate on a gated benchmark;
- a scheduler or placement policy scored by a slow simulator.

A herd is the wrong tool when one agent already knows the recipe and can test it locally for free. We measured that: see [when a herd pays](#when-a-herd-pays).

## How it works

```mermaid
flowchart LR
    you([You]) -->|goal, codebase, judge| pi[Lead agent]
    pi -->|signed charter and directions| workers[Workers, one direction each]
    workers <-->|results, insights, dead ends| board[(Shared blackboard)]
    workers -->|candidates| eval{Eval service}
    eval -->|only what is worth a run| judge[[Your judge]]
    judge -->|paired scores| integ[Integrator]
    integ -->|kept only if it still helps| base[(Moving baseline)]
    base -->|new starting point| workers
    pi -->|report and questions| you
```

1. **Align.** You write down the goal, the limits and three to five directions in a charter, and sign it. Nothing starts until you do. A lead agent that drafts the charter with you is planned; today you write it yourself.
2. **Explore.** Each worker attacks the whole problem from one direction, with full access to the code and the blackboard. Workers test ideas against cheap local proxies as often as they like.
3. **Spend the judge carefully.** To use a real judge run, a worker must predict the score and explain why. The eval service rejects duplicates and runs cheap checks first. Only the survivors reach your judge.
4. **Stack.** The Integrator merges verified wins one at a time onto the baseline and re-measures each one there. Every worker then builds on the new baseline.

### The design in eight points

- **Covers the whole problem.** Workers spread across directions, such as prompt order, tool definitions and context layout, instead of all piling onto the first idea.
- **Nothing learned is lost.** Every result, insight and dead end is written to an append-only blackboard that any worker can search. Relevant updates are routed to the workers who need them.
- **Nobody walks the same dead end twice.** A worker can't spend a judge run without first being shown similar candidates and known dead ends.
- **Your judge is never wasted.** An eval service owns the quota. It drops duplicates, runs cheap checks before expensive ones, and measures each candidate paired against the current baseline.
- **Wins stack.** Improvements merge one at a time onto a moving baseline and are re-measured there. The deliverable is the combination, not the best single attempt.
- **Workers are kept away from the answer.** They never see the judge's definition or its hidden data, they have no push credentials, and in containers their network reaches only the herd's tool server and the model gateway.
- **You stay in charge.** You sign the charter before the run. Anything big comes back to you as a question with options and a safe default.
- **Every decision can be audited.** Agents do the thinking, and plain code decides what counts. The router, the merge queue, the eval service and the Integrator make no model calls, and every decision is in the log.

### The bet

VLAH is built on a bet that hasn't been proven yet: **with the same time and the same judge budget, agents that share what they learn will beat the same agents working alone and merged the same way.** The first thing we ship is the experiment that tests this bet, on a synthetic testbed where the right answer is known. We will publish the result whichever way it comes out.

The [design overview](docs/design.md) explains why the system is built this way and how the bet will be tested. The full specification is in [docs/spec](docs/spec/README.md).

## What it does today

Two problems have run end to end with LLM workers. Each number below comes from a single run, so read them as demonstrations that the system works, not as the experiment.

### Showcase: twelve agents on a travelling-salesman solver

The task: improve a pure-Python solver that gets two seconds per instance. The judge runs it in an offline container on hidden published benchmark instances of 1,000 to 18,500 cities and scores the published optimal tour length divided by the solver's, so 1.0 is optimal. Twelve Claude Code workers on Claude Opus 5.5 ran in Docker containers for thirty minutes. This is that run's report, with the candidate hashes trimmed:

```console
$ vlah report tsp --run-id r-tsp-s2
deliverable: baseline@5, score 0.9863, 5 merged candidate(s)
baselines:
  baseline@0  score 0.5779
  baseline@1  score 0.8402  + 937673e6ca2d, gain +0.262 ± 0.052
  baseline@2  score 0.8545  + e9155d2ba8c0, gain +0.0143 ± 0.0049
  baseline@3  score 0.8756  + 156252caf928, gain +0.0211 ± 0.009
  baseline@4  score 0.9833  + 2d6bf8bd61b7, gain +0.108 ± 0.0085
  baseline@5  score 0.9863  + b3b9166bd74a, gain +0.00299 ± 0.0015
```

The herd took the solver from 58% to 98.4% of optimal on a holdout set that no worker and no merge decision ever saw. Scoring the final solver again outside the run gave the same number. The run had 47 worker sessions with no failed start and left no container behind.

### Showcase: a support assistant's system prompt

The task, in [examples/prompt_optimization](examples/prompt_optimization/): improve the system prompt of a support assistant. A small model answers hidden situations with the candidate prompt as its only instructions, and a grader scores each reply against a public handbook. Four workers took the prompt from 0.35 to 0.86 in twenty minutes. Two workers in containers took it from 0.34 to 0.86 in thirty, with 0.845 on the holdout. You can run this one yourself.

### What the agents do

- **They share without being told to.** In the prompt run, workers read each other's candidates 71 times and cited each other 65 times. One suspected judge noise; another reran the baseline, measured the noise and posted a threshold for a real gain. In the salesman run, 44 of 102 claims name another worker, and one worker withdrew its own explanation after another's repeat measurement.
- **They record what failed.** Workers wrote dead ends with a decision not to resubmit, so the next worker did not spend a judge run on the same idea.
- **They stay inside the boundary.** With sharing switched off, no worker read or cited another's work. One worker tried to download a benchmark file that was in the hidden holdout set, from the benchmark's site and from a mirror. The egress proxy refused both.

### When a herd pays

We ran one worker alone on the salesman problem, with the same model, time and judge budget.

| | Herd, 12 workers | Solo, 1 worker |
| --- | --- | --- |
| Holdout score | 0.984 | 0.980 |
| Minutes to pass the 0.95 target | 4.3 | 19.1 |
| Judge runs used, of 70 allowed | 23 | 6 |
| Cost at list prices, estimated | $47 | $3.60 |

The herd was four times faster and no better. On the hidden instances neither run was tuned on, the two solvers are within noise of each other. The reason is the problem, and it is the clearest guide we have to where a herd is worth its cost:

- **The answer was already known.** The problem has one well-known recipe, and a single worker's first attempt reached 0.978 in 3.5 minutes.
- **Local testing was free and honest.** Workers tested on public instances that predict the hidden score, so the judge was never scarce.
- **Nothing had to be combined.** The merges were successive improvements along one path, not separate discoveries that only work together.

A problem needs a herd when the opposite holds: the answer has to be found during the run, several separate changes have to be combined, and local testing is a poor guide. The testbed is built to have those properties.

The record of every run, with the numbers behind these claims and everything that broke along the way, is in [docs/field-notes.md](docs/field-notes.md).

## Status

**VLAH is alpha.** Real runs finish and produce a result that can be checked independently. It leaves alpha when three things are true:

1. A stranger can follow [the quickstart](docs/quickstart.md) to the end on a clean machine ([#169](https://github.com/minyi-tang/vlah/issues/169)).
2. The comparison the project exists for has been preregistered and run ([#190](https://github.com/minyi-tang/vlah/issues/190)).
3. The interfaces a user depends on are named, and they no longer change without notice ([#191](https://github.com/minyi-tang/vlah/issues/191)).

| Works today | Not yet |
| --- | --- |
| The whole loop: blackboard, eval service with quota and duplicate checks, merge queue, Integrator, router, budget and stop rules | Answering questions from the CLI (`vlah answer`, [#186](https://github.com/minyi-tang/vlah/issues/186)), and the lead agent (`vlah chat`), which waits until after the comparison |
| Workers as Claude Code or GitHub Copilot CLI sessions | Candidates as changes to a whole repository ([#117](https://github.com/minyi-tang/vlah/issues/117)) |
| Workers as local processes, Docker containers, or Kubernetes pods on kind | A run with LLM workers on kind ([#132](https://github.com/minyi-tang/vlah/issues/132)), and anything across several machines |
| Any command as a judge, with development, audit and holdout sets | The `report/` files: combined patch, attribution, merge log ([#118](https://github.com/minyi-tang/vlah/issues/118)) |
| Watching and steering a run: `status`, `events`, `search`, `report`, `inbox`, `stop`, and `run --resume` | The Python SDK's public names ([docs/sdk.md](docs/sdk.md) describes the plan, [#191](https://github.com/minyi-tang/vlah/issues/191)) |
| A local stack with Redis, the blackboard over HTTP and an egress proxy: `vlah stack` | Packages on PyPI ([#187](https://github.com/minyi-tang/vlah/issues/187)); both install from local wheels today |
| The testbed: two synthetic problems, a slow judge, an automatic scorecard, and the herd as one of its arms | The comparison itself ([#190](https://github.com/minyi-tang/vlah/issues/190)), and its preregistration tooling ([#124](https://github.com/minyi-tang/vlah/issues/124)) |
| Twelve workers in containers for thirty minutes | Ray, S3 and Slack adapters |

Known problems, all open:

- **A session that cannot start is retried with no pause** ([#182](https://github.com/minyi-tang/vlah/issues/182)).
- **A combined candidate can be discarded as a conflict** when it was built on the newest baseline ([#183](https://github.com/minyi-tang/vlah/issues/183)).
- **The spot check is too strict for a model-graded judge** ([#188](https://github.com/minyi-tang/vlah/issues/188)). It can revert a good merge, because its threshold understates how much a gain differs between two sets of items.
- **A run does not stop when it reaches its target.** It raises a question for you and keeps going until its time or judge limit, and nothing can answer that question yet ([#186](https://github.com/minyi-tang/vlah/issues/186)). This is the design, and an unattended run pays for the whole limit.
- **A crash at the wrong moment can leave a run that cannot be resumed** ([#171](https://github.com/minyi-tang/vlah/issues/171)), or lose one of the Integrator's follow-up tasks for good ([#173](https://github.com/minyi-tang/vlah/issues/173)). After a resume on the stack, a worker's first session can stall for thirty seconds ([#172](https://github.com/minyi-tang/vlah/issues/172)).
- **Evidence kept in the object store cannot be read back in a real run** ([#167](https://github.com/minyi-tang/vlah/issues/167)).
- **The herd's testbed arm has two unsafe failure paths** ([#179](https://github.com/minyi-tang/vlah/issues/179)): a run that fails before its final step is scored as the untouched baseline, and a stop signal skips the closeout.
- **Outside containers, isolation has gaps.** The driver runs git in clones a worker can write ([#177](https://github.com/minyi-tang/vlah/issues/177)). Use the Docker stack for anything you don't fully trust.
- **The testbed's first problem is too easy to serve as the gate** ([#81](https://github.com/minyi-tang/vlah/issues/81)): one agent captures most of it in thirty minutes.

The test suite has 931 tests. Every push runs lint, types, the tests, the testbed's self-checks, the Docker suite and a check that git tracks no hidden testbed material. A nightly workflow runs the Kubernetes suite on kind.

### Roadmap

Leaving alpha takes four tracks. The first two can run side by side, and the comparison is the longest.

**Usable by a stranger** ([#169](https://github.com/minyi-tang/vlah/issues/169))

1. Candidates as changes to a whole repository ([#117](https://github.com/minyi-tang/vlah/issues/117)), then the `report/` files ([#118](https://github.com/minyi-tang/vlah/issues/118)).
2. The quickstart as written: `vlah answer` ([#186](https://github.com/minyi-tang/vlah/issues/186)), the charter step without the lead agent, and a CI job that runs the page's commands with scripted workers.
3. The first release to PyPI ([#187](https://github.com/minyi-tang/vlah/issues/187)).

**The comparison** ([#190](https://github.com/minyi-tang/vlah/issues/190) tracks every step)

1. A testbed problem that one agent cannot solve in thirty minutes ([#81](https://github.com/minyi-tang/vlah/issues/81)), and a herd arm that cannot turn a good run into a baseline score ([#179](https://github.com/minyi-tang/vlah/issues/179), [#183](https://github.com/minyi-tang/vlah/issues/183)).
2. A review of how isolated the control arm's workers are ([#89](https://github.com/minyi-tang/vlah/issues/89)), because a leak would bias the result.
3. Five isolated workers through the scorecard, and a check that the problem still leaves a gap to measure at the planned run length ([#189](https://github.com/minyi-tang/vlah/issues/189)).
4. The pilot and preregistration tooling ([#124](https://github.com/minyi-tang/vlah/issues/124)), the pilot, and the signed preregistration.
5. The runs: sharing against isolation with the same merger, five workers each, three to six batches.

**Safe to leave running.** Fix the known problems above before the next run at twelve workers.

**Stable interfaces.** Say which interfaces are promised, and how a breaking change is announced ([#191](https://github.com/minyi-tang/vlah/issues/191)).

One open issue is not placed on this path yet: the same problem on local processes, Docker and kind ([#132](https://github.com/minyi-tang/vlah/issues/132)).

The full plan with issue numbers is the roadmap issue, [#3](https://github.com/minyi-tang/vlah/issues/3). The decisions that set the experiment's numbers are in [docs/open-questions.md](docs/open-questions.md).

## Use it

### Try the demo

No API keys, nothing but Python 3.11+, git and [uv](https://docs.astral.sh/uv/). It runs a whole herd on a toy problem in memory.

```bash
git clone https://github.com/minyi-tang/vlah && cd vlah
uv sync --locked
uv run vlah demo
```

### Run a real example

[examples/prompt_optimization](examples/prompt_optimization/README.md) runs the support-assistant showcase on your machine with GitHub Copilot or Claude Code workers, on the host or in containers. It takes about thirty minutes and its README has the exact commands.

### Bring your own problem

You need three things:

- **A target.** The files the herd may change, in a git repository.
- **A judge.** Any command that scores a candidate and prints one line of JSON. It should be the number you trust, and it can be slow.
- **A charter.** The goal, the limits on time and judge runs, and three to five directions to explore.

```bash
uv run vlah init cache-hit --repo ~/code/my-harness   # scaffold a problem folder
$EDITOR cache-hit/herd.yaml                           # connect your judge; workers never see this file
uv run vlah sign cache-hit                            # check the charter and sign it
uv run vlah run cache-hit --workers 8                 # start the herd
uv run vlah status cache-hit                          # watch it
uv run vlah report cache-hit                          # read the result
```

From a source checkout, `vlah run` also records the run and serves a live page of it, the [observatory](ui/README.md#watch-a-real-run): run `npm --prefix ui ci` once, and the page opens when the run starts. `vlah ui cache-hit` shows a run again later, and `--no-ui` turns it off.

The [quickstart](docs/quickstart.md) walks through each step and marks the ones that are not built yet. Before a real run, do a dry run at the size you plan with the scripted harness (`harness: {kind: scripted}` in `herd.yaml`): it spends no tokens, and it has found most of our setup problems.

### Fit it to your stack

VLAH touches the outside world only through six ports. Each has an in-memory adapter, so the whole herd runs in one process for tests. To support something new, write an adapter for one port.

| Port | What it is for | Built | Planned |
| --- | --- | --- | --- |
| **Executor** | where workers run | local processes, Docker, Kubernetes (kind) | Ray, a real cluster |
| **Harness** | which agent does the work | Claude Code, GitHub Copilot CLI | Claude Agent SDK, OpenHands, your own loop |
| **SignalSource** | your judges, from unit tests to a slow benchmark to a human | any command, the testbed over HTTP | a query, a person |
| **Store** | blackboard, queues, artifacts | git (local and over HTTP), Redis, SQLite, sqlite-vec | S3 |
| **Human** | your channel to the herd | CLI inbox | Slack, the lead agent |
| **Model** | which LLM each role uses | any provider, through the harness; every role uses the strongest model | |

The port contracts are in [docs/interfaces.md](docs/interfaces.md). VLAH is MIT licensed, so you can fork it or lift a component into your own system.

## Contributing

The most useful contribution right now is a real problem. [Open an issue](https://github.com/minyi-tang/vlah/issues/new) and describe:
- the metric;
- the judge and how scarce it is;
- the areas you think matter.

Real cases shape the testbed and the API before either is fixed.

Other places where help counts:

- **Follow the quickstart on a clean machine** and report every step that fails ([#169](https://github.com/minyi-tang/vlah/issues/169)).
- **Propose a problem that needs a herd**, by the three properties under [when a herd pays](#when-a-herd-pays).
- **Write an adapter** for a port in the Planned column.
- **Pick up a known problem** from [Status](#status).

To change code or docs, read [CONTRIBUTING.md](CONTRIBUTING.md) for the lint setup and the pull request guidelines. Coding agents working in this repository follow [AGENTS.md](AGENTS.md).

## Related work

VLAH builds on these:
- [autoresearch](https://github.com/karpathy/autoresearch), which is one agent improving one training script overnight. VLAH asks what changes when you add many agents and the evaluation becomes scarce.
- LLM-guided evolutionary search: [FunSearch](https://github.com/google-deepmind/funsearch), [AlphaEvolve](https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/), [OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve) and [ShinkaEvolve](https://github.com/SakanaAI/ShinkaEvolve).
- The classic blackboard architecture from early AI systems, in which many specialists cooperate through one shared workspace.

## License

[MIT](LICENSE)
