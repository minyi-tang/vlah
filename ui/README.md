# Herd observatory

A dark, continuously zoomable view of VLAH's work: fixed worker identities move
among recorded tasks and contributions while candidate ancestry, evidence reuse,
integration and failures leave a persistent causal graph.

**The included recording runs real VLAH components with scripted in-memory
workers, clock and judge. It is not a production run, a benchmark result, or a
simulation of workers multiplying.** No LLM calls or paid judge runs are made.

## Run

Use Node.js 22.18 or newer:

```bash
cd ui
npm ci
npm run dev
```

The generated recording is committed, so viewing it does not require Python.
Keep the server on loopback; this is not an authenticated remote deployment.

## Watch a real run

In a source checkout, `vlah run` records the run and serves this page on it:

```bash
npm --prefix ui ci                        # once
uv run vlah run my-problem --workers 8    # prints: dev UI: http://127.0.0.1:<port>/
uv run vlah ui my-problem                 # the same page on a run again, live or finished
```

- The page opens in your browser when `vlah run` is started from a terminal. From a
  script or a log redirect it only prints the address.
- It follows that run from the first moment and never shows the bundled recording.
  Until the run has published something (vlah scores the baseline with the judge
  first) it shows a waiting screen.
- The recording is `<problem>/.herd/runs/<run id>/recording.json`. A resumed run
  starts a new one and keeps the earlier process's as `recording-<time>.json`.
- The server is a child of `vlah run`: it stays up through Ctrl-C while the
  Integrator closes out, stops when the run has ended, and exits by itself if vlah
  is killed. Its output is `dev-ui.log` beside the recording.
