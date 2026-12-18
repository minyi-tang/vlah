import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, ReactElement } from "react";

import { approach_label, format_score, TOWER_SITE } from "./city.ts";
import type { City } from "./city.ts";
import { draw_city, hit_at } from "./city_draw.ts";
import type { DrawnCity, Hit } from "./city_draw.ts";
import { format_seconds, node_by_id, session_at, state_at } from "./replay.ts";
import type { EntitySelection, Recording, Selection } from "./replay.ts";

interface Tip { title: string; detail: string; x: number; y: number }
const RESTING_VIEW = { rotation: 0, zoom: 1, offset_x: 0, offset_y: 0 };

function describe(recording: Recording, city: City, hit: Hit, time: number): [string, string] {
  const site = hit.site;
  const node = hit.selection.kind === "node" ? node_by_id(recording, hit.selection.id) : null;
  if (site === null && node) {
    const floor = city.floors.find((entry) => entry.node_id === node.id);
    return [`${node.title}${floor && floor.score !== null ? ` · score ${format_score(floor.score)}` : ""}`, floor?.author ? `merged from ${floor.author}'s candidate at ${format_seconds(node.at)}` : "where the run started"];
  } else if (site === null) {
    const session = session_at(recording, hit.selection.id, time);
    const plot = city.plots.find((entry) => entry.worker === hit.selection.id);
    return [hit.selection.id, `${plot && plot.approach_index >= 0 ? approach_label(city.approaches[plot.approach_index]) : "no session yet"}${session ? ` · ${session.kind.replaceAll("_", " ")}` : ""}`];
  } else if (site.kind === "candidate" && node) {
    return [site.label, site.judged_at === null || time < site.judged_at ? "sent to the judge, no result yet" : state_at(node, time)];
  } else if (node) {
    return [`${site.label} · ${format_seconds(site.appears_at)}`, node.detail.split(/(?<=[.?!])\s|\n/)[0].slice(0, 110)];
  } else if (site.kind === "house") {
    return [site.label, `a file it had changed by ${format_seconds(site.appears_at)}`];
  } else {
    return [site.label, "one stretch of this worker's session"];
  }
}

