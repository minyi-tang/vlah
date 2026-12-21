# Herd observatory

One run of a VLAH herd, drawn as a paper model city that grows outward in rings
as the run goes on. Each worker has a strip of the city; what it shared and what
the judge scored stand on that strip as buildings, and every merged baseline adds
a floor to the tower in the middle.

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

## Read the city

- **Distance from the centre is time.** The ground grows by one ring per period:
  30 s for a ten-minute run, and the line under the clock says which. A record
  stands on the ring of its moment. The pills on the near side label the rings.
- **Each worker has one strip,** numbered at the rim. Workers on the same approach
  sit side by side in a district of that approach's colour. On a strip:
  - a low pale block is one ring in which the worker had a session;
  - a house is a file it had changed (from the status file, so real runs only);
  - a building is a note it shared: a white roof is a question, a black roof a
    dead end;
  - a tower is a candidate.
- **A candidate** is a dashed footprint from the moment it is recorded until the
  judge's result arrives. Then it is a tower, taller the further its score is above
  the starting baseline. A merged candidate gets its approach's full colour, a
  black pin and an orange ring on the ground. One that is not merged stays pale;
  it is retained, not deleted or converted into a successful result.
- **The tower in the middle is the baseline.** Each accepted baseline adds a floor,
  edged in the colour of the approach whose candidate was merged, and an orange
  ripple crosses the city. "target reached" marks the tower's height when the run
  recorded that its target was reached.
- **The plaza** holds what belongs to no worker's strip: the Integrator's own
  measurements (grey roofs) and the compose worker's candidates. They stand where
  the hand of a clock would point for the time they were made.
- **Roads** are recorded references: a claim that cites or depends on another, and
  a candidate built on a parent, including multi-parent candidates. The judge's
  result record is filed with the candidate it measured, so its links are the
  tower's.
- Hover names a building. Click one for its recorded state, history and links;
  each link names the source field or session observation that establishes it.
  Click a number at the rim, a low block or a row in **Workers** for a worker: its
  goal, sessions, contributions and the files it changed. The roster and search
  reach every worker and the separate compose slot. A new session is not a new
  worker; an ended session is not a judge verdict.
- Drag turns the city, scroll or pinch zooms, and double-click or **Reset view**
  returns to the whole city. With the city focused, plus and minus zoom, the left
  and right arrows turn it, and Home resets.
- The bar at the bottom plays, pauses, restarts and scrubs. The speed starts at
  the slowest one that replays the whole run in about a minute. Marks on the rail
  are notes (squares in the approach's colour) and judged candidates (dots, filled
  when merged); click one to jump there and inspect it. A recording with more than
  60 notes shows them as thin ticks. Scrubbing back removes later buildings; the
  workers remain.
- The event trail preserves canonical event types and merge sequence numbers.
  Every event is inspectable, including events without a building. Its complete
  canonical envelope and payload are retained, not only the fields used to draw
  the city. Candidate history exposes recorded result payloads, including sample
  counts, without fabricating scores or counting every contribution as a judge run.
- The numbers at the bottom left are, for the replay position: the baseline's
  score, the merges, the notes, the judge runs used against their cap, the workers
  with a running session, the tasks waiting, and the held-out score once the report
  has it. Judge runs and tasks waiting come from the status file `vlah status`
  reads, so the bundled recording, which has none, shows its judged results
  instead. A candidate's state carries the score and paired gain its result event
  recorded, and a baseline's detail its mean score.
- **Run report** shows captured `RunStatus` snapshots, the status file and the complete `Report`,
  including the deliverable, baselines and standing metrics. Snapshots have
  observation times; a later report is not revealed while replaying earlier work.
  Missing holdout results remain `null`, not zero or a simulated verdict.
- Reduced-motion users start paused, and the city does not glide when a panel
  opens. Inspection tabs work with arrow keys, Home and End. Narrow screens retain
  search, touch navigation and inspection.

