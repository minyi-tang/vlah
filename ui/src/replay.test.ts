import assert from "node:assert/strict";
import { test } from "node:test";

import { build_city, radius_at, tower_height, TOWER_SITE } from "./city.ts";
import { RECORDING } from "./recording.ts";
import { event_by_id, event_id, event_target, node_by_id, replay_speed, session_at, state_at, validate_recording, visible_graph } from "./replay.ts";
import type { Recording } from "./replay.ts";

const recording: Recording = RECORDING;

test("the generated recording is valid and never creates worker descendants", () => {
  validate_recording(recording);
  assert.equal(recording.workers.length, 101);
  assert.equal(recording.workers.filter((worker) => worker !== recording.compose_actor).length, 100);
  assert.ok(recording.events.every((event) => event.kind !== "spawn"));
  const ids = new Set(recording.nodes.map((node) => node.id));
  for (const edge of recording.edges) {
    assert.ok(ids.has(edge.source) && ids.has(edge.target));
    assert.ok(edge.evidence.length > 0);
  }
});

test("new recorded work forks and multi-parent candidates and baselines join it", () => {
  const early = visible_graph(recording, 0);
  const final = visible_graph(recording, recording.duration_seconds);
  assert.ok(final.nodes.length > early.nodes.length);
  assert.ok(recording.nodes.some((node) => recording.edges.filter((edge) => edge.target === node.id && edge.relation === "candidate parent").length > 1));
  assert.ok(recording.nodes.some((node) => recording.edges.filter((edge) => edge.source === node.id && edge.relation === "task reference").length > 1));
  assert.ok(final.edges.some((edge) => edge.relation === "integrated"));
  assert.ok(final.edges.some((edge) => edge.relation === "baseline parent"));
});

test("rewind removes future artifacts and references without changing the recording", () => {
  const original = JSON.stringify(recording);
  for (const time of [0, 6, 18, 27, 40, recording.duration_seconds, 0]) {
    const graph = visible_graph(recording, time);
    const ids = new Set(graph.nodes.map((node) => node.id));
    assert.ok(graph.nodes.every((node) => node.at <= time));
    assert.ok(graph.edges.every((edge) => edge.at <= time && ids.has(edge.source) && ids.has(edge.target)));
  }
  assert.equal(JSON.stringify(recording), original);
});

test("a task ending is not a worker birth or a judge verdict", () => {
  const worker = "worker-01";
  const sessions = recording.sessions.filter((session) => session.actor === worker);
  assert.ok(sessions.length > 1);
  const first = sessions[0];
  assert.equal(session_at(recording, worker, first.start)?.task, first.task);
  assert.notEqual(state_at(node_by_id(recording, first.task), first.end!), "integrated");
  assert.equal(state_at(node_by_id(recording, first.task), first.end!), "session ended");
  assert.ok(sessions.some((session) => session.kind === "result_followup"));
});

test("failed integration retains its artifact and creates recorded follow-up work", () => {
  const failures = recording.events.filter((event) => event.kind === "integration_failed");
  assert.ok(failures.length > 0);
  for (const failure of failures) {
    const node = node_by_id(recording, failure.target);
    // The state names the Integrator's reason, such as "integration failed: below_1se".
    assert.match(state_at(node, recording.duration_seconds), /^integration failed: \S/);
    assert.ok(visible_graph(recording, recording.duration_seconds).nodes.includes(node));
    assert.ok(recording.edges.some((edge) => edge.source === node.id && edge.relation === "task reference"));
  }
});

test("every worker keeps one strip of the city and its work stands on that strip, further out the later it came", () => {
  const city = build_city(recording);
  assert.deepEqual(city.plots.map((plot) => plot.worker).toSorted(), recording.workers.filter((worker) => worker !== recording.compose_actor).toSorted());
  assert.equal(new Set(city.plots.map((plot) => plot.degrees)).size, city.plots.length);
  const plots = new Map(city.plots.map((plot) => [plot.worker, plot]));
  for (const site of city.sites) {
    const plot = site.worker === null ? undefined : plots.get(site.worker);
    const distance = Math.hypot(site.x, site.y);
    if (plot) {
      const degrees = (Math.atan2(site.x, -site.y) * 180 / Math.PI + 360) % 360;
      assert.ok(Math.abs(degrees - plot.degrees) <= city.plot_degrees / 2, `${site.id} stands outside ${site.worker}'s strip`);
      assert.ok(distance >= radius_at(city, site.appears_at) - 7.01 && distance <= radius_at(city, site.appears_at) + 56.01, `${site.id} is not near the ring of its time`);
    } else {
      assert.ok(distance < city.plaza_radius, `${site.id} has no worker's strip and should stand on the plaza`);
    }
  }
  for (const [index, site] of city.sites.entries()) {
    for (const other of city.sites.slice(index + 1)) assert.ok(Math.hypot(site.x - other.x, site.y - other.y) >= site.half_width + other.half_width, `${site.id} overlaps ${other.id}`);
  }
});

