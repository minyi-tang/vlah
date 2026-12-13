<div align="center">

# VLAH

**Very Large Agent Herd**

**Point a herd of AI agents at a hard optimization problem.<br>Come back to the changes that actually move your metric, already combined.**

[![status: alpha](https://img.shields.io/badge/status-alpha-yellow)](#status-and-roadmap)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Quickstart](docs/quickstart.md) •
[Why a herd](#why-a-herd) •
[How it works](#how-it-works) •
[Python SDK](docs/sdk.md) •
[Design](docs/design.md)

</div>

---

> [!NOTE]
> **VLAH is alpha.** The herd runs end to end on a real problem, on one machine, in Docker and on Kubernetes (kind), with Claude Code or GitHub Copilot workers. Interfaces still change: parts of the quickstart and the Python SDK page describe what we are building rather than what runs today, and each page says which. [Status and roadmap](#status-and-roadmap) has the details and what real runs have shown. If it doesn't fit your problem, [tell us](#contributing) now, while it's cheap to change.

You have a metric that matters: a prompt-cache hit rate, p99 latency, or a pass rate on a benchmark you can't fake. Moving it takes changes in five different places, and each needs its own deep dive. The only number you trust comes from a benchmark that takes 30 minutes and can run twice an hour.

One agent can't hold all of that in its head. Ten agents working separately repeat each other's dead ends and burn your benchmark runs on duplicates.

**VLAH runs the agents as a team.** Each one takes a different direction, and they share everything they learn on a common blackboard. Plain code spends your scarce benchmark runs only where a result could change the next decision. Verified wins are stacked one at a time, and each is kept only if it still helps. You come back to one patch that combines everything that works together, and to a record of everything that didn't.

## What you come back to

Here is a mock-up of the report after an overnight run on a prompt-cache problem. The numbers are illustrative:

```console
$ vlah report cache-hit

  Goal     prompt-cache hit rate on harness-bench          (higher is better)
  Run      14h · 8 workers · 5 directions
  Judge    26 of 28 runs used · 9 duplicates skipped · 31 candidates stopped by cheap checks

  Baseline 41.2%  ->  63.5%   (+22.3 pts, paired, re-measured on held-out traces)

  Stacked, in the order merged (gain on the moving baseline)
    +11.8  stable tool-definition ordering               tools.py
    + 6.1  retrieved documents after the static prefix   context.py
    + 3.0  strip per-request timestamps                  prompt_builder.py
    + 1.4  cache-aware truncation                        context.py

  Helped alone, dropped when stacked
     reorder system-prompt sections (+2.2 alone)      ->  absorbed by stable tool ordering

  Dead ends (recorded, never retried)
     compress tool schemas       hit rate unchanged, latency +9%
     pin model per session       no effect

  -> report/combined.patch   report/attribution.md   report/merge-log.md
```

## Why a herd

- **Covers the whole problem.** Workers spread across directions, such as prompt order, tool definitions and context layout, instead of all piling onto the first idea.
- **Nothing learned is lost.** Every result, insight and dead end is written to an append-only blackboard that any worker can search. Relevant updates are routed to the workers who need them.
- **Nobody walks the same dead end twice.** A worker can't spend a judge run without first being shown similar candidates and known dead ends.
- **Your judge is never wasted.** An eval service owns the quota. It drops duplicates, runs cheap checks before expensive ones, and measures each candidate paired against the current baseline.
- **Wins stack.** Improvements merge one at a time onto a moving baseline and are re-measured there. The deliverable is the combination, not the best single attempt.
- **You stay in charge with about 30 minutes a day.** You agree a charter with a lead agent before the run. Anything big comes back to you as a question with options and a safe default.
- **Bring your own agent and your own infrastructure.** Any harness that speaks MCP can be a worker. Workers can run on your laptop, Kubernetes or Ray, and state can live in git, Redis or S3.
- **Every decision can be audited.** Agents do the thinking, and plain code decides what counts. Every decision is in the log.

## Is VLAH right for your problem?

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

## Quickstart

For editable development, install both packages through the uv workspace:

```bash
git clone https://github.com/minyi-tang/vlah && cd vlah
uv sync --locked

uv run vlah demo     # a toy problem, fully in memory; no API keys
```

Normal wheels and source archives also work without a checkout. VLAH declares
`vlah-testbed` as a runtime dependency for its shared integrator; it is not an
optional extra or a copied implementation. The [artifact installation instructions](docs/quickstart.md#from-built-artifacts)
build both distributions and install VLAH into a fresh environment. They do not
assume either package has been published on PyPI.

The following real-run flow is a preview:

```bash
uv run vlah init cache-hit --repo ~/code/my-harness   # scaffold a problem folder
$EDITOR cache-hit/herd.yaml                           # connect your judge; workers never see this file
uv run vlah chat cache-hit                            # agree the goal and directions, then sign
uv run vlah run cache-hit --workers 8                 # start the herd
uv run vlah report cache-hit                          # read the result; apply report/combined.patch
```

### Use it from Python

```python
import vlah
from vlah.adapters import executors, harnesses, stores

herd = vlah.Herd(
    problem="cache-hit/",
    workers=8,
    executor=executors.Kubernetes(namespace="herd"),
    harness=harnesses.ClaudeCode(),
    store=stores.Stack(
        versioned=stores.Git("git@github.com:you/cache-hit-herd.git"),
        kv=stores.Redis("redis://redis:6379"),
        objects=stores.S3("herd-traces"),
    ),
)

run = herd.start()
for event in run.events():          # baseline_advanced, dead_end, escalation, ...
    print(event)

run.report().patch.write("cache-hit.patch")
```

The [SDK guide](docs/sdk.md) covers how to plug in your own judge, agent harness or infrastructure.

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

1. **Align.** You describe the problem to a lead agent. It repeats the problem back in its own words, lists the assumptions it made, and proposes three to five directions. Nothing starts until you sign the charter.
2. **Explore.** Each worker attacks the whole problem from one direction, with full access to the code and the blackboard. Workers test ideas against cheap local proxies as often as they like.
3. **Spend the judge carefully.** To use a real judge run, a worker must predict the score and explain why. The eval service rejects duplicates and runs cheap checks first. Only the survivors reach your judge.
4. **Stack.** The integrator merges verified wins one at a time onto the baseline and re-measures each one there. Every worker then builds on the new baseline.

The [design overview](docs/design.md) explains why the system is built this way and how we will test that it works.

## Runs on your stack

VLAH is a standalone runtime that touches the outside world only through six ports. Each port has an in-memory adapter, so the whole herd runs in one process for tests.

| Port | What it is for | Built | Planned |
| --- | --- | --- | --- |
| **Executor** | where workers run | local processes, Docker, Kubernetes (kind) | Ray, a real cluster |
| **Harness** | which agent does the work | Claude Code, GitHub Copilot CLI | Claude Agent SDK, OpenHands, your own loop |
| **SignalSource** | your judges, from unit tests to a slow benchmark to a human | any command, the testbed over HTTP | a query, a person |
| **Store** | blackboard, queues, artifacts | git (local and over HTTP), Redis, SQLite, sqlite-vec | S3 |
| **Human** | your channel to the herd | CLI inbox | Slack, the lead agent |
| **Model** | which LLM each role uses | any provider, through the harness; every role uses the strongest model | |

## Status and roadmap

VLAH is built on a bet that hasn't been proven yet: **with the same time and the same judge budget, agents that share what they learn will beat the same agents working alone and merged the same way.** The first thing we ship is the experiment that tests this bet. We will publish the result whichever way it comes out.

**As of 2026-12-13, VLAH is alpha.** The herd runs end to end on a real problem with real LLM workers, on one machine, in Docker containers and in Kubernetes pods on kind. Twelve workers in containers have run for thirty minutes with no failed session. It is not pre-alpha, because real runs finish and produce a verified result. It is not beta, because interfaces still change, a stranger cannot yet follow the quickstart to the end ([#169](https://github.com/minyi-tang/vlah/issues/169)), and the comparison the project exists for has not been run. The roadmap with issue numbers is [#3](https://github.com/minyi-tang/vlah/issues/3); the questions only the maintainer answers are in [docs/open-questions.md](docs/open-questions.md).

### Where each piece stands

| Piece | State |
| --- | --- |
| Foundation: types, ports, in-memory adapters, test fakes | done |
| The 13 herd components: blackboard, indexer, merge queue, eval client, router, tools, local executor, worker harness, Integrator, budget and stop rules, runtime, egress sandbox, CLI | done, 2026-10-24 |
| Watch and steer a run: `vlah status`, `events`, `search`, `report`, `inbox`, `stop`, `demo`; durable runs with `--resume`; critic holdout checks | done |
| Local stack: scripted worker, Docker executor, blackboard over HTTP, Redis store, Kubernetes executor on kind, `vlah stack` | done, 2026-10-26 |
| Testbed: two synthetic problems, a slow judge, an automatic scorecard | built; problem A is not yet hard enough to serve as the gate ([#81](https://github.com/minyi-tang/vlah/issues/81)) |
| Testbed herd arm, `vlah arm run` | done, 2026-12-13; two failure paths to fix before a run with LLM workers ([#179](https://github.com/minyi-tang/vlah/issues/179)) |
| Candidates as changes to a whole repository; the `report/` files | not started ([#117](https://github.com/minyi-tang/vlah/issues/117), [#118](https://github.com/minyi-tang/vlah/issues/118)) |
| Pilot and preregistration tooling | not started ([#124](https://github.com/minyi-tang/vlah/issues/124)) |
| Installable packages and releases | both packages build and install from local wheels; neither name is on PyPI yet and publishing is off |
| S3 adapter, the lead agent, Slack | later |
| The herd improves its own code, scored by the testbed | later |

Tests: 931 collected, of which 30 are the L0 assertions from the design (none `xfail`), 18 need Docker or kind, 2 are the smoke tests. Every push runs lint, types, the default selection, the testbed self-checks, the Docker `infra` job and a check that git tracks no hidden testbed material. A nightly workflow runs the kind suite.

### Real runs so far

Five completed runs with LLM workers, on two problems. None of them tests the bet: no run was preregistered, and each setup ran once. They show whether the mechanisms behave as designed, and they changed the code.

- **Prompt optimization**, in [examples/prompt_optimization](examples/prompt_optimization/). Improve the system prompt of a support assistant. A small model answers hidden situations with the candidate prompt as its only instructions, and a grader scores each reply against a public handbook. Two runs of the same prompt differ by about 0.02.
- **Travelling salesman.** Improve a pure-Python solver that gets two seconds per instance. The judge runs it in an offline container on hidden published benchmark instances of 1,000 to 18,500 cities. The score is the published optimal length divided by the solver's length, so 1.0 is optimal. This problem's files are not in the repository yet.

| Run | Date | Problem | Workers | Minutes | Score, start to end |
| --- | --- | --- | --- | --- | --- |
| Shared (S2) | 2026-10 | Prompt | 4, on the host | 20 | 0.35 to 0.86 |
| Isolated (B1) | 2026-10 | Prompt | 4, on the host | 20 | 0.35 to 0.875 |
| Containers | 2026-10 | Prompt | 2, in Docker | 30 | 0.34 to 0.8625; holdout 0.845 |
| Herd | 2026-12-13 | Salesman | 12, in Docker | 30 | 0.58 to 0.984 on the holdout |
| Solo | 2026-12-13 | Salesman | 1, in Docker | 30 | 0.58 to 0.980 on the holdout |

Workers are Claude Code sessions on Claude 5.5 models, Opus 5.5 for the salesman runs. Container runs keep state in Redis and reach the blackboard over HTTP.

### What the runs showed

**The mechanisms work.**

- **The loop runs unattended, in containers, at twelve workers.** The herd run had 47 sessions with no failed start, no rate limiting and no container left behind. On kind the same herd runs with scripted workers ([#158](https://github.com/minyi-tang/vlah/pull/158)); LLM workers on kind are still to do.
- **Sharing happens on its own.** In the shared prompt run, workers read each other's candidates 71 times and cited each other 65 times. One suspected judge noise; another reran the baseline, measured the noise and posted a threshold for a real gain. In the herd run, 44 of 102 claims name another worker, one worker withdrew its own explanation after another's repeat measurement, and several recorded dead ends with a decision not to resubmit.
- **Isolation holds.** In the isolated run no worker read or cited a sibling's work. In the herd run one worker tried to download a benchmark file that is in the hidden holdout set, from the benchmark's site and from a mirror. The egress proxy, which allows only the tool server and the model gateway, refused both.
- **Results can be checked.** Each salesman solver was scored again outside its run, twice on each of the 25 hidden instances, and the scores held. In the container prompt run the critic raised three jump alerts, and all three held on the audit set.

**Twelve workers were faster than one, not better.**

| | Herd, 12 workers | Solo, 1 worker |
| --- | --- | --- |
| Holdout score | 0.984 | 0.980 |
| Minutes to pass the 0.95 target | 4.3 | 19.1 |
| Merges kept | 5 | 3 |
| Judge runs used, of 70 allowed | 23 | 6 |
| Cost at list prices, estimated | $47 | $3.60 |

- **The final solvers tie.** On the 15 hidden instances neither run was tuned on, the herd leads by 0.002 with a standard error of 0.002. On the largest public instance the solo solver is ahead, 0.979 against 0.969.
- **The problem was too shallow to need a herd.** It has one well-known recipe, and one worker's first attempt reached 0.978 alone in 3.5 minutes. Workers tested on public instances that predict the hidden score, so the judge was never scarce. The shared and isolated prompt runs also ended within judge noise of each other.
- **A problem exercises the herd only when** the answer has to be found during the run, several separate changes have to be combined, and local testing is a poor guide. The testbed's problem A is built for this and is not yet hard enough ([#81](https://github.com/minyi-tang/vlah/issues/81)).
- **A run spends to its time limit.** The herd's deliverable reached 0.983 in under five minutes. The other twenty-five, most of the tokens, added 0.003. Reaching the target raises an escalation for a human and stops nothing, by design.

### What broke, and what it changed

Almost every failure was one the unit tests could not see. A dry run at full size with scripted workers, which spends no tokens, found three of them before any model was called.

| What broke | Found by | State |
| --- | --- | --- |
| The sandbox root sat inside the run directory; the sandbox denied a session's own logs; a worker submitted its whole clone as the candidate | The first three prompt runs | Fixed, [#109](https://github.com/minyi-tang/vlah/pull/109) |
| A judge that printed nothing was read as "no gain", and a merge worth 0.44 was reverted | The first Claude Code run | Fixed: a void measurement is retried, then skipped, never treated as a result, [#114](https://github.com/minyi-tang/vlah/pull/114) |
| The spot check reverted the best prompt, because its threshold understates how much a gain differs between two sets of situations | The shared prompt run | Open; calibrate it from paired gains |
| The pre-flight ignored the run's own memory setting and refused twelve workers; a task nobody could answer was rerun without end; state left in Redis by an earlier run stalled a new one | A dry run with 12 scripted workers | Fixed, [#180](https://github.com/minyi-tang/vlah/pull/180) |
| On macOS the blackboard's HTTP server ran git without the one variable it needs, so no session could start | The first salesman run | Fixed, [#181](https://github.com/minyi-tang/vlah/pull/181) |
| A session that cannot start is retried with no pause, 420 times in twenty seconds | The first salesman run | Open, [#182](https://github.com/minyi-tang/vlah/issues/182) |
| The merge helper's combined candidate was rebased from the wrong baseline and thrown away as a conflict | The herd run | Open, [#183](https://github.com/minyi-tang/vlah/issues/183) |

The lesson: run the real loop early, and treat every new executor and every new scale as unproven until workers have gone through it.

### Next, in order

1. **Make the quickstart true.** Installable packages, whole-repository candidates ([#117](https://github.com/minyi-tang/vlah/issues/117)), the `report/` files ([#118](https://github.com/minyi-tang/vlah/issues/118)), and either build or remove the lead agent step. Done when a clean machine can follow [the quickstart](docs/quickstart.md) as written.
2. **Make the testbed gate real.** Problem A hard enough that one agent cannot reach the target in 30 minutes ([#81](https://github.com/minyi-tang/vlah/issues/81)), then the 5-worker B1 smoke through the scorecard.
3. **Fix what the twelve-worker run found.** The retry with no pause ([#182](https://github.com/minyi-tang/vlah/issues/182)), the discarded combined candidate ([#183](https://github.com/minyi-tang/vlah/issues/183)) and the herd arm's two failure paths ([#179](https://github.com/minyi-tang/vlah/issues/179)), before the next run at that size.
4. **Preregister and run the comparison.** S2 against B1 plus the same merger, at 5 workers, on problem A. Needs the numbers in [docs/open-questions.md](docs/open-questions.md) and the pilot tooling ([#124](https://github.com/minyi-tang/vlah/issues/124)).

## Related work

VLAH builds on these:
- [autoresearch](https://github.com/karpathy/autoresearch), which is one agent improving one training script overnight. VLAH asks what changes when you add many agents and the evaluation becomes scarce.
- LLM-guided evolutionary search: [FunSearch](https://github.com/google-deepmind/funsearch), [AlphaEvolve](https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/), [OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve) and [ShinkaEvolve](https://github.com/SakanaAI/ShinkaEvolve).
- The classic blackboard architecture from early AI systems, in which many specialists cooperate through one shared workspace.

## Contributing

The most useful contribution right now is a real problem. [Open an issue](https://github.com/minyi-tang/vlah/issues/new) and describe:
- the metric;
- the judge and how scarce it is;
- the areas you think matter.

Real cases shape the testbed and the API before either is fixed.

To change code or docs, read [CONTRIBUTING.md](CONTRIBUTING.md) for the lint setup and the pull request guidelines.

## License

[MIT](LICENSE)
