import { event_target, format_seconds } from "./replay.ts";
import type { EntitySelection, JsonObject, JsonValue, Recording, TraceNode, TraceSession } from "./replay.ts";

export type Shade = "full" | "mid" | "pale";
// Neighbouring colours in this order stay apart for readers with and without full colour vision
// (the dataviz palette validator, light mode, against the ground #ECE1CC). Change them only with it.
const APPROACH_SHADES: Record<Shade, readonly string[]> = {
  full: ["#D8642E", "#E3A83B", "#72B887", "#1B8D74", "#8D6AAA", "#BE884D"],
  mid: ["#E2926A", "#EAC070", "#99CCA8", "#5AAC9A", "#B49CC6", "#D0B08C"],
  pale: ["#EDBFA5", "#F1D9A6", "#C0DFC9", "#98CCC0", "#D9CCE3", "#E6D3BC"],
};
// A seventh approach gets no generated hue: it shares this stone and keeps its own district label.
const STONE_SHADES: Record<Shade, string> = { full: "#8E8377", mid: "#B5ACA1", pale: "#D9D2C8" };

export function approach_color(approach_index: number, shade: Shade): string {
  return APPROACH_SHADES[shade][approach_index] ?? STONE_SHADES[shade];
}

export type Roof = "lot" | "house" | "note" | "question" | "dead end" | "candidate" | "record";
export interface Site {
  id: string; kind: "lot" | "house" | "note" | "candidate";
  x: number; y: number; half_width: number; height: number;
  appears_at: number; judged_at: number | null; merged_at: number | null; failed_at: number | null;
  worker: string | null; approach_index: number; roof: Roof;
  selection: EntitySelection; label: string;
}
export interface Plot { worker: string; label: string; approach_index: number; degrees: number }
export interface District { approach: string; label: string; approach_index: number; start_degrees: number; middle_degrees: number }
export interface Floor { node_id: string; at: number; top: number; approach_index: number; author: string | null; score: number | null }
export interface Road { from_site: string; to_site: string; from: readonly [number, number]; to: readonly [number, number]; at: number; workers: readonly (string | null)[] }
export interface Mark { id: string; at: number; kind: "note" | "candidate" | "target"; roof: Roof; approach_index: number; is_merged: boolean; label: string; selection: EntitySelection | null }
export interface Moment { at: number; text: string }
export interface City {
  planned_seconds: number; ring_seconds: number; plaza_radius: number; tower_half_width: number; plot_degrees: number;
  districts: readonly District[]; plots: readonly Plot[]; sites: readonly Site[]; roads: readonly Road[]; floors: readonly Floor[];
  marks: readonly Mark[]; moments: readonly Moment[]; approaches: readonly string[];
  site_of_node: ReadonlyMap<string, string>;
}

export const TOWER_SITE = "tower";
const GAP_DEGREES = 6;
const RING_DEPTH = 9.8;
const MINIMUM_PLAZA_RADIUS = 40;
const PLOT_ARC = 7;
const MAXIMUM_RING_COUNT = 30;
const RING_SECONDS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400];
const CELL = 12;
const CLEARANCE = 1.5;
const ROAD_RELATIONS = ["cites", "depends on", "candidate parent"];
const NOTE_HEIGHTS: Record<string, number> = { insight: 17, "dead end": 7 };
const MAXIMUM_TOWER_HEIGHT = 110;

function json_object(value: JsonValue | undefined): JsonObject | null {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as JsonObject : null;
}

function json_number(value: JsonValue | undefined): number | null {
  return typeof value === "number" ? value : null;
}

export function radius_at(city: City, seconds: number): number {
  return city.plaza_radius + seconds / city.ring_seconds * RING_DEPTH;
}

export function ground_point(radius: number, degrees: number): [number, number] {
  const radians = degrees * Math.PI / 180;
  return [radius * Math.sin(radians), -radius * Math.cos(radians)];
}

export function approach_label(approach: string): string {
  const name = approach.replace(/^a-(?=\D)/, "");
  return name === approach ? approach : name.replaceAll("-", " ");
}

export function worker_label(worker: string): string {
  return worker.replace(/^worker-/, "");
}

export function format_score(score: number): string {
  return String(Number(score.toPrecision(4)));
}

export function format_span(seconds: number): string {
  return seconds >= 3600 ? `${seconds / 3600} h` : seconds >= 60 ? `${seconds / 60} min` : `${seconds} s`;
}

// How far a score has come from the starting baseline, squeezed into 0..1 so no later score rescales earlier buildings.
function progress(score: number | null, start: number | null): number | null {
  return score === null || start === null ? null : 1 - Math.exp(-3 * Math.max(0, (score - start) / Math.max(Math.abs(start), 1e-9)));
}

