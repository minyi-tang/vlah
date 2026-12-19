import { Activity, ArrowUpRight, CircleHelp, FolderOpen, Radio, Search, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";

import { approach_color, build_city, format_score, format_span, holdout_score } from "./city.ts";
import type { Mark } from "./city.ts";
import { Legend, Timeline } from "./CityHud.tsx";
import { CityMap } from "./CityMap.tsx";
import { EventInspector } from "./EventInspector.tsx";
import { RECORDING } from "./recording.ts";
import { event_by_id, event_id, format_seconds, replay_speed, session_at, status_summary, validate_recording } from "./replay.ts";
import type { Recording, Selection } from "./replay.ts";
import { TraceInspector } from "./TraceInspector.tsx";

validate_recording(RECORDING);
const DEFAULT_RECORDING: Recording = RECORDING;
const TICKER_LINES = 6;

function still_recorded(recording: Recording, selection: Selection, at_seconds: number): boolean {
  return selection === null ? false
    : selection.kind === "worker" ? recording.workers.includes(selection.id)
      : selection.kind === "node" ? recording.nodes.some((node) => node.id === selection.id && node.at <= at_seconds)
        : recording.events.some((event) => event_id(event) === selection.id && event.at <= at_seconds);
}

export default function App(): ReactElement {
  const [recording, set_recording] = useState<Recording>(DEFAULT_RECORDING);
  const [time, set_time] = useState(0);
  const [playing, set_playing] = useState(() => !matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [chosen_speed, set_speed] = useState<number | null>(null);
  const [selection, set_selection] = useState<Selection>(null);
  const [panel, set_panel] = useState<"workers" | "events" | "source" | "run" | null>(null);
  const [query, set_query] = useState("");
  const [following, set_following] = useState(__FOLLOWS_RUN__);
  const [waiting, set_waiting] = useState(__FOLLOWS_RUN__);
  const [error, set_error] = useState<string | null>(null);
  const [source_label, set_source_label] = useState("CORE RECORDING · SCRIPTED I/O");
  const file_input = useRef<HTMLInputElement>(null);
  const has_followed = useRef(false);
  const city = useMemo(() => build_city(recording), [recording]);
  const speed = chosen_speed ?? replay_speed(recording.duration_seconds);
  const finished = time >= recording.duration_seconds;
  const running = playing && !finished && !following;
  const active_sessions = recording.sessions.filter((session) => session.start <= time && (session.end === null || session.end > time));
  const events = recording.events.filter((event) => event.at <= time);
  const run_state = recording.run_states?.findLast((state) => state.at <= time);
  const status_file = recording.status_files?.findLast((state) => state.at <= time);
  const summary = status_summary(recording, time);
  const run_ended = recording.run_states?.at(-1)?.status.is_running === false;
  const report_visible = recording.report && (recording.report_at === undefined || recording.report_at === null || recording.report_at <= time);
  const floors = city.floors.filter((floor) => floor.at <= time);
  const notes = city.sites.filter((site) => site.kind === "note" && site.worker !== null && site.appears_at <= time);
  const moment = city.moments.findLast((entry) => entry.at <= time && time - entry.at < 1.5 * city.ring_seconds);
  const arm = run_state?.status.arm ?? recording.run_states?.[0]?.status.arm;
  const held_out = report_visible ? holdout_score(recording) : null;

  useEffect(() => {
    if (!running) {
      return;
    } else {
      let frame = 0;
      let previous: number | null = null;
      const advance = (milliseconds: number): void => {
        if (previous !== null && !document.hidden) {
          const delta = (milliseconds - previous) / 1000 * speed;
          set_time((current) => Math.min(recording.duration_seconds, current + delta));
        } else {
          previous = null;
        }
        previous = document.hidden ? null : milliseconds;
        frame = requestAnimationFrame(advance);
      };
      const visibility = (): void => { previous = null; };
      document.addEventListener("visibilitychange", visibility);
      frame = requestAnimationFrame(advance);
      return () => { cancelAnimationFrame(frame); document.removeEventListener("visibilitychange", visibility); };
    }
  }, [running, speed, recording.duration_seconds]);

  useEffect(() => {
    if (!following) {
      return;
    } else {
      const controller = new AbortController();
      let last_content = "";
      let in_flight = false;
      const poll = async (): Promise<void> => {
        if (in_flight) {
          return;
        } else {
          in_flight = true;
        }
        try {
          const response = await fetch("/recording.json", { cache: "no-store", signal: controller.signal });
          if (!response.ok) throw new Error(`Recording endpoint returned HTTP ${response.status}.`);
          else {
            const content = await response.text();
            const next: unknown = JSON.parse(content);
            validate_recording(next);
            if (content !== last_content) {
              set_recording(next);
              set_time(next.duration_seconds);
              set_selection((previous) => still_recorded(next, previous, next.duration_seconds) ? previous : null);
              last_content = content;
            } else {
              // An unchanged file leaves the reader's place and selection alone.
            }
            has_followed.current = true;
            set_waiting(false);
            set_error(null);
            // A finished run publishes nothing more, and its server stops with it: stop asking.
            if (__FOLLOWS_RUN__ && next.run_states?.at(-1)?.status.is_running === false) { set_following(false); set_source_label("RUN FINISHED · FINAL RECORDING"); }
            else set_source_label("OBSERVED RECORDING FILE");
          }
        } catch (failure) {
          const reason = failure instanceof Error ? failure.message : String(failure);
          // A run that has published nothing yet has no earlier recording to keep on screen.
          if (controller.signal.aborted) return;
          else if (__FOLLOWS_RUN__ && !has_followed.current) set_error(reason);
          else set_error(`Recording disconnected: ${reason} The last valid recording is retained.`);
        } finally {
          in_flight = false;
        }
      };
      void poll();
      const interval = window.setInterval(() => { void poll(); }, 2000);
      return () => { controller.abort(); window.clearInterval(interval); };
    }
  }, [following]);

  function select(next: Selection): void {
    set_selection(next);
    if (next) { set_panel(null); set_query(""); } else { return; }
  }
  function seek(next: number): void {
    set_following(false);
    set_playing(false);
    set_time(next);
    set_selection((previous) => still_recorded(recording, previous, next) ? previous : null);
  }
  function restart(): void {
    set_following(false); set_time(0); set_playing(true); set_selection(null);
  }
  // A building rises over part of a ring, so a jump lands just after the moment itself.
  function jump(mark: Mark): void {
    seek(Math.min(recording.duration_seconds, mark.at + 0.3 * city.ring_seconds));
    select(mark.selection);
  }
  async function open_file(file: File): Promise<void> {
    set_following(false);
    try {
      const parsed: unknown = JSON.parse(await file.text());
      validate_recording(parsed);
      set_following(false); set_recording(parsed); set_time(0); set_playing(false);
      set_source_label("IMPORTED RECORDING");
      set_selection(null); set_error(null);
    } catch (failure) {
      set_error(`Could not open ${file.name}: ${failure instanceof Error ? failure.message : String(failure)}`);
    }
  }
  function toggle_panel(name: NonNullable<typeof panel>): void {
    set_panel(panel === name ? null : name);
    set_selection(null);
  }

  const shown_workers = recording.workers.filter((worker) => {
    const session = session_at(recording, worker, time);
    return `${worker} ${session?.goal ?? ""}`.toLowerCase().includes(query.trim().toLowerCase());
  });
  const brand = <div className="city-brand"><strong>vlah</strong><span>herd observatory</span></div>;
  if (waiting) {
    return <main className="city-app">
      <header className="city-header">{brand}</header>
      <div className="replay-waiting" role="status"><h1>Waiting for the run to publish its first recording</h1>
        <p>vlah scores the starting baseline with the judge before any worker starts, which can take a few minutes. This page fills in by itself; it never shows another run in the meantime.</p>
        {error ? <p className="replay-waiting-detail">Last check: {error}</p> : null}</div>
    </main>;
  } else {
    // The recording below is the followed run, the bundled one or an imported file.
  }
  return <main className="city-app" onKeyDown={(event) => { if (event.key === "Escape") { set_selection(null); set_panel(null); } else { return; } }}>
    <a className="skip-link" href="#city-view">Skip to the city</a>
    <header className="city-header">{brand}
      <nav aria-label="Recording tools"><button type="button" aria-pressed={panel === "workers"} onClick={() => toggle_panel("workers")}><Users size={14} /> Workers</button><button type="button" aria-pressed={panel === "events"} onClick={() => toggle_panel("events")}><Activity size={14} /> Event trail</button><button type="button" aria-pressed={panel === "run"} onClick={() => toggle_panel("run")}>Run report</button><button type="button" aria-pressed={panel === "source"} onClick={() => toggle_panel("source")}><CircleHelp size={14} /> Provenance</button></nav>
      <label className="city-search"><Search size={13} /><input aria-label="Find a worker" placeholder="Find a worker or current goal" value={query} onChange={(event) => { set_query(event.target.value); set_panel("workers"); set_selection(null); }} /></label>
    </header>
    {error ? <div className="replay-error" role="alert">{error}<button type="button" aria-label="Dismiss error" onClick={() => set_error(null)}><X size={15} /></button></div> : null}
    <section id="city-view" className="city-view">
      <CityMap recording={recording} city={city} time={time} selection={selection} is_card_open={selection !== null || panel !== null} on_select={select} />
      <div className="hud hud-title">
        <div className="eyebrow">VLAH{typeof arm === "string" ? ` · arm ${arm}` : ""} · <span className={`replay-source${following && !error ? " is-live" : ""}`}>{following ? error ? "RECORDING DISCONNECTED" : "FOLLOWING RECORDING FILE" : source_label}</span></div>
        <div className="city-clock">{format_seconds(time)}</div>
        <h1>{recording.name}</h1>
        <p className="city-sub">a new ring every {format_span(city.ring_seconds)}{summary ? ` · ${summary.phase}${summary.stop_reason ? `, ${summary.stop_reason}` : ""}` : ""}</p>
        {moment ? <p className="panel city-moment" role="status">{moment.text}</p> : null}
      </div>
      <div className="hud hud-ticker"><div className="eyebrow">New notes</div><pre>{notes.slice(-TICKER_LINES).toReversed().map((site) => `+ ${site.label}`).join("\n")}</pre></div>
      <div className="hud hud-foot">
        <div className="panel hud-stats" aria-label="Observed runtime state">
          <div><b>{floors.length === 0 ? "—" : floors.at(-1)!.score === null ? floors.at(-1)!.node_id.replace("baseline@", "#") : format_score(floors.at(-1)!.score!)}</b><span>{floors.at(-1)?.score === null ? "baseline" : "score"}</span></div>
          <div><b>{Math.max(0, floors.length - 1)}</b><span>merged</span></div>
          <div><b>{notes.length}</b><span>notes</span></div>
          {summary ? <div><b>{summary.judge_runs_used}</b><span>judge runs{summary.judge_run_cap === null ? "" : ` of ${summary.judge_run_cap}`}</span></div> : <div><b>{events.filter((event) => event.kind === "result_ready").length}</b><span>judged results</span></div>}
          <div><b>{active_sessions.length}</b><span>of {recording.workers.length - 1} workers at work</span></div>
          {summary ? <div><b>{summary.tasks_waiting}</b><span>tasks waiting</span></div> : null}
          {held_out === null ? null : <div><b>{format_score(held_out)}</b><span>on held-out data</span></div>}
        </div>
        <Legend city={city} />
      </div>
      {selection ? selection.kind === "event" ? <EventInspector recording={recording} event={event_by_id(recording, selection.id)} on_select={select} on_close={() => set_selection(null)} /> : <TraceInspector key={`${selection.kind}:${selection.id}`} recording={recording} selection={selection} time={time} on_select={select} on_close={() => set_selection(null)} /> : null}
      {panel ? <aside className={`trace-drawer drawer-${panel}`}><header><h2>{panel === "workers" ? `All ${recording.workers.length - 1} workers + compose` : panel === "events" ? "Recorded event trail" : panel === "run" ? "Run snapshots & report" : "Where this view comes from"}</h2><button type="button" aria-label="Close panel" onClick={() => set_panel(null)}><X size={17} /></button></header>
        {panel === "workers" ? <div className="trace-drawer-content">{shown_workers.length === 0 ? <p>No matching worker or current goal.</p> : shown_workers.map((worker) => {
          const session = session_at(recording, worker, time);
          const observed = recording.sessions.some((entry) => entry.actor === worker && entry.start <= time);
          const plot = city.plots.find((entry) => entry.worker === worker);
          return <button type="button" className="trace-worker-row" key={worker} data-worker-id={worker} onClick={() => select({ kind: "worker", id: worker })}><i style={{ background: approach_color(plot?.approach_index ?? -1, "full") }} /><span><strong>{worker}</strong><small>{session?.goal ?? (observed ? "No running session at this recorded moment." : "Session state has not been observed.")}</small></span><em>{session ? "running" : observed ? "idle" : "unknown"}</em></button>;
        })}</div> : panel === "events" ? <div className="trace-drawer-content">{events.toReversed().map((event) =>
          <button type="button" className="trace-event-row" key={event_id(event)} onClick={() => select({ kind: "event", id: event_id(event) })}><time>{format_seconds(event.at)}</time><span>{event.kind.replaceAll("_", " ")}<small>{event.actor} · merge #{event.sequence ?? "unassigned"}</small></span><ArrowUpRight size={13} /></button>
        )}</div> : panel === "run" ? <div className="trace-drawer-content trace-provenance">
          <h3>Recorded RunStatus</h3>{run_state ? <><p>Observed at {format_seconds(run_state.at)}. This is a timestamped snapshot, not an inferred current state.</p><pre className="canonical-event">{JSON.stringify(run_state.status, null, 2)}</pre></> : <p>No RunStatus snapshot was captured at this point.</p>}
          <h3>Recorded status file</h3>{status_file ? <><p>What vlah status showed at {format_seconds(status_file.at)}, without its recent events and per-tick times.</p><pre className="canonical-event">{JSON.stringify(status_file.status, null, 2)}</pre></> : <p>No status file was captured at this point.</p>}
          <h3>Captured report</h3>{report_visible ? <pre className="canonical-event">{JSON.stringify(recording.report, null, 2)}</pre> : <p>No report was captured at this replay position.</p>}
          {recording.report_error ? <p role="alert">Report unavailable: {recording.report_error}</p> : null}
        </div> : <div className="trace-drawer-content trace-provenance">
          <p>{recording.provenance}</p>
          <p>Worker identities do not multiply. A worker's strip of the city holds what the recording says it did: a low block for each ring it was at work, a building for each note it shared, a tower for each candidate the judge scored. Distance from the centre is the time of the record. Where a block sits inside its ring is arranged so that blocks do not overlap, and measures nothing.</p>
          <p>Roads are recorded citations and candidate parents. Checkpoint/context fork is not supported by the current harness, and this view does not invent it. Session completion is not a judge verdict.</p>
          <button type="button" onClick={() => file_input.current?.click()}><FolderOpen size={15} /> Open recording JSON</button>
          <button type="button" aria-pressed={following} onClick={() => { set_playing(false); set_following(!following); }}><Radio size={15} /> {following ? "Stop following recording.json" : "Follow recording.json"}</button>
          <p>File following observes a recorder's published JSON. It does not connect to or launch a production worker. Errors are shown without substituting demo data.</p>
          <code>uv run python -m ui.record_replay</code>
        </div>}
      </aside> : null}
    </section>
    <Timeline city={city} duration_seconds={recording.duration_seconds} time={time} speed={speed} state={following ? "following" : finished ? "finished" : running ? "running" : "paused"}
      can_follow={__FOLLOWS_RUN__ && !following && !run_ended} on_toggle={() => { set_following(false); if (finished) restart(); else set_playing(!playing); }} on_restart={restart}
      on_seek={seek} on_jump={jump} on_speed={set_speed} on_follow={() => { set_playing(false); set_following(true); }} />
    <input ref={file_input} type="file" accept=".json,application/json" className="sr-only" tabIndex={-1} aria-label="Open a recording file" onChange={(event) => { const file = event.target.files?.[0]; if (file) void open_file(file); else { return; } event.target.value = ""; }} />
  </main>;
}
