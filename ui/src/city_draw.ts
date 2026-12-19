import { approach_color, format_span, ground_point, radius_at, tower_height, TOWER_SITE } from "./city.ts";
import type { City, Site } from "./city.ts";
import type { EntitySelection } from "./replay.ts";

export interface Box { left: number; right: number; top: number; bottom: number }
export interface CityView { width: number; height: number; pixel_ratio: number; rotation: number; zoom: number; offset_x: number; offset_y: number; right_inset: number; bottom_inset: number; covered: readonly Box[] }
export interface CityFrame { seconds: number; selected_site: string | null; selected_node: string | null; hover: string | null; focus_worker: string | null }
export interface Hit extends Box { key: string; selection: EntitySelection; site: Site | null; worker: string | null }
export interface DrawnCity { hits: Hit[]; scale: number; base_x: number; base_y: number; building_count: number }

const FORESHORTENING = 0.55;
const INK = "#221C18";
const ACCENT = "#D8642E";
const PAPER = "#F3EADA";
const WALL_LIGHT = "#F3ECDD";
const WALL_SHADE = "#DACEB7";
const SHADOW = "rgba(105,80,45,.13)";
const LABEL_FONT = '"IBM Plex Sans", "Helvetica Neue", Arial, sans-serif';
const PILL_SECONDS = [5, 10, 30, 60, 120, 300, 600, 1800, 3600, 7200, 14400, 28800];
const TURN = Math.PI * 2;

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

function ease(elapsed: number, window: number): number {
  return 1 - (1 - clamp(elapsed / window, 0, 1)) ** 3;
}