function baseline_scores(recording: Recording): Map<number, number> {
  const scores = new Map<number, number>();
  for (const snapshot of recording.status_files ?? []) {
    const baseline = json_object(snapshot.status.baseline);
    const index = json_number(baseline?.k);
    const score = json_number(baseline?.score);
    if (index !== null && score !== null && !scores.has(index)) scores.set(index, score);
    else continue;
  }
  const reported = recording.report?.baselines;
  for (const entry of Array.isArray(reported) ? reported : []) {
    const baseline = json_object(entry);
    const index = json_number(baseline?.k);
    const per_seed = Array.isArray(baseline?.per_seed) ? baseline.per_seed.filter((score): score is number => typeof score === "number") : [];
    if (index !== null && per_seed.length > 0 && !scores.has(index)) scores.set(index, per_seed.reduce((sum, score) => sum + score, 0) / per_seed.length);
    else continue;
  }
  return scores;
}

function judged_scores(recording: Recording): Map<string, number> {
  const scores = new Map<string, number>();
  for (const event of recording.events) {
    const score = json_number(json_object(event.canonical?.data)?.score);
    const node_id = event.kind === "result_ready" || event.kind === "remeasure_ready" ? event_target(recording, event) : null;
    if (node_id !== null && score !== null && !scores.has(node_id)) scores.set(node_id, score);
    else continue;
  }
  return scores;
}

function files_first_seen(recording: Recording): { worker: string; file: string; at: number }[] {
  const seen = new Set<string>();
  const files: { worker: string; file: string; at: number }[] = [];
  for (const snapshot of recording.status_files ?? []) {
    for (const entry of Array.isArray(snapshot.status.workers) ? snapshot.status.workers : []) {
      const worker = json_object(entry);
      const agent = worker?.agent;
      for (const file of typeof agent === "string" && Array.isArray(worker?.files_touched) ? worker.files_touched : []) {
        if (typeof agent === "string" && typeof file === "string" && !seen.has(`${agent}\n${file}`)) {
          seen.add(`${agent}\n${file}`);
          files.push({ worker: agent, file, at: snapshot.at });
        } else {
          continue;
        }
      }
    }
  }
  return files;
}

export function files_of_worker(recording: Recording, worker: string, at_seconds: number): { file: string; at: number }[] {
  return files_first_seen(recording).filter((entry) => entry.worker === worker && entry.at <= at_seconds);
}

export function holdout_score(recording: Recording): number | null {
  return json_number(json_object(recording.report?.metrics)?.holdout_score);
}