test("claims, candidates and baselines all have a place; a task is a session, not a building", () => {
  const city = build_city(recording);
  const sites = new Map(city.sites.map((site) => [site.id, site]));
  for (const node of recording.nodes) {
    const site_id = city.site_of_node.get(node.id);
    if (node.kind === "task") assert.equal(site_id, undefined);
    else if (node.kind === "baseline") assert.equal(site_id, TOWER_SITE);
    else assert.ok(site_id && sites.has(site_id), `${node.id} has no building`);
  }
  // A judge's result record is filed with the candidate it measured, not built beside it.
  const evidence = recording.edges.find((edge) => edge.relation === "evidence" && !recording.workers.includes(node_by_id(recording, edge.target).actor));
  assert.ok(evidence);
  assert.equal(city.site_of_node.get(evidence.target), evidence.source);
});

test("a candidate is a staked-out footprint until it is judged, and only integrated candidates are pinned", () => {
  const city = build_city(recording);
  const integrated = new Set(recording.edges.filter((edge) => edge.relation === "integrated").map((edge) => edge.source));
  const candidates = city.sites.filter((site) => site.kind === "candidate");
  assert.equal(candidates.length, recording.nodes.filter((node) => node.kind === "candidate").length);
  for (const site of candidates) {
    assert.equal(site.merged_at !== null, integrated.has(site.id), site.id);
    assert.ok(site.judged_at === null || site.judged_at >= site.appears_at);
    assert.ok(site.merged_at === null || (site.judged_at !== null && site.merged_at >= site.judged_at));
  }
  const failed = candidates.filter((site) => site.failed_at !== null);
  assert.equal(failed.length, recording.events.filter((event) => event.kind === "integration_failed").length);
  assert.ok(failed.every((site) => site.merged_at === null));
});

test("the central tower gains one floor per accepted baseline and never shrinks", () => {
  const city = build_city(recording);
  assert.deepEqual(city.floors.map((floor) => floor.node_id), recording.nodes.filter((node) => node.kind === "baseline").map((node) => node.id).toSorted((left, right) => Number(left.slice(9)) - Number(right.slice(9))));
  assert.ok(city.floors.every((floor, index) => index === 0 || floor.top > city.floors[index - 1].top));
  let previous = 0;
  for (let seconds = 0; seconds <= recording.duration_seconds; seconds += 0.25) {
    const height = tower_height(city, seconds);
    assert.ok(height >= previous);
    previous = height;
  }
  assert.ok(Math.abs(tower_height(city, recording.duration_seconds) - city.floors.at(-1)!.top) < 1e-9);
});

test("buildings never move when later records arrive", () => {
  const city = build_city(recording);
  const full = new Map(city.sites.map((site) => [site.id, site]));
  const early_ids = new Set(recording.nodes.filter((node) => node.at <= 18).map((node) => node.id));
  const partial: Recording = { ...recording, nodes: recording.nodes.filter((node) => early_ids.has(node.id)), edges: recording.edges.filter((edge) => early_ids.has(edge.source) && early_ids.has(edge.target)) };
  const early = build_city(partial).sites.filter((site) => site.kind !== "lot");
  assert.ok(early.length > 50);
  for (const site of early) assert.deepEqual([full.get(site.id)?.x, full.get(site.id)?.y], [site.x, site.y], site.id);
});

test("rings and replay speed follow the run's length, and a live run is laid out for its time limit", () => {
  assert.equal(build_city(recording).ring_seconds, 2);
  const live: Recording = { ...recording, status_files: [{ at: 1, status: { started_ts: 1000, deadline_ts: 8200 } }] };
  const city = build_city(live);
  assert.equal(city.planned_seconds, 7200);
  assert.equal(city.ring_seconds, 300);
  for (const duration_seconds of [10, 57, 674, 7200, 20000]) assert.ok(duration_seconds / replay_speed(duration_seconds) <= 75);
  assert.equal(replay_speed(57), 1);
});

test("malformed imports fail explicitly rather than falling back to a demo", () => {
  assert.throws(() => validate_recording({}), /Expected a VLAH recording/);
  assert.throws(() => validate_recording({ ...recording, nodes: [...recording.nodes, recording.nodes[0]] }), /duplicate identity/);
  assert.throws(() => validate_recording({ ...recording, edges: [{ source: "missing", target: recording.nodes[0].id, relation: "fake", evidence: "", at: 0 }] }), /absent artifact/);
  assert.throws(() => validate_recording({ ...recording, sessions: [{ ...recording.sessions[0], end: -1 }] }), /observation bounds/);
});

test("canonical envelopes and reports are retained without manufacturing artifact nodes", () => {
  for (const event of recording.events) {
    assert.ok(event.canonical);
    assert.equal(event.canonical.type, event.kind);
    assert.equal(event.canonical.seq, event.sequence);
    assert.ok("from" in event.canonical && "to" in event.canonical);
    assert.deepEqual(event_by_id(recording, event_id(event)), event);
  }
  const audit = recording.events.find((event) => event.kind === "audit_checked");
  assert.ok(audit);
  assert.equal(event_target(recording, audit), null);
  assert.ok(audit.canonical?.data);
  assert.ok(recording.report && recording.report_at !== null);
  assert.equal(recording.run_states?.at(-1)?.status.is_running, false);
  assert.ok(JSON.stringify(recording.report).includes('"holdout_score":null'));
});