export function draw_city(context: CanvasRenderingContext2D, city: City, view: CityView, frame: CityFrame): DrawnCity {
  const seconds = frame.seconds;
  const extent = radius_at(city, seconds) + 7;
  const is_small = view.width < 720;
  const top_margin = is_small ? 112 : 78;
  const bottom_margin = view.bottom_inset > 0 ? view.bottom_inset + 14 : is_small ? 128 : 96;
  // An open card covers the right of the stage, so the city is fitted into what is left.
  const usable_width = view.width - view.right_inset;
  const fitted = Math.min((usable_width / 2 - (is_small ? 30 : 70)) / (extent + 22), (view.height - top_margin - bottom_margin) / 2 / ((extent + 16) * FORESHORTENING));
  const scale = clamp(fitted, 0.2, 3.2) * view.zoom;
  const mark_scale = clamp(scale / 1.3, 0.8, 1.8);
  // The city turns slowly as the run goes on, so a replay never looks like a still.
  const rotation = (-18 + 36 * seconds / city.planned_seconds) * Math.PI / 180 + view.rotation;
  const cosine = Math.cos(rotation);
  const sine = Math.sin(rotation);
  const base_x = usable_width / 2;
  const base_y = top_margin + (view.height - top_margin - bottom_margin) / 2 + 6;
  const center_x = base_x + view.offset_x;
  const center_y = base_y + view.offset_y;
  const screen_x = (x: number, y: number): number => center_x + (x * cosine - y * sine) * scale;
  const screen_y = (x: number, y: number): number => center_y + (x * sine + y * cosine) * FORESHORTENING * scale;
  const polygon = (points: readonly number[], fill: string): void => {
    context.fillStyle = fill;
    context.beginPath();
    context.moveTo(points[0], points[1]);
    for (let index = 2; index < points.length; index += 2) context.lineTo(points[index], points[index + 1]);
    context.closePath();
    context.fill();
  };
  const ground_ellipse = (radius: number, fill: string | null, stroke: string | null, line_width: number): void => {
    context.beginPath();
    context.ellipse(center_x, center_y, radius * scale, radius * FORESHORTENING * scale, 0, 0, TURN);
    if (fill) { context.fillStyle = fill; context.fill(); } else { context.strokeStyle = stroke ?? INK; context.lineWidth = line_width; context.stroke(); }
  };
  const base_ring = (x: number, y: number, radius: number, stroke: string, line_width: number): void => {
    context.beginPath();
    context.ellipse(x, y, radius * scale, radius * FORESHORTENING * scale, 0, 0, TURN);
    context.strokeStyle = stroke; context.lineWidth = line_width; context.stroke();
  };
  // A paper block seen from above and to the side; footprints stay square to the screen as the ground turns.
  const walls = (x: number, y: number, half: number, depth: number, rise: number): void => {
    polygon([x - half, y - rise, x, y + depth - rise, x, y + depth, x - half, y], WALL_LIGHT);
    polygon([x, y + depth - rise, x + half, y - rise, x + half, y, x, y + depth], WALL_SHADE);
  };
  const shadow = (x: number, y: number, half: number, depth: number, rise: number): void => {
    polygon([x - half, y, x, y + depth, x + rise * 0.5, y + depth + rise * 0.14, x + half + rise * 0.5, y + rise * 0.14, x + rise * 0.5, y - depth + rise * 0.14, x, y - depth], SHADOW);
  };
  const roof = (x: number, y: number, half: number, depth: number, fill: string, edge: string | null, outline: number): void => {
    polygon([x, y - depth, x + half, y, x, y + depth, x - half, y], fill);
    if (edge) { context.strokeStyle = edge; context.lineWidth = 1.5; context.stroke(); } else { /* a plain roof */ }
    if (outline > 0) { context.strokeStyle = INK; context.lineWidth = outline; context.stroke(); } else { /* not selected or hovered */ }
  };

  context.setTransform(view.pixel_ratio, 0, 0, view.pixel_ratio, 0, 0);
  context.globalAlpha = 1;
  context.fillStyle = PAPER;
  context.fillRect(0, 0, view.width, view.height);
  ground_ellipse(extent, "#ECE1CC", null, 0);
  for (let ring = 1; ring * city.ring_seconds <= seconds; ring += 1) ground_ellipse(radius_at(city, ring * city.ring_seconds), null, "#E1D4BB", 1);
  ground_ellipse(city.plaza_radius, "#F7F0E3", null, 0);
  context.strokeStyle = "#DACCB2";
  context.lineWidth = 1;
  for (const district of city.districts.length > 1 ? city.districts : []) {
    const inner = ground_point(city.plaza_radius, district.start_degrees);
    const outer = ground_point(extent, district.start_degrees);
    context.beginPath();
    context.moveTo(screen_x(inner[0], inner[1]), screen_y(inner[0], inner[1]));
    context.lineTo(screen_x(outer[0], outer[1]), screen_y(outer[0], outer[1]));
    context.stroke();
  }
  for (const floor of city.floors.slice(1)) {
    const spread = (seconds - floor.at) / (0.87 * city.ring_seconds);
    if (spread >= 0 && spread < 1) ground_ellipse(city.tower_half_width + 5 + spread * (extent - city.tower_half_width - 5), null, `rgba(216,100,46,${0.55 * (1 - spread)})`, 1.6);
    else continue;
  }
  for (const road of city.roads) {
    if (seconds < road.at) {
      continue;
    } else {
      const laid = Math.min(1, (seconds - road.at) / (0.33 * city.ring_seconds));
      const is_hot = frame.selected_site !== null && (frame.selected_site === road.from_site || frame.selected_site === road.to_site);
      const bend = [(road.from[0] + road.to[0]) * 0.33, (road.from[1] + road.to[1]) * 0.33];
      context.globalAlpha = frame.focus_worker !== null && !road.workers.includes(frame.focus_worker) ? 0.25 : 1;
      for (const pass of [0, 1]) {
        context.strokeStyle = pass === 0 ? `rgba(120,95,60,${0.34 * laid})` : is_hot ? ACCENT : `rgba(253,249,240,${laid})`;
        context.lineWidth = (pass === 0 ? 3.4 : 2) * mark_scale;
        context.beginPath();
        context.moveTo(screen_x(road.from[0], road.from[1]), screen_y(road.from[0], road.from[1]));
        context.quadraticCurveTo(screen_x(bend[0], bend[1]), screen_y(bend[0], bend[1]), screen_x(road.to[0], road.to[1]), screen_y(road.to[0], road.to[1]));
        context.stroke();
      }
    }
  }
  context.globalAlpha = 1;

  const pill_seconds = PILL_SECONDS.find((span) => span >= 4 * city.ring_seconds) ?? PILL_SECONDS.at(-1)!;
  const pills: { text: string; y: number }[] = [];
  for (let step = 1; step * pill_seconds <= seconds; step += 1) {
    const y = center_y + radius_at(city, step * pill_seconds) * FORESHORTENING * scale;
    if (pills.length === 0 || y - pills[pills.length - 1].y >= 21) pills.push({ text: format_span(step * pill_seconds), y });
    else continue;
  }
  const hits: Hit[] = [];
  const label_hits: Hit[] = [];
  // Panels lie over the stage: a label under one would only show through as a smudge.
  const is_covered = (x: number, y: number): boolean => view.covered.some((box) => x >= box.left - 8 && x <= box.right + 8 && y >= box.top - 8 && y <= box.bottom + 8);
  // A point just outside the rim, pushed outward on screen so labels keep their distance at any tilt.
  const beyond_rim = (degrees: number, pixels: number): [number, number, number] => {
    const rim = ground_point(extent, degrees);
    const x = screen_x(rim[0], rim[1]);
    const y = screen_y(rim[0], rim[1]);
    const length = Math.hypot(x - center_x, y - center_y) || 1;
    return [x + (x - center_x) / length * pixels, y + (y - center_y) / length * pixels, (x - center_x) / length];
  };
  context.textBaseline = "middle";
  // Painted back to front; the entry without a site is the central tower.
  const visible: { site: Site | null; depth: number }[] = city.sites.filter((site) => seconds >= site.appears_at).map((site) => ({ site, depth: site.x * sine + site.y * cosine }));
  visible.push({ site: null, depth: 0 });
  visible.sort((left, right) => left.depth - right.depth);
  for (const { site } of visible) {
    if (site === null) {
      const half = city.tower_half_width * scale;
      const depth = half * FORESHORTENING;
      const total = tower_height(city, seconds) * scale;
      context.globalAlpha = 1;
      if (total > 0) {
        if (frame.selected_site === TOWER_SITE) base_ring(center_x, center_y, city.tower_half_width + 5, INK, 1.6 * mark_scale);
        else { /* the tower is not selected */ }
        shadow(center_x, center_y, half, depth, total);
        let below = 0;
        let top_color = INK;
        for (const [index, floor] of city.floors.entries()) {
          const rise = Math.min(total, floor.top * scale) - below;
          if (seconds < floor.at || rise <= 0) {
            continue;
          } else {
            const y = center_y - below;
            walls(center_x, y, half, depth, rise);
            top_color = index === 0 ? "#B9AD98" : approach_color(floor.approach_index, "full");
            context.strokeStyle = frame.selected_node === floor.node_id ? INK : top_color;
            context.lineWidth = frame.selected_node === floor.node_id ? 2.4 : 1.6;
            context.beginPath();
            context.moveTo(center_x - half, y - rise);
            context.lineTo(center_x, y + depth - rise);
            context.lineTo(center_x + half, y - rise);
            context.stroke();
            hits.push({ key: `floor:${floor.node_id}`, selection: { kind: "node", id: floor.node_id }, site: null, worker: null, left: center_x - half - 2, right: center_x + half + 2, top: y - rise - depth, bottom: y + depth });
            below += rise;
          }
        }
        roof(center_x, center_y - total, half, depth, below > city.floors[0].top * scale ? top_color : INK, null, frame.hover?.startsWith("floor:") ? 1.3 : 0);
        for (const mark of city.marks) {
          const reached = city.floors.findLast((floor) => floor.at <= mark.at);
          if (mark.kind === "target" && seconds >= mark.at && reached) {
            const y = center_y - reached.top * scale;
            context.strokeStyle = ACCENT;
            context.lineWidth = 1.4;
            context.beginPath();
            context.moveTo(center_x + half + 2, y);
            context.lineTo(center_x + half + 16, y);
            context.stroke();
            // Zoomed far out, the words would lie across the buildings beside the tower.
            if (scale >= 0.9) {
              context.font = `500 11px ${LABEL_FONT}`;
              context.textAlign = "left";
              context.fillStyle = "rgba(34,28,24,.72)";
              context.fillText("target reached", center_x + half + 20, y);
              context.textAlign = "center";
            } else {
              // The tick alone marks the height.
            }
          } else {
            continue;
          }
        }
      } else {
        // No baseline has been recorded yet.
      }
    } else {
      const x = screen_x(site.x, site.y);
      const y = screen_y(site.x, site.y);
      const half = site.half_width * scale;
      const depth = half * FORESHORTENING;
      const is_selected = frame.selected_site === site.id;
      const is_hover = frame.hover === site.id;
      const full = approach_color(site.approach_index, "full");
      context.globalAlpha = frame.focus_worker !== null && site.worker !== frame.focus_worker ? 0.25 : 1;
      if (site.kind === "candidate" && (site.judged_at === null || seconds < site.judged_at)) {
        // Sent to the judge, no result yet: only the footprint is staked out.
        polygon([x, y - depth, x + half, y, x, y + depth, x - half, y], "rgba(255,253,248,.7)");
        context.setLineDash([3, 3]);
        context.strokeStyle = is_selected || is_hover ? INK : site.roof === "record" ? "#8E8377" : full;
        context.lineWidth = 1.4;
        context.stroke();
        context.setLineDash([]);
        hits.push({ key: site.id, selection: site.selection, site, worker: site.worker, left: x - half - 3, right: x + half + 3, top: y - depth - 3, bottom: y + depth + 3 });
      } else {
        const since = seconds - (site.kind === "candidate" ? site.judged_at ?? site.appears_at : site.appears_at);
        const rise = site.height * scale * ease(since, 0.27 * city.ring_seconds);
        const is_merged = site.merged_at !== null && seconds >= site.merged_at;
        const fill = site.roof === "lot" ? approach_color(site.approach_index, "pale") : site.roof === "house" ? approach_color(site.approach_index, "mid")
          : site.roof === "question" ? "#FFFDF8" : site.roof === "dead end" ? INK : site.roof === "record" ? "#B9AD98"
            : site.roof === "candidate" ? approach_color(site.approach_index, is_merged ? "full" : "pale") : full;
        if (is_merged) base_ring(x, y, site.half_width + 4.5, ACCENT, 1.6 * mark_scale);
        else { /* only merged work gets the orange ring */ }
        if (is_selected && site.kind !== "lot") base_ring(x, y, site.half_width + (is_merged ? 8 : 5), INK, 1.6 * mark_scale);
        else { /* not selected */ }
        shadow(x, y, half, depth, rise);
        walls(x, y, half, depth, rise);
        roof(x, y - rise, half, depth, fill, site.roof === "question" ? full : null, is_selected && site.kind !== "lot" ? 2 : is_hover && site.kind !== "lot" ? 1.3 : 0);
        let top = y - rise - depth;
        if (is_merged) {
          const pin = 18 * mark_scale * Math.min(1, (seconds - site.merged_at!) / (0.2 * city.ring_seconds));
          context.strokeStyle = INK;
          context.lineWidth = 1.3 * mark_scale;
          context.beginPath();
          context.moveTo(x, y - rise);
          context.lineTo(x, y - rise - pin);
          context.stroke();
          context.fillStyle = INK;
          context.beginPath();
          context.arc(x, y - rise - pin, 3.6 * mark_scale, 0, TURN);
          context.fill();
          top = y - rise - pin - 4 * mark_scale;
        } else {
          // Unmerged work carries no pin.
        }
        hits.push({ key: site.id, selection: site.selection, site, worker: site.worker, left: x - half - 2, right: x + half + 2, top: top - 2, bottom: y + depth + 2 });
      }
    }
  }
  context.globalAlpha = 1;
  // Names go on last so a tall building near the rim never hides one.
  context.textAlign = "center";
  context.textBaseline = "middle";
  const label_stride = Math.max(1, Math.ceil(14 / (city.plot_degrees * Math.PI / 180 * extent * scale * FORESHORTENING)));
  for (const [index, plot] of city.plots.entries()) {
    const is_focus = frame.focus_worker === plot.worker;
    const spot = beyond_rim(plot.degrees, 17);
    if ((index % label_stride !== 0 && !is_focus) || is_covered(spot[0], spot[1])) {
      continue;
    } else {
      const y = pills.some((pill) => Math.abs(spot[1] - pill.y) < 15 && Math.abs(spot[0] - center_x) < 34) ? spot[1] + 17 : spot[1];
      context.globalAlpha = frame.focus_worker !== null && !is_focus ? 0.4 : 1;
      context.font = `${is_focus ? 600 : 500} 12px ${LABEL_FONT}`;
      context.fillStyle = is_focus ? INK : "rgba(34,28,24,.66)";
      context.fillText(plot.label, spot[0], y);
      label_hits.push({ key: `plot:${plot.worker}`, selection: { kind: "worker", id: plot.worker }, site: null, worker: plot.worker, left: spot[0] - 15, right: spot[0] + 15, top: y - 11, bottom: y + 11 });
    }
  }
  context.globalAlpha = 1;
  if (!is_small && city.districts.length > 1) {
    context.font = `500 11px ${LABEL_FONT}`;
    context.letterSpacing = "1.3px";
    context.textAlign = "left";
    for (const district of city.districts) {
      const text = district.label.toUpperCase();
      const width = context.measureText(text).width;
      // The middle of the district's edge first; if a panel lies over it, somewhere else along that edge.
      for (const share of [0, 0.25, -0.25, 0.4, -0.4]) {
        const spot = beyond_rim(district.middle_degrees + share * 2 * (district.middle_degrees - district.start_degrees), 48);
        const left = clamp(spot[2] > 0.45 ? spot[0] : spot[2] < -0.45 ? spot[0] - width - 12 : spot[0] - (width + 12) / 2, 10, Math.max(10, view.width - width - 22));
        const is_on_a_number = label_hits.some((hit) => hit.right > left - 4 && hit.left < left + width + 16 && hit.bottom > spot[1] - 8 && hit.top < spot[1] + 8);
        if (is_on_a_number || is_covered(left, spot[1]) || is_covered(left + width + 12, spot[1]) || spot[1] < 12 || spot[1] > view.height - 12) {
          continue;
        } else {
          context.fillStyle = approach_color(district.approach_index, "full");
          context.beginPath();
          context.arc(left + 3.5, spot[1], 3.5, 0, TURN);
          context.fill();
          context.fillStyle = "rgba(34,28,24,.6)";
          context.fillText(text, left + 12, spot[1]);
          break;
        }
      }
    }
    context.letterSpacing = "0px";
    context.textAlign = "center";
  } else {
    // A narrow screen or a single district names its approaches in the legend only.
  }
  context.font = `500 11px ${LABEL_FONT}`;
  for (const pill of pills) {
    const width = Math.max(42, context.measureText(pill.text).width + 16);
    context.fillStyle = "rgba(255,253,248,.95)";
    context.beginPath();
    context.roundRect(center_x - width / 2, pill.y - 9, width, 18, 9);
    context.fill();
    context.fillStyle = INK;
    context.fillText(pill.text, center_x, pill.y + 0.5);
  }
  // Buildings are listed back to front, so the nearest one under the pointer is found by reading from the end; labels come first.
  return { hits: [...label_hits, ...hits], scale, base_x, base_y, building_count: visible.length - 1 };
}

export function hit_at(hits: readonly Hit[], x: number, y: number): Hit | null {
  return hits.findLast((hit) => x >= hit.left && x <= hit.right && y >= hit.top && y <= hit.bottom) ?? null;
}