export function build_city(recording: Recording): City {
  const nodes = new Map(recording.nodes.map((node) => [node.id, node]));
  const last_status = recording.status_files?.at(-1)?.status;
  const started = json_number(last_status?.started_ts);
  const deadline = json_number(last_status?.deadline_ts);
  const planned_seconds = Math.max(recording.duration_seconds, started !== null && deadline !== null ? deadline - started : 0);
  const ring_seconds = RING_SECONDS.find((seconds) => planned_seconds / seconds <= MAXIMUM_RING_COUNT) ?? RING_SECONDS.at(-1)!;

  const approaches = [...new Set(recording.nodes.filter((node) => node.kind === "task").map((node) => node.approach))].sort();
  const approach_index = (approach: string): number => approaches.indexOf(approach);
  const sessions_by_worker = new Map<string, TraceSession[]>();
  for (const session of recording.sessions.toSorted((left, right) => left.start - right.start)) {
    sessions_by_worker.set(session.actor, [...sessions_by_worker.get(session.actor) ?? [], session]);
  }
  const home_approach = (worker: string): string | null => {
    const first = sessions_by_worker.get(worker)?.[0];
    return first ? nodes.get(first.task)?.approach ?? null : null;
  };
  // The compose worker builds on the merged baseline, so its work stands on the plaza, not in a district.
  const ring_workers = recording.workers.filter((worker) => worker !== recording.compose_actor);
  const groups = [...approaches.map((approach) => ({ approach, workers: ring_workers.filter((worker) => home_approach(worker) === approach) })),
    { approach: "", workers: ring_workers.filter((worker) => home_approach(worker) === null) }].filter((group) => group.workers.length > 0);
  const gap_degrees = groups.length > 1 ? GAP_DEGREES : 0;
  const plot_degrees = (360 - groups.length * gap_degrees) / Math.max(1, ring_workers.length);
  const plaza_radius = Math.max(MINIMUM_PLAZA_RADIUS, PLOT_ARC / (plot_degrees * Math.PI / 180));
  const tower_half_width = 9 * Math.min(1.7, Math.sqrt(plaza_radius / MINIMUM_PLAZA_RADIUS));
  const radius = (seconds: number): number => plaza_radius + seconds / ring_seconds * RING_DEPTH;

  const districts: District[] = [];
  const plots: Plot[] = [];
  for (const [group_index, group] of groups.entries()) {
    const first_degrees = plots.length * plot_degrees + group_index * gap_degrees;
    districts.push({ approach: group.approach, label: group.approach === "" ? "not started" : approach_label(group.approach), approach_index: approach_index(group.approach),
      start_degrees: first_degrees, middle_degrees: first_degrees + gap_degrees / 2 + group.workers.length * plot_degrees / 2 });
    for (const worker of group.workers) {
      plots.push({ worker, label: worker_label(worker), approach_index: approach_index(group.approach), degrees: (plots.length + 0.5) * plot_degrees + (group_index + 0.5) * gap_degrees });
    }
  }
  const plot_of = new Map(plots.map((plot) => [plot.worker, plot]));

  const sites: Site[] = [];
  const occupied = new Map<string, Site[]>();
  const cell_key = (x: number, y: number): string => `${Math.floor(x / CELL)},${Math.floor(y / CELL)}`;
  const is_clear = (x: number, y: number, half_width: number): boolean => {
    for (const column of [-CELL, 0, CELL]) {
      for (const row of [-CELL, 0, CELL]) {
        for (const other of occupied.get(cell_key(x + column, y + row)) ?? []) {
          if (Math.hypot(x - other.x, y - other.y) < half_width + other.half_width + CLEARANCE) return false;
          else continue;
        }
      }
    }
    return true;
  };
  const add_site = (site: Site): Site => {
    sites.push(site);
    occupied.set(cell_key(site.x, site.y), [...occupied.get(cell_key(site.x, site.y)) ?? [], site]);
    return site;
  };
  // A place on a worker's plot: its ring for that moment first, then the rings beside it.
  const on_plot = (plot: Plot, at_seconds: number, fractions: readonly number[], half_width: number): [number, number] => {
    for (const outward of [0, 7, -7, 14, 21, 28, 35, 42, 49, 56]) {
      for (const fraction of fractions) {
        const point = ground_point(radius(at_seconds) + outward, plot.degrees + fraction * plot_degrees);
        if (is_clear(point[0], point[1], half_width)) return point;
        else continue;
      }
    }
    return ground_point(radius(at_seconds), plot.degrees + fractions[0] * plot_degrees);
  };
  // The plaza reads as a clock face: a record sits where the hand was when it was made.
  const on_plaza = (at_seconds: number, half_width: number): [number, number] => {
    const plaza_ring = plaza_radius * 0.58;
    const step_degrees = (2 * half_width + 2) / plaza_ring * 180 / Math.PI;
    for (const inward of [0, 8, -8]) {
      for (const turn of [0, 1, -1, 2, -2, 3, -3]) {
        const point = ground_point(plaza_ring - inward, 360 * at_seconds / planned_seconds + turn * step_degrees);
        if (is_clear(point[0], point[1], half_width)) return point;
        else continue;
      }
    }
    return ground_point(plaza_ring, 360 * at_seconds / planned_seconds);
  };

  const scores = baseline_scores(recording);
  const start_score = scores.get(Math.min(...scores.keys())) ?? null;
  const judged = judged_scores(recording);
  const evidence_host = new Map<string, string>();
  for (const edge of recording.edges) {
    if (edge.relation === "evidence" && nodes.get(edge.source)?.kind === "candidate" && !evidence_host.has(edge.target)) evidence_host.set(edge.target, edge.source);
    else continue;
  }
  const state_time = (node: TraceNode, prefixes: readonly string[]): number | null => node.states.find((state) => prefixes.some((prefix) => state.status.startsWith(prefix)))?.at ?? null;
  const site_of_node = new Map<string, string>();
  const builds: { at: number; order: number; node: TraceNode | null; worker: string; file: string }[] = [
    ...recording.nodes.map((node) => ({ at: node.at, order: node.order, node, worker: node.actor, file: "" })),
    ...files_first_seen(recording).map((entry) => ({ at: entry.at, order: Number.MAX_SAFE_INTEGER, node: null, worker: entry.worker, file: entry.file })),
  ].sort((left, right) => left.at - right.at || left.order - right.order || left.file.localeCompare(right.file));
  let note_count = 0;
  for (const build of builds) {
    const plot = plot_of.get(build.worker);
    const node = build.node;
    const blank = { judged_at: null, merged_at: null, failed_at: null };
    if (node === null && plot) {
      const point = on_plot(plot, build.at, [-0.36, -0.43, -0.25, -0.11], 3.5);
      add_site({ ...blank, id: `house:${build.worker}:${build.file}`, kind: "house", x: point[0], y: point[1], half_width: 3.5, height: 6.5, appears_at: build.at,
        worker: build.worker, approach_index: plot.approach_index, roof: "house", selection: { kind: "worker", id: build.worker }, label: `${build.worker} · ${build.file}` });
    } else if (node === null || node.kind === "task") {
      continue;
    } else if (node.kind === "baseline") {
      site_of_node.set(node.id, TOWER_SITE);
    } else if (node.kind === "claim" && !recording.workers.includes(node.actor) && site_of_node.has(evidence_host.get(node.id) ?? "")) {
      // A judge's result record is part of the candidate it measured.
      site_of_node.set(node.id, site_of_node.get(evidence_host.get(node.id)!)!);
    } else {
      const is_record = !recording.workers.includes(node.actor);
      const is_candidate = node.kind === "candidate";
      const half_width = is_record ? 3.6 : is_candidate ? 5 : 4.3;
      note_count += is_candidate || !plot ? 0 : 1;
      const point = !plot ? on_plaza(node.at, half_width)
        : on_plot(plot, node.at, is_candidate ? [0.36, 0.43, 0.29] : note_count % 2 ? [0.18, -0.18, 0, 0.29] : [-0.18, 0.18, 0, -0.29], half_width);
      const risen = progress(judged.get(node.id) ?? null, start_score);
      add_site({ id: node.id, kind: is_candidate ? "candidate" : "note", x: point[0], y: point[1], half_width,
        height: is_record ? 8 : is_candidate ? 14 + 30 * (risen ?? 0.5) : NOTE_HEIGHTS[node.title] ?? 12,
        appears_at: node.at, judged_at: is_candidate ? state_time(node, ["result ready", "remeasured"]) : null,
        merged_at: is_candidate ? state_time(node, ["integrated"]) : null, failed_at: is_candidate ? state_time(node, ["integration failed"]) : null,
        worker: recording.workers.includes(node.actor) ? node.actor : null, approach_index: approach_index(node.approach),
        roof: is_record ? "record" : is_candidate ? "candidate" : node.title === "question" ? "question" : node.title === "dead end" ? "dead end" : "note",
        selection: { kind: "node", id: node.id }, label: is_candidate ? `${node.actor} · ${node.title.toLowerCase()}` : `${node.actor} · ${node.title}` });
      site_of_node.set(node.id, node.id);
    }
  }
  // Lots go in last and give way: a ring that a building already fills gets no lot for that worker.
  for (let ring = 0; (ring + 0.5) * ring_seconds < recording.duration_seconds; ring += 1) {
    const middle = (ring + 0.5) * ring_seconds;
    for (const [plot_index, plot] of plots.entries()) {
      const session = sessions_by_worker.get(plot.worker)?.find((entry) => entry.start <= middle && (entry.end === null || middle <= entry.end));
      const jitter = ((ring * 5 + plot_index * 3) % 7 - 3) * 0.057;
      const point = session ? [jitter, 0, 0.115, -0.115, 0.23, -0.23, 0.43, -0.43].map((fraction) => ground_point(radius(middle), plot.degrees + fraction * plot_degrees)).find((spot) => is_clear(spot[0], spot[1], 3.1)) : undefined;
      if (session && point) {
        add_site({ id: `lot:${plot.worker}:${ring}`, kind: "lot", x: point[0], y: point[1], half_width: 3.1, height: 2.6, appears_at: middle, judged_at: null, merged_at: null, failed_at: null,
          worker: plot.worker, approach_index: plot.approach_index, roof: "lot", selection: { kind: "worker", id: plot.worker }, label: `${plot.worker} · ${session.kind.replaceAll("_", " ")}` });
      } else {
        continue;
      }
    }
  }

  const site_by_id = new Map(sites.map((site) => [site.id, site]));
  const roads: Road[] = [];
  const road_keys = new Set<string>();
  for (const edge of recording.edges) {
    const from_site = site_of_node.get(edge.source);
    const to_site = site_of_node.get(edge.target);
    if (!ROAD_RELATIONS.includes(edge.relation) || !from_site || !to_site || from_site === to_site || road_keys.has(`${from_site}\n${to_site}`)) {
      continue;
    } else {
      const from = site_by_id.get(from_site);
      const to = site_by_id.get(to_site);
      road_keys.add(`${from_site}\n${to_site}`);
      roads.push({ from_site, to_site, from: [from?.x ?? 0, from?.y ?? 0], to: [to?.x ?? 0, to?.y ?? 0],
        at: Math.max(edge.at, from?.appears_at ?? 0, to?.appears_at ?? 0), workers: [from?.worker ?? null, to?.worker ?? null] });
    }
  }

  const floors: Floor[] = [];
  for (const node of recording.nodes.filter((entry) => entry.kind === "baseline").toSorted((left, right) => Number(left.id.slice(9)) - Number(right.id.slice(9)))) {
    const score = scores.get(Number(node.id.slice(9))) ?? null;
    const source = recording.edges.find((edge) => edge.relation === "integrated" && edge.target === node.id)?.source;
    const candidate = source ? nodes.get(source) : undefined;
    const below = floors.at(-1)?.top ?? 0;
    const risen = progress(score, start_score);
    floors.push({ node_id: node.id, at: node.at, top: floors.length === 0 ? 12 : Math.max(below + 3, risen === null ? below + 5 : 12 + 40 * risen),
      approach_index: candidate ? approach_index(candidate.approach) : -1, author: candidate?.actor ?? null, score });
  }
  const tower_top = floors.at(-1)?.top ?? 0;
  if (tower_top > MAXIMUM_TOWER_HEIGHT) {
    for (const floor of floors) floor.top *= MAXIMUM_TOWER_HEIGHT / tower_top;
  } else {
    // The tower already fits.
  }

  const marks: Mark[] = [];
  const moments: Moment[] = [];
  for (const site of sites) {
    if (site.kind === "note" && site.worker !== null) {
      marks.push({ id: site.id, at: site.appears_at, kind: "note", roof: site.roof, approach_index: site.approach_index, is_merged: false, label: `${site.label} at ${format_seconds(site.appears_at)}`, selection: site.selection });
    } else if (site.kind === "candidate" && site.worker !== null && site.judged_at !== null) {
      marks.push({ id: site.id, at: site.judged_at, kind: "candidate", roof: site.roof, approach_index: site.approach_index, is_merged: site.merged_at !== null,
        label: `${site.label} judged at ${format_seconds(site.judged_at)}${site.merged_at !== null ? ", merged" : site.failed_at !== null ? ", not merged" : ""}`, selection: site.selection });
    } else {
      // Lots, houses and the integrator's records are not moments to jump to.
    }
    if (site.failed_at !== null) {
      const reason = nodes.get(site.id)?.states.find((state) => state.status.startsWith("integration failed"))?.status.slice("integration failed: ".length) ?? "";
      moments.push({ at: site.failed_at, text: `${site.worker ?? "integrator"}'s candidate was not merged${reason ? ` · ${reason.replaceAll("_", " ")}` : ""}` });
    } else {
      continue;
    }
  }
  for (const floor of floors.slice(1)) {
    moments.push({ at: floor.at, text: `${floor.author ?? "integrator"} merged${floor.score === null ? "" : ` · score ${format_score(floor.score)}`}` });
  }
  for (const event of recording.events) {
    const reason = json_object(event.canonical?.data)?.reason;
    if (event.kind === "escalation" && event.target === "target_reached") {
      marks.push({ id: `target:${event.at}`, at: event.at, kind: "target", roof: "record", approach_index: -1, is_merged: false, label: `Target reached at ${format_seconds(event.at)}`, selection: null });
      moments.push({ at: event.at, text: event.detail.split(". ")[0].replace(/\.$/, "") });
    } else if (event.kind === "stopped") {
      moments.push({ at: event.at, text: `The run stopped${typeof reason === "string" ? ` · ${reason.replaceAll("_", " ")}` : ""}` });
    } else {
      continue;
    }
  }
  moments.sort((left, right) => left.at - right.at);
  marks.sort((left, right) => left.at - right.at);
  return { planned_seconds, ring_seconds, plaza_radius, tower_half_width, plot_degrees, districts, plots, sites, roads, floors, marks, moments, approaches, site_of_node };
}

// The tower's height: every merged baseline adds a floor that rises over part of a ring.
export function tower_height(city: City, seconds: number): number {
  let height = 0;
  for (const [index, floor] of city.floors.entries()) {
    const below = index === 0 ? 0 : city.floors[index - 1].top;
    const risen = index === 0 ? 1 : Math.min(1, Math.max(0, (seconds - floor.at) / (0.4 * city.ring_seconds)));
    height += seconds >= floor.at ? (floor.top - below) * (1 - (1 - risen) ** 3) : 0;
  }
  return height;
}