What is arranged and not measured: where a block sits inside its ring and strip is
chosen so that blocks do not overlap, and a block stands a few rings further out
when its own ring is full. The slow turn of the city during a replay is decoration.
A recording's buildings never move while you replay it. While the page follows a
live run they move only when a worker starts its first session late, when a new
approach appears, or, before the status file has given the run's time limit, when
the recording outgrows its ring period.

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

## Visual direction

Coordination lives in [issue #111](https://github.com/minyi-tang/vlah/issues/111).
Start an alternative in a separate branch.

The user chose this look after rejecting a dark night-sky graph and a report-like
sheet: a model city on warm paper, small cream blocks with coloured roofs, black
pins on merged work, one serif for the clock, and quiet panels in the corners. The
important distinction is **one space to explore**, not cards replacing one
another. This is a reference, not a restriction on a different presentation the
user explicitly requests for a variant.

Keep the meaning of the picture fixed: workers, tasks, sessions, claims,
candidates and baselines are different entities. Growth and recombination come
from recorded references and events, not a timed worker-spawning animation.
Do not change the recording, runtime policies, or frozen contracts just to make
an alternative look more active.

| Area | Starting points |
|---|---|
| Overall composition and controls | `src/App.tsx`, `src/CityHud.tsx`, `src/city.css`, `src/styles.css` |
| What stands where: districts, strips, rings, buildings, roads and the tower | `build_city` in `src/city.ts` |
| Drawing, picking and the pointer | `src/city_draw.ts`, `src/CityMap.tsx` |
| Inspection | `src/TraceInspector.tsx`, `src/EventInspector.tsx` |
| Shared semantics to preserve | Recording projection and validation in `src/replay.ts`; the recorder in `vlah/observatory/`; generated recording files |

The typefaces (Newsreader, IBM Plex Sans and Mono) are npm packages, so the page
needs no network once `npm ci` has run. A checkout whose `npm ci` is older than
this view must run it again, or the page fails to load.

For a comparable visual review, use the same committed recording and capture
the overview at 29 seconds, a multi-parent candidate's Links panel, and a 390×844
worker inspection. The desktop reference is 1440×900.
`UI_ARTIFACTS_DIR` makes the browser checks save these views.

Baseline screenshots: [overview](visual-baseline/city-overview.jpg),
[candidate lineage](visual-baseline/city-lineage.jpg),
[narrow inspection](visual-baseline/city-narrow.jpg).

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
| Canonical `Event` | Every current `EventType`, all envelope fields and every payload are recorded using the core serializer. Generic events remain inspectable without inventing buildings. |
| `vlah run`, `vlah ui` | `vlah run` records and serves the page unless told `--no-ui`, on one machine and on the Docker stack (`--stack docker`); `vlah ui` serves a run's recording again. `vlah arm run` (the testbed's entry point) does not record. |
| Status file | The recording keeps the run's `status.json` whenever it changes, without its recent events and the times that move on every tick. |
| Local runtime | `RecordingAssembly` / `start_recorded` integrate with the current `LocalHerd`. `events`, `status`, `report`, `stop`, and `wait` retain their runtime results. Captured status/report data is available to the UI. |
| Executor port | Calls delegate to the supplied executor; actual lifecycle observations keep worker and task identity separate. Unsupported checkpoint/restore remains unsupported. |
| Blackboard / Indexer | Public snapshots, ordered merged events and derived claim state are read through existing interfaces. No blackboard writes, private transcript reads, or new judging policy are introduced. |
| Project statement | The city represents retained evidence, reuse, candidate combination and feedback on a moving baseline. It does not claim to prove H1, implement the scorecard, or implement roadmap features that the runtime itself does not yet provide. |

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
recorder fails there. CI's `ui` job runs the other three (`npm test`,
`npm run build` and the browser checks) on every pull request.

The checks cover schema failures, chronological projection, retained failures,
actual multi-parent relationships, worker/session identity, where buildings stand
and that they never move as records arrive, picking and zoom, live-file errors,
recording imports and real touch input.
The Python tests also verify that observing a blackboard does not mutate it.
