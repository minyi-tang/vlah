import { Pause, Play, Radio, RotateCcw } from "lucide-react";
import { useState } from "react";
import type { CSSProperties, ReactElement } from "react";

import { approach_color, approach_label, format_span } from "./city.ts";
import type { City, Mark } from "./city.ts";
import { format_seconds, REPLAY_SPEEDS } from "./replay.ts";

const LABEL_SECONDS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800];
const CLICKABLE_NOTE_MARKS = 60;
const INK = "#221C18";

function BlockIcon({ height, top, edge }: { height: number; top: string; edge?: string }): ReactElement {
  return <svg width="22" height="24" viewBox="0 0 22 24" aria-hidden="true">
    <polygon points={`4,${18 - height} 11,${21 - height} 11,21 4,18`} fill="#F3ECDD" />
    <polygon points={`11,${21 - height} 18,${18 - height} 18,18 11,21`} fill="#DACEB7" />
    <polygon points={`11,${15 - height} 18,${18 - height} 11,${21 - height} 4,${18 - height}`} fill={top} stroke={edge ?? "none"} strokeWidth={1.3} />
  </svg>;
}

export function Legend({ city }: { city: City }): ReactElement {
  const full = approach_color(0, "full");
  const has_houses = city.sites.some((site) => site.kind === "house");
  // The key starts open only where it does not cover the city: a small window opens it on request.
  const [is_key_open, set_key_open] = useState(() => window.innerWidth >= 1200 && window.innerHeight >= 760);
  return <div className="panel hud-legend">
    <ul className="legend-approaches">{city.approaches.map((approach, index) => <li key={approach}><i style={{ background: approach_color(index, "full") }} />{approach_label(approach)}</li>)}</ul>
    <button type="button" className="legend-toggle" aria-expanded={is_key_open} onClick={() => set_key_open(!is_key_open)}>{is_key_open ? "Hide the key" : "What the shapes mean"}</button>
    {is_key_open ? <ul className="legend-key">
      <li><BlockIcon height={2} top={approach_color(0, "pale")} /><span>Low block: a worker at work, one per ring</span></li>
      {has_houses ? <li><BlockIcon height={5} top={approach_color(0, "mid")} /><span>House: a file it changed</span></li> : null}
      <li><BlockIcon height={9} top={full} /><span>Building: a note it shared</span></li>
      <li><BlockIcon height={9} top="#FFFDF8" edge={full} /><span>White roof: a question</span></li>
      <li><BlockIcon height={5} top={INK} /><span>Black roof: a dead end</span></li>
      <li><BlockIcon height={13} top={full} /><span>Tower: a candidate the judge scored</span></li>
      <li><svg width="22" height="24" viewBox="0 0 22 24" aria-hidden="true"><ellipse cx="11" cy="19" rx="7" ry="3.4" fill="none" stroke="#D8642E" strokeWidth="1.4" /><line x1="11" y1="19" x2="11" y2="7" stroke={INK} strokeWidth="1.3" /><circle cx="11" cy="6" r="3.2" fill={INK} /></svg><span>Pin: merged into the baseline</span></li>
      <li><svg width="22" height="24" viewBox="0 0 22 24" aria-hidden="true"><path d="M2 19 Q11 5 20 15" fill="none" stroke="rgba(120,95,60,.5)" strokeWidth="3.4" /><path d="M2 19 Q11 5 20 15" fill="none" stroke="#FDF9F0" strokeWidth="2" /></svg><span>Road: one piece of work builds on another</span></li>
    </ul> : null}
  </div>;
}

export function Timeline({ city, duration_seconds, time, speed, state, can_follow, on_toggle, on_restart, on_seek, on_jump, on_speed, on_follow }: {
  city: City; duration_seconds: number; time: number; speed: number; state: "following" | "finished" | "running" | "paused"; can_follow: boolean;
  on_toggle: () => void; on_restart: () => void; on_seek: (seconds: number) => void; on_jump: (mark: Mark) => void; on_speed: (speed: number) => void; on_follow: () => void;
}): ReactElement {
  const label_seconds = LABEL_SECONDS.find((span) => duration_seconds / span <= 7) ?? LABEL_SECONDS.at(-1)!;
  const labels = Array.from({ length: Math.floor(duration_seconds / label_seconds) + 1 }, (_, index) => index * label_seconds);
  const has_few_notes = city.marks.filter((mark) => mark.kind === "note").length <= CLICKABLE_NOTE_MARKS;
  const place = (seconds: number): CSSProperties => ({ "--f": seconds / duration_seconds } as CSSProperties);
  return <footer className="city-bar">
    <button type="button" className="bar-play" aria-label={state === "running" ? "Pause replay" : state === "finished" ? "Replay from beginning" : "Play replay"} onClick={on_toggle}>{state === "running" ? <><Pause size={14} /> Pause</> : <><Play size={14} /> {state === "finished" ? "Replay" : "Play"}</>}</button>
    <button type="button" className="bar-restart" aria-label="Restart replay" onClick={on_restart}><RotateCcw size={14} /></button>
    <div className="rail">
      <div className="rail-marks">{city.marks.map((mark) => {
        const color = mark.roof === "dead end" || mark.kind === "candidate" ? INK : approach_color(mark.approach_index, "full");
        const class_name = `mark mark-${mark.kind}${mark.roof === "question" || (mark.kind === "candidate" && !mark.is_merged) ? " is-open" : ""}`;
        const style = { ...place(mark.at), "--c": color } as CSSProperties;
        return mark.selection && (mark.kind === "candidate" || has_few_notes)
          ? <button type="button" key={mark.id} className={class_name} style={style} data-node-id={mark.id} aria-label={mark.label} title={mark.label} onClick={() => on_jump(mark)} />
          : <span key={mark.id} className={`${class_name} is-tick`} style={style} title={mark.label} />;
      })}</div>
      <input type="range" aria-label="Replay position" min={0} max={duration_seconds} step={0.01} value={time} style={{ "--p": time / duration_seconds } as CSSProperties} onChange={(event) => on_seek(Number(event.target.value))} />
      <div className="rail-labels">{labels.map((seconds) => <span key={seconds} style={place(seconds)}>{seconds === 0 ? "start" : format_span(seconds)}</span>)}</div>
    </div>
    <div className="bar-time"><b>{format_seconds(time)}</b> / {format_seconds(duration_seconds)}</div>
    <label className="bar-speed"><span className="sr-only">Playback speed</span><select aria-label="Playback speed" value={speed} onChange={(event) => on_speed(Number(event.target.value))}>{REPLAY_SPEEDS.map((option) => <option key={option} value={option}>{option}×</option>)}</select></label>
    {can_follow ? <button type="button" className="bar-follow" onClick={on_follow}><Radio size={12} /> Back to the live run</button> : null}
    <span className="bar-state">{state === "following" ? "Following the run" : state === "finished" ? "End of recording" : state === "running" ? "Replaying" : "Paused"}</span>
  </footer>;
}