- `--no-ui` turns the recording and the page off.
- Without Node.js or `ui/node_modules`, or with vlah installed from a wheel (the
  page's source is not in the package), the run says so in one line and goes on. It
  still records, so `vlah ui` can show it later from a checkout.

The recorder is `vlah/observatory/`; it only reads. A recording that cannot be
written is logged and never changes the run.

## Explore

- Scroll or pinch to zoom continuously, drag to pan, or select an approach,
  worker or artifact. Existing positions do not rearrange when records arrive.
  Plus/minus zoom, arrow keys pan, and Home/Escape return to the overview.
- White lights are workers, diamonds are candidates, and bright milestones are
  baselines. Historical tasks and claims remain visible. Failed work is retained,
  not deleted or converted into a successful result.
- Click a worker for its observed goal, sessions and contributions. The roster
  and search reach all 100 configured workers and the separate compose slot.
  A new session is not a new worker; an ended session is not a judge verdict.
- Click an artifact for its recorded state, history and causal links. Each link
  names the source field or session observation that establishes it. Multi-parent
  candidates and baseline integration are joins, not forced into a single tree.
- Pause, replay, change speed, or scrub backward. Future artifacts and edges
  disappear on rewind, but worker identities remain. Motion illustrates the
  observations; it does not claim to measure physical motion or percent complete.
- The event trail preserves canonical event types and merge sequence numbers.
  Every event is inspectable, including events without a graph node. Its complete
  canonical envelope and payload are retained, not only the fields used to draw
  the graph. Candidate history exposes recorded result payloads, including sample counts,
  without fabricating scores or counting every contribution as a judge run.
- The line under the title shows, for the replay position, the baseline's score,
  the judge runs used against their cap, the tasks waiting and the run's phase.
  They come from the status file `vlah status` reads, so the bundled recording,
  which has none, does not show them. A candidate's state carries the score and
  paired gain its result event recorded, and a baseline's detail its mean score.
- **Run report** shows captured `RunStatus` snapshots, the status file and the complete `Report`,
  including the deliverable, baselines and standing metrics. Snapshots have
  observation times; a later report is not revealed while replaying earlier work.
  Missing holdout results remain `null`, not zero or a simulated verdict.
- Reduced-motion users start paused; camera navigation becomes immediate and
  decorative meteor trails are hidden. Inspection tabs work with arrow keys,
  Home and End. Narrow screens retain search, touch navigation and inspection.

## Where the recording comes from

From the repository root, with its development dependencies installed:

```bash
uv run python -m ui.record_replay
```

This regenerates `src/recording.ts` and `public/recording.json`. The workload
makes scripted choices, but its queue, leases, merged claims, evaluation results,
result follow-ups, candidate validation and Integrator decisions run through the
actual repository implementations. It uses:

- `RunFanout` for merged-event delivery and routing of result follow-ups.
- `KeyValueTaskQueue`, `KeyValueLeases`, `StoreIndexer` and `KeyValueRouter`.
- `LadderEvalService` with an in-memory slow source.
- `HerdIntegrator` and the shared merger, including integration failures,
  compose work, interactions and baseline advances.
- The existing `MemoryExecutor`, `ScriptedHarness` and stepped runtime.

The recording contains 100 worker identities plus compose, repeated sessions
on those identities, multi-parent candidates, failed-integration follow-ups
and accepted baselines. Regeneration is tested for byte-for-byte determinism.
Its synthetic scores have no meaning as an experiment or arm comparison.

## Visual baseline for alternatives

Coordination lives in [issue #111](https://github.com/minyi-tang/vlah/issues/111).
Start an alternative from its published baseline commit, in a separate branch;
do not modify the shared baseline branch. The issue remains the reference for
this implementation, not a claim that every alternative has already been assigned.

The user likes the current dark, sci-fi visual direction: small lights in a
large night sky, meteor-like traces, continuous camera movement, and detail
emerging as you approach. The important distinction is **one space to explore**,
not cards replacing one another. This is a reference, not a restriction on a
different presentation the user explicitly requests for a variant.

Keep the meaning of the picture fixed: workers, tasks, sessions, claims,
candidates and baselines are different entities. Growth and recombination come
from recorded references and events, not a timed worker-spawning animation.
Do not change the recording, runtime policies, or frozen contracts just to make
an alternative look more active.

| Area | Starting points |
|---|---|
| Overall composition and controls | `src/App.tsx`, `src/replay.css`, `src/night.css` |
| Scene, marks, trails and selection | `src/CausalMap.tsx` |
| Spatial layout and camera | `layout_recording` in `src/replay.ts`, `src/spatial.ts`, `src/useWorldCamera.ts` |
| Inspection | `src/TraceInspector.tsx`, `src/EventInspector.tsx` |
| Shared semantics to preserve | Recording projection and validation in `src/replay.ts`; the recorder in `vlah/observatory/`; generated recording files |

For a comparable visual review, use the same committed recording and capture
the overview at 29 seconds, a multi-parent candidate's Links panel at the end,
and a 390×844 worker inspection. The desktop reference is 1440×900.
`UI_ARTIFACTS_DIR` makes the browser checks save these views.

Baseline screenshots: [overview](visual-baseline/causal-overview.jpg),
[candidate lineage](visual-baseline/causal-lineage.jpg),
[narrow inspection](visual-baseline/causal-narrow.jpg).

## Attach the recorder yourself

`vlah run` does this for you. From Python, wrap the assembly and start the herd
through the recorder:

```python
from vlah.observatory.live import RecordingAssembly, start_recorded

herd = build_herd(problem, arm, RecordingAssembly(assembly), run_id, ...)
run = start_recorded(herd, run_root / "recording.json")
```

This prepares the run, lets its Indexer rebuild, captures the public snapshot,
and then starts workers. The wrapper installs `ObservedExecutor` before worker
dependencies are built. The returned run preserves `events()`, `status()`,
`stop()`, `report()` and `wait()`; stopping or waiting for completion closes
the recorder after the runtime's closeout. While the run lasts it also records
the status after every supervisor poll.

`TraceRecorder` (`vlah/observatory/recording.py`) consumes an existing blackboard
and Indexer through their public interfaces. It reads the initial public snapshot,
subscribes to subsequent merges and atomically publishes JSON. It never writes to
the blackboard, installs hooks, opens push credentials or reads private evaluation
material. A changing initial snapshot is rejected; attach before execution, not
midway through startup. Pre-attachment artifacts are a snapshot, not invented
historical timestamps, which is what a resumed run's earlier work looks like.

`ObservedExecutor` (`vlah/observatory/executor.py`) forwards the Executor contract
and records successful starts, observed exits and interrupt replacements.
Restarting a session keeps its task and worker identities. Checkpoint/state bytes
and transcript contents are never recorded. Without this instrumentation, session
state remains **unobserved**; claim publication does not manufacture a running
task or imply adoption.

Started by hand (`npm run dev`), the page opens the bundled recording.
**Provenance → Follow recording.json** then follows `public/recording.json`, and
**Open recording JSON** loads a saved recording locally in the browser without
uploading it; any run's `recording.json` opens this way. Following preserves the
selected object; HTTP and schema failures show an error and keep the last valid
recording. Started by vlah, the server answers `/recording.json` with the run's
own file (`VLAH_RECORDING`, see `vite.config.ts`).

The observer does not add context-fork support to the current harness. Design
D5 requires full conversation, sandbox and tool-state inheritance; an ordinary
`result_ready` event instead creates a follow-up task. The UI only draws the
relationships present in its input.

## Current interface coverage

| Surface | Supported boundary |
|---|---|
| Canonical `Event` | Every current `EventType`, all envelope fields and every payload are recorded using the core serializer. Generic events remain inspectable without inventing graph nodes. |
| `vlah run`, `vlah ui` | `vlah run` records and serves the page unless told `--no-ui`, on one machine and on the Docker stack (`--stack docker`); `vlah ui` serves a run's recording again. `vlah arm run` (the testbed's entry point) does not record. |
| Status file | The recording keeps the run's `status.json` whenever it changes, without its recent events and the times that move on every tick. |
| Local runtime | `RecordingAssembly` / `start_recorded` integrate with the current `LocalHerd`. `events`, `status`, `report`, `stop`, and `wait` retain their runtime results. Captured status/report data is available to the UI. |
| Executor port | Calls delegate to the supplied executor; actual lifecycle observations keep worker and task identity separate. Unsupported checkpoint/restore remains unsupported. |
| Blackboard / Indexer | Public snapshots, ordered merged events and derived claim state are read through existing interfaces. No blackboard writes, private transcript reads, or new judging policy are introduced. |
| Project statement | The graph represents retained evidence, reuse, candidate combination and feedback on a moving baseline. It does not claim to prove H1, implement the scorecard, or implement roadmap features that the runtime itself does not yet provide. |

This is compatibility with the **current implemented local interfaces**, not a
claim that the planned SDK, every future infrastructure adapter, or all
PI/Planner/checkpoint workflows are implemented. Frozen contract files remain
unchanged.

## Verification

```bash
npm test
npm run build
npm run test:recording
npx playwright install chromium
npm run test:browser
```

Alternatively, use an installed Chrome with
`PLAYWRIGHT_CHANNEL=chrome npm run test:browser`.
Browser checks start and close their own local server. Set `UI_ARTIFACTS_DIR`
to retain overview, lineage and narrow-screen screenshots.

`npm run test:recording` runs `tests/unit/observatory/`, which the repository's
default `uv run pytest` and CI run too, so a change to the runtime that breaks the
recorder fails there. The browser checks are run by hand.

The checks cover schema failures, chronological projection, retained failures,
actual multi-parent relationships, worker/session identity, stable geometry,
camera continuity, live-file errors, recording imports and real touch input.
The Python tests also verify that observing a blackboard does not mutate it.
