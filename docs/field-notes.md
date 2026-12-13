# Field notes from real runs

This page is the record of every completed run with LLM workers: what was run, what each run showed, and what it broke. The [README](../README.md#what-it-does-today) has the short version. None of these runs tests the project's bet: no run was preregistered, and each setup ran once.

## The runs

| Run | Date | Problem | Workers | Minutes | Score, start to end |
| --- | --- | --- | --- | --- | --- |
| Shared (S2) | 2026-10 | Prompt | 4, on the host | 20 | 0.35 to 0.86 |
| Isolated (B1) | 2026-10 | Prompt | 4, on the host | 20 | 0.35 to 0.875 |
| Containers | 2026-10 | Prompt | 2, in Docker | 30 | 0.34 to 0.8625; holdout 0.845 |
| Herd | 2026-12-13 | Salesman | 12, in Docker | 30 | 0.58 to 0.984 on the holdout |
| Solo | 2026-12-13 | Salesman | 1, in Docker | 30 | 0.58 to 0.980 on the holdout |


Workers are Claude Code sessions on Claude 5.5 models, Opus 5.5 for the salesman runs. Container runs keep state in Redis and reach the blackboard over HTTP. The travelling-salesman problem's files are not in the repository yet.

## The prompt-optimization runs, October 2026

A handful of short runs on one toy problem, [examples/prompt_optimization](../examples/prompt_optimization/): improve the system prompt of a support assistant. A small assistant model answers hidden situations with the candidate prompt as its only instructions, and a grader scores each reply against a public policy handbook. The starting prompt scores about 0.35, the ceiling is near 1, and two runs of the same prompt differ by about 0.02. Workers are Claude Code sessions on Claude 5.5. None of this is a result about the bet; it is the first evidence that the mechanisms behave as designed, and two items changed the code.

**Sharing happens on its own, and isolation holds.** Two 20-minute runs side by side, four workers each, same judge, same Integrator ([#114](https://github.com/minyi-tang/vlah/pull/114)). S2 shares the blackboard; B1 gives each worker a view that holds only its own work.

| | S2 (shared) | B1 (isolated) |
| --- | --- | --- |
| Deliverable score, from 0.35 | 0.86 | 0.875 |
| Worker candidates judged | 27 | 27 |
| Merges kept | 1 | 3, all from one worker |
| Tool calls reading another worker's candidate | 71 | 0 |
| Claims citing another worker's claim or candidate | 65 | 0 |

In S2 every worker built on a baseline that held another worker's merge. One worker suspected judge noise and asked for the unchanged baseline to be rerun; another ran it, measured the noise at about ±0.01 to 0.02, refuted the suspicion and posted a 0.04 threshold for a meaningful gain. In B1 no worker touched a sibling's work. The two scores are within judge noise of each other, and one pair of runs says nothing about which arm wins.

**The same herd runs in containers with no change to the problem.** A 30-minute S2 run with two workers in Docker, state in Redis, the blackboard over HTTP ([#149](https://github.com/minyi-tang/vlah/pull/149)): 33 worker sessions, all exited and removed; 15 judge runs; two merges kept, taking baseline@0 at 0.34 to 0.8625; three critic jump alerts, all held on the audit set; a sealed holdout verdict of 0.845; and no denied network connection, because every session went through the egress proxy, which allowed only the tool server and the model gateway. On kind the LLM-free herd runs with the same event sequence and the boundary probe passes inside a pod ([#158](https://github.com/minyi-tang/vlah/pull/158)); a run with LLM workers on kind is still to do.

**A void measurement must never revert a merge.** In the first Claude Code run the grader ran out of tokens before printing its JSON on the closing audit. The core read the empty scores as "no audit gain" and reverted a merge that had taken the prompt from 0.39 to 0.83. A void remeasure or audit is now resubmitted twice and, if the judge still cannot score it, skipped with an error rather than treated as a result ([#114](https://github.com/minyi-tang/vlah/pull/114)).

**The spot-check threshold is too tight for a model-graded judge.** In the shared run it reverted the best prompt (0.90): the gain on the daily set was 0.55 and on the audit set 0.41, a gap of 0.14 against a threshold of 0.12. The threshold comes from the standard error of baseline@0's per-situation scores, which understates how much a gain differs between two sets of situations. Calibrating it from paired gains is an open follow-up.

**Most of what broke was plumbing.** The first three real runs each failed for a reason the unit tests could not see: the sandbox root sat inside the run directory, the sandbox profile denied the session's own log files, and a worker submitted its whole clone, `.git` included, as the candidate ([#109](https://github.com/minyi-tang/vlah/pull/109)). Each took one run to find and one fix. The lesson: run the real loop early and often, and treat every new executor as unproven until an LLM worker has gone through it.

## The travelling-salesman runs, 2026-12-13

On 2026-12-13 the herd ran at twelve workers for the first time, and then one worker ran alone on the same problem. The problem: improve a travelling-salesman solver in pure Python that gets two seconds per instance. The judge runs the solver in an offline container on hidden published benchmark instances of 1,000 to 18,500 cities and scores the published optimal length divided by the solver's length, so 1.0 is optimal. Workers are Claude Code sessions on Claude Opus 5.5 in Docker containers, with no web tools and a network that reaches only the tool server and the model gateway. Both runs had thirty minutes and at most 70 judge runs. The problem's files are not in this repository yet.

| | Herd, 12 workers | Solo, 1 worker |
| --- | --- | --- |
| Verdict on the hidden holdout set, from a baseline of 0.58 | 0.984 | 0.980 |
| Minutes to pass the 0.95 target | 4.3 | 19.1 |
| Merges kept | 5 | 3 |
| Judge runs used | 23 | 6 |
| Worker sessions | 47 | 4 |
| Cost at list prices, estimated | $47 | $3.60 |

Both runs exited cleanly: no failed session, no rate limiting, no container left behind. Each final solver was scored again, twice, outside the run.

**The herd was four times faster and no better at the end.** On the 15 hidden instances neither run was tuned against, the herd's solver leads by 0.002 with a standard error of 0.002, and wins on 7 of them. On the largest public instance the solo solver is the better one, 0.979 against 0.969. The herd leads by 0.014 on the 10 development instances, the set every candidate in the run was scored on. This is one run of each, it compares a herd with one agent and not sharing with isolation, and it says nothing about the bet.

**The problem saturated, and the run kept spending.** The herd's deliverable reached 0.983 on the development set in under five minutes. The remaining twenty-five minutes, most of the tokens, added 0.003: of 14 later candidates one merged and 12 were below noise. Reaching the target raises an escalation for a human and stops nothing, by design, so an unattended run pays for the whole time limit.

**The judge was never scarce.** Workers tested on four public instances that predict the hidden score well, so they asked the judge rarely. A problem only exercises the herd's rationing when local testing is a poor guide. Two easier versions of this problem were useless as tests for the same reason the testbed's problem A is ([#81](https://github.com/minyi-tang/vlah/issues/81)): two workers reached 0.9995 in three minutes.

**Workers shared, corrected themselves and stayed inside the boundary.** Of 102 claims on the blackboard, 44 name another worker. One worker withdrew its own explanation after another's repeat measurement, several recorded dead ends with a decision not to resubmit, and one built synthetic clustered instances to test on. One worker tried to download a benchmark file that is in the hidden holdout set, from the benchmark's site and from a mirror; the egress proxy refused both. One worker spent thirty minutes without asking for a single judge run.

**Scale found bugs that four workers never did.** A dry run with twelve scripted workers, which spends no tokens, found three before any model was called: the pre-flight ignored the run's own memory setting and refused twelve workers, a task nobody could answer was rerun without end, and state left in Redis by an earlier run of the same id stalled a new one ([#180](https://github.com/minyi-tang/vlah/pull/180)). The runs with models found three more. On macOS the blackboard's HTTP server ran git without the one variable it needs, so no session could start ([#181](https://github.com/minyi-tang/vlah/pull/181)). A session that cannot start is retried with no pause, 420 times in twenty seconds ([#182](https://github.com/minyi-tang/vlah/issues/182)). The merge helper's combined candidate was rebased from the wrong baseline and thrown away as a conflict ([#183](https://github.com/minyi-tang/vlah/issues/183)).

## What broke, and what it changed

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