export function CityMap({ recording, city, time, selection, is_card_open, on_select }: {
  recording: Recording; city: City; time: number; selection: Selection; is_card_open: boolean;
  on_select: (selection: EntitySelection | null) => void;
}): ReactElement {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const view = useRef({ ...RESTING_VIEW, right_inset: 0, bottom_inset: 0 });
  const drawn = useRef<DrawnCity | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef<{ x: number; y: number; rotation: number; has_moved: boolean; pinch_pixels: number | null; pinch_zoom: number } | null>(null);
  const tween = useRef(0);
  const [hover, set_hover] = useState<Hit | null>(null);
  const [tip, set_tip] = useState<Tip | null>(null);
  const [is_dragging, set_dragging] = useState(false);
  const [is_moved, set_moved] = useState(false);

  const selected_node = selection?.kind === "node" ? recording.nodes.find((node) => node.id === selection.id) : undefined;
  const hover_worker = hover && (hover.site === null || hover.site.kind === "lot") && hover.selection.kind === "worker" ? hover.selection.id : null;
  const frame = {
    seconds: time,
    selected_site: selected_node ? city.site_of_node.get(selected_node.id) ?? null : null,
    selected_node: selected_node?.id ?? null,
    hover: hover?.key ?? null,
    focus_worker: selection?.kind === "worker" ? selection.id : selected_node?.kind === "task" ? selected_node.actor : hover_worker,
  };
  const latest = useRef({ city, frame, is_card_open });
  latest.current = { city, frame, is_card_open };

  function paint(): void {
    const element = canvas.current;
    const context = element?.getContext("2d");
    const bounds = stage.current?.getBoundingClientRect();
    if (!element || !context || !bounds || bounds.width < 1) {
      return;
    } else {
      const pixel_ratio = window.devicePixelRatio || 1;
      if (element.width !== Math.round(bounds.width * pixel_ratio) || element.height !== Math.round(bounds.height * pixel_ratio)) {
        element.width = Math.round(bounds.width * pixel_ratio);
        element.height = Math.round(bounds.height * pixel_ratio);
      } else {
        // The canvas already matches the stage.
      }
      // An open card covers the right of a wide stage and the bottom of a narrow one; the city glides into what is left.
      const card = latest.current.is_card_open ? stage.current!.parentElement!.querySelector(".trace-inspector, .trace-drawer")?.getBoundingClientRect() : undefined;
      const wanted = { right_inset: card && bounds.width > 900 ? bounds.right - card.left + 12 : 0, bottom_inset: card && bounds.width <= 760 ? bounds.bottom - card.top : 0 };
      const is_still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      let is_gliding = false;
      for (const side of ["right_inset", "bottom_inset"] as const) {
        if (is_still || Math.abs(wanted[side] - view.current[side]) < 0.5) {
          view.current[side] = wanted[side];
        } else {
          view.current[side] += (wanted[side] - view.current[side]) * 0.2;
          is_gliding = true;
        }
      }
      const covered = [...stage.current!.parentElement!.querySelectorAll(".hud-title, .hud-ticker, .hud-stats, .hud-legend, .trace-inspector, .trace-drawer")].map((panel) => {
        const box = panel.getBoundingClientRect();
        return { left: box.left - bounds.left, right: box.right - bounds.left, top: box.top - bounds.top, bottom: box.bottom - bounds.top };
      });
      drawn.current = draw_city(context, latest.current.city, { ...view.current, width: bounds.width, height: bounds.height, pixel_ratio, covered }, latest.current.frame);
      stage.current!.dataset.zoom = drawn.current.scale.toFixed(4);
      stage.current!.dataset.buildings = String(drawn.current.building_count);
      cancelAnimationFrame(tween.current);
      if (is_gliding) tween.current = requestAnimationFrame(paint);
      else { return; }
    }
  }
  useLayoutEffect(paint);
  useEffect(() => {
    const observer = new ResizeObserver(paint);
    observer.observe(stage.current!);
    document.fonts.addEventListener("loadingdone", paint);
    const element = canvas.current!;
    const wheel = (event: WheelEvent): void => {
      event.preventDefault();
      const bounds = element.getBoundingClientRect();
      zoom_by(Math.exp(-event.deltaY * 0.0015), event.clientX - bounds.left, event.clientY - bounds.top);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => { observer.disconnect(); document.fonts.removeEventListener("loadingdone", paint); element.removeEventListener("wheel", wheel); cancelAnimationFrame(tween.current); };
  }, []);

  function zoom_by(factor: number, x: number, y: number): void {
    const current = view.current;
    const zoom = Math.max(0.6, Math.min(8, current.zoom * factor));
    const from_x = x - (drawn.current?.base_x ?? 0);
    const from_y = y - (drawn.current?.base_y ?? 0);
    current.offset_x = from_x - (from_x - current.offset_x) * zoom / current.zoom;
    current.offset_y = from_y - (from_y - current.offset_y) * zoom / current.zoom;
    current.zoom = zoom;
    set_moved(true);
    paint();
  }
  function reset_view(): void {
    Object.assign(view.current, RESTING_VIEW);
    set_moved(false);
    paint();
  }
  function local(event: ReactPointerEvent<HTMLCanvasElement>): { x: number; y: number } {
    const bounds = event.currentTarget.getBoundingClientRect();
    return { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
  }
  function point_at(event: ReactPointerEvent<HTMLCanvasElement>): void {
    const point = local(event);
    const hit = hit_at(drawn.current?.hits ?? [], point.x, point.y);
    set_hover((previous) => previous?.key === hit?.key ? previous : hit);
    if (hit) {
      const [title, detail] = describe(recording, city, hit, time);
      set_tip({ title, detail, x: point.x, y: point.y });
    } else {
      set_tip(null);
    }
  }
  function pointer_down(event: ReactPointerEvent<HTMLCanvasElement>): void {
    event.currentTarget.setPointerCapture(event.pointerId);
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const touches = [...pointers.current.values()];
    gesture.current = { x: event.clientX, y: event.clientY, rotation: view.current.rotation, has_moved: touches.length > 1,
      pinch_pixels: touches.length === 2 ? Math.hypot(touches[0].x - touches[1].x, touches[0].y - touches[1].y) : null, pinch_zoom: view.current.zoom };
  }
  function pointer_move(event: ReactPointerEvent<HTMLCanvasElement>): void {
    const held = gesture.current;
    if (pointers.current.has(event.pointerId)) pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    else { /* a pointer that is only hovering */ }
    const touches = [...pointers.current.values()];
    if (held && held.pinch_pixels !== null && touches.length === 2) {
      view.current.zoom = Math.max(0.6, Math.min(8, held.pinch_zoom * Math.hypot(touches[0].x - touches[1].x, touches[0].y - touches[1].y) / held.pinch_pixels));
      set_moved(true);
      paint();
    } else if (held && (held.has_moved || Math.abs(event.clientX - held.x) > 4 || Math.abs(event.clientY - held.y) > 4)) {
      held.has_moved = true;
      view.current.rotation = held.rotation + (event.clientX - held.x) * 0.006;
      set_dragging(true);
      set_moved(true);
      set_hover(null);
      set_tip(null);
      paint();
    } else if (!held) {
      point_at(event);
    } else {
      return;
    }
  }
  function pointer_up(event: ReactPointerEvent<HTMLCanvasElement>): void {
    const held = gesture.current;
    pointers.current.delete(event.pointerId);
    const [remaining] = pointers.current.values();
    if (remaining) {
      // One finger of a pinch stays down: it goes on as a drag from where it is now.
      gesture.current = { x: remaining.x, y: remaining.y, rotation: view.current.rotation, has_moved: true, pinch_pixels: null, pinch_zoom: view.current.zoom };
    } else {
      gesture.current = null;
      set_dragging(false);
      if (held && !held.has_moved && event.type === "pointerup") {
        const point = local(event);
        on_select(hit_at(drawn.current?.hits ?? [], point.x, point.y)?.selection ?? null);
      } else {
        return;
      }
    }
  }
  function key_down(event: ReactKeyboardEvent<HTMLCanvasElement>): void {
    const bounds = event.currentTarget.getBoundingClientRect();
    if (event.key === "+" || event.key === "=") zoom_by(1.25, bounds.width / 2, bounds.height / 2);
    else if (event.key === "-") zoom_by(0.8, bounds.width / 2, bounds.height / 2);
    else if (event.key === "ArrowLeft" || event.key === "ArrowRight") { view.current.rotation += event.key === "ArrowLeft" ? -0.12 : 0.12; set_moved(true); paint(); }
    else if (event.key === "Home" || event.key === "0") reset_view();
    else { return; }
    event.preventDefault();
  }

  const merged_count = city.floors.filter((floor, index) => index > 0 && floor.at <= time).length;
  return <div ref={stage} className="city-stage" data-selected-site={frame.selected_site === TOWER_SITE ? "tower" : frame.selected_site ?? ""}>
    <canvas ref={canvas} className={`city-canvas${is_dragging ? " is-dragging" : hover ? " is-pointing" : ""}`} role="img" tabIndex={0}
      aria-label={`${recording.name}, drawn as a paper model city that grows outward in rings as the run goes on. ${city.plots.length} workers each have a strip of the city, and ${merged_count} candidates have been merged into the central tower so far. The Workers and Event trail panels list everything shown here.`}
      onPointerDown={pointer_down} onPointerMove={pointer_move} onPointerUp={pointer_up} onPointerCancel={pointer_up}
      onPointerLeave={() => { if (!gesture.current) { set_hover(null); set_tip(null); } else { return; } }} onDoubleClick={reset_view} onKeyDown={key_down} />
    {tip ? <div className="city-tip" style={{ left: Math.min(tip.x + 14, (stage.current?.clientWidth ?? 0) - 296), top: tip.y + 16 }}>{tip.title}<small>{tip.detail}</small></div> : null}
    {is_moved ? <button type="button" className="city-reset" onClick={reset_view}>Reset view</button> : null}
  </div>;
}
