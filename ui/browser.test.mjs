import assert from "node:assert/strict";
import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

import { RECORDING } from "./src/recording.ts";

const root = fileURLToPath(new URL(".", import.meta.url));
const server = await createServer({ root, configFile: `${root}/vite.config.ts`, server: { host: "127.0.0.1", port: 0, hmr: false } });
await server.listen();
// vlah run starts the server on one run's recording: vite.config.ts reads VLAH_RECORDING when it loads.
const run_file = join(await mkdtemp(join(tmpdir(), "vlah-ui-run-")), "recording.json");
process.env.VLAH_RECORDING = run_file;
const run_server = await createServer({ root, configFile: `${root}/vite.config.ts`, server: { host: "127.0.0.1", port: 0, hmr: false } });
delete process.env.VLAH_RECORDING;
await run_server.listen();
const address = server.httpServer.address();
const url = `http://127.0.0.1:${address.port}`;
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
const errors = [];
const checks = [];
const artifacts = process.env.UI_ARTIFACTS_DIR;
if (artifacts) await mkdir(artifacts, { recursive: true });

async function seek(page, seconds) {
  await page.getByRole("slider", { name: "Replay position" }).evaluate((input, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, String(value));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, seconds);
  await page.waitForTimeout(50);
}
async function screenshot(page, name) {
  if (artifacts) await page.screenshot({ path: `${artifacts}/${name}.png` });
}
function partial_recording(time) {
  const nodes = RECORDING.nodes.filter(node => node.at <= time).map(node => ({ ...node, states: node.states.filter(state => state.at <= time) }));
  const ids = new Set(nodes.map(node => node.id));
  return { ...RECORDING, duration_seconds: time, nodes, edges: RECORDING.edges.filter(edge => edge.at <= time && ids.has(edge.source) && ids.has(edge.target)), events: RECORDING.events.filter(event => event.at <= time), sessions: RECORDING.sessions.filter(session => session.start <= time).map(session => ({ ...session, end: session.end !== null && session.end <= time ? session.end : null })), run_states: RECORDING.run_states.filter(state => state.at <= time), report: RECORDING.report_at <= time ? RECORDING.report : null, report_at: RECORDING.report_at <= time ? RECORDING.report_at : null };
}

async function buildings(page) {
  return Number(await page.locator(".city-stage").getAttribute("data-buildings"));
}
async function zoom(page) {
  return Number(await page.locator(".city-stage").getAttribute("data-zoom"));
}
// The central tower stands on the middle of the ground, which draw_city puts here when no card is open.
async function tower_point(page) {
  const stage = await page.locator(".city-stage").boundingBox();
  return { x: stage.x + stage.width / 2, y: stage.y + 78 + (stage.height - 78 - 96) / 2 + 6 - 14 };
}

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(7000);
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(url, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Pause replay", exact: true }).click();
  await seek(page, 0);
  assert.equal(await buildings(page), 0);
  await seek(page, 29);
  const built = await buildings(page);
  assert.ok(built > 100);
  await page.getByRole("button", { name: "Workers", exact: true }).click();
  assert.equal(await page.locator("[data-worker-id]").count(), 101);
  await seek(page, 0);
  assert.equal(await page.locator("[data-worker-id]").count(), 101);
  await page.getByRole("button", { name: "Close panel" }).click();
  await seek(page, 29);
  await screenshot(page, "city-overview");
  checks.push("The city is built only from records up to the replay position, while 100 worker identities and the compose slot stay listed");

  await seek(page, RECORDING.duration_seconds);
  const child = RECORDING.nodes.find(node => RECORDING.edges.filter(edge => edge.target === node.id && edge.relation === "candidate parent").length > 1);
  assert.ok(child);
  await page.locator(`button.mark-candidate[data-node-id="${child.id}"]`).click();
  assert.match(await page.locator(".trace-inspector h2").innerText(), new RegExp(child.title));
  assert.equal(await page.locator(".city-stage").getAttribute("data-selected-site"), child.id);
  const jumped = Number(await page.getByRole("slider", { name: "Replay position" }).inputValue());
  assert.ok(jumped > child.at && jumped < RECORDING.duration_seconds);
  await page.getByRole("tab", { name: "links", exact: true }).click();
  assert.ok(await page.locator(".trace-link").filter({ hasText: "candidate parent" }).count() >= 2);
  await page.waitForTimeout(600);
  await screenshot(page, "city-lineage");
  await page.getByRole("tab", { name: "links", exact: true }).press("ArrowLeft");
  assert.equal(await page.getByRole("tab", { name: "history", exact: true }).getAttribute("aria-selected"), "true");
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".trace-inspector").count(), 0);
  checks.push("A timeline mark jumps to its moment, selects its building and exposes actual multi-parent lineage and source fields");

  await seek(page, RECORDING.duration_seconds);
  await page.waitForTimeout(400);
  const tower = await tower_point(page);
  await page.mouse.move(tower.x, tower.y);
  assert.match(await page.locator(".city-tip").innerText(), /baseline@\d+/);
  await page.mouse.click(tower.x, tower.y);
  assert.match(await page.locator(".trace-inspector h2").innerText(), /^baseline@\d+$/);
  assert.equal(await page.locator(".city-stage").getAttribute("data-selected-site"), "tower");
  const stage = await page.locator(".city-stage").boundingBox();
  await page.mouse.click(stage.x + stage.width * 0.4, stage.y + stage.height - 6);
  assert.equal(await page.locator(".trace-inspector").count(), 0);
  checks.push("A building under the pointer names itself, a click inspects it and a click on empty paper lets go");

  await page.getByRole("button", { name: "Event trail", exact: true }).click();
  await page.locator(".trace-event-row").filter({ hasText: "audit checked" }).first().click();
  assert.match(await page.locator(".canonical-event").innerText(), /"threshold"/);
  assert.match(await page.locator(".canonical-event").innerText(), /"local_id"/);
  await page.getByRole("button", { name: "Run report", exact: true }).click();
  assert.match(await page.locator(".drawer-run").innerText(), /"worker_count": 100/);
  assert.match(await page.locator(".drawer-run").innerText(), /"holdout_score": null/);
  await seek(page, 0);
  assert.match(await page.locator(".drawer-run").innerText(), /No report was captured/);
  await seek(page, RECORDING.duration_seconds);
  checks.push("Events without a building retain their full envelope, and reports respect replay time");

  await page.getByRole("textbox", { name: "Find a worker" }).fill("worker-100");
  assert.equal(await page.locator(".trace-worker-row").count(), 1);
  await page.locator(".trace-worker-row").click();
  assert.match(await page.locator(".trace-inspector").innerText(), /worker-100/);
  assert.match(await page.locator(".trace-inspector .trace-goal").innerText(), /Advance the whole problem/);
  await page.getByRole("button", { name: "Close inspector" }).click();
  checks.push("The hundredth worker remains searchable and shows its recorded goal, not invented activity");

  await page.waitForTimeout(500);
  const before = await zoom(page);
  await page.mouse.move(stage.x + stage.width * 0.65, stage.y + stage.height * 0.35);
  await page.mouse.wheel(0, -140);
  await page.waitForTimeout(100);
  assert.ok(await zoom(page) > before);
  await page.getByRole("button", { name: "Reset view", exact: true }).click();
  assert.equal(await zoom(page), before);
  assert.equal(await page.getByRole("button", { name: "Reset view", exact: true }).count(), 0);
  checks.push("Wheel zoom works and one button returns to the whole city");

  let served = partial_recording(20);
  let response_status = 200;
  await page.route("**/recording.json", route => route.fulfill({ status: response_status, contentType: "application/json", body: JSON.stringify(served) }));
  await page.getByRole("button", { name: "Provenance", exact: true }).click();
  await page.getByRole("button", { name: "Follow recording.json", exact: true }).click();
  await page.waitForFunction(() => document.querySelector(".replay-source").textContent.includes("FOLLOWING"));
  await page.waitForFunction(() => Number(document.querySelector('[aria-label="Replay position"]').value) === 20);
  // The count of judged candidates, not of buildings: a longer recording has wider rings, so fewer lots per worker.
  const judged_so_far = await page.locator("button.mark-candidate").count();
  await page.getByRole("textbox", { name: "Find a worker" }).fill("worker-100");
  await page.locator(".trace-worker-row").click();
  served = RECORDING;
  await page.waitForFunction(duration => Number(document.querySelector('[aria-label="Replay position"]').value) === duration, RECORDING.duration_seconds, { timeout: 5000 });
  assert.match(await page.locator(".trace-inspector").innerText(), /worker-100/);
  const fully_built = await buildings(page);
  assert.ok(await page.locator("button.mark-candidate").count() > judged_so_far);
  response_status = 503;
  await page.getByRole("alert").waitFor({ timeout: 5000 });
  assert.equal(await buildings(page), fully_built);
  checks.push("File following grows the city, preserves inspection and surfaces transport failures with the last valid data intact");

  await page.locator('input[type="file"]').setInputFiles({ name: "invalid.json", mimeType: "application/json", buffer: Buffer.from("{}") });
  await page.getByRole("alert").filter({ hasText: "Could not open" }).waitFor();
  await page.locator('input[type="file"]').setInputFiles({ name: "recorded.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(RECORDING)) });
  await page.getByRole("alert").waitFor({ state: "hidden" });
  checks.push("Recording imports validate their schema instead of silently falling back");

  const narrow = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce", hasTouch: true });
  narrow.setDefaultTimeout(7000);
  narrow.on("pageerror", error => errors.push(error.message));
  await narrow.goto(url, { waitUntil: "networkidle" });
  assert.equal(await narrow.getByRole("button", { name: "Play replay", exact: true }).count(), 1);
  await seek(narrow, RECORDING.duration_seconds);
  await narrow.getByRole("textbox", { name: "Find a worker" }).fill("worker-100");
  await narrow.locator(".trace-worker-row").click();
  assert.equal(await narrow.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await screenshot(narrow, "city-narrow");
  await narrow.getByRole("button", { name: "Close inspector" }).click();
  const touch_bounds = await narrow.locator(".city-stage").boundingBox();
  const point = await narrow.evaluate(box => {
    for (const fraction of [0.5, 0.4, 0.6, 0.7]) {
      const x = box.x + box.width * 0.5;
      const y = box.y + box.height * fraction;
      if ([x - 45, x + 45].every(value => document.elementFromPoint(value, y)?.matches("canvas"))) return { x, y };
    }
    return null;
  }, touch_bounds);
  assert.ok(point);
  const prior_zoom = await zoom(narrow);
  const session = await narrow.context().newCDPSession(narrow);
  await session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: point.x - 20, y: point.y, id: 1 }, { x: point.x + 20, y: point.y, id: 2 }] });
  await session.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: point.x - 45, y: point.y, id: 1 }, { x: point.x + 45, y: point.y, id: 2 }] });
  await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await narrow.waitForTimeout(100);
  assert.ok(await zoom(narrow) > prior_zoom * 1.5);
  assert.equal(await narrow.locator(".trace-inspector").count(), 0);
  checks.push("Narrow screens, keyboard tabs, reduced motion and real two-touch pinch remain usable");
  const live = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  live.setDefaultTimeout(7000);
  live.on("pageerror", error => errors.push(error.message));
  await live.goto(`http://127.0.0.1:${run_server.httpServer.address().port}`, { waitUntil: "domcontentloaded" });
  await live.getByRole("status").waitFor();
  assert.match(await live.getByRole("status").innerText(), /Waiting for the run/);
  assert.equal(await live.locator(".city-stage").count(), 0);
  await writeFile(run_file, JSON.stringify({ ...partial_recording(20), name: "the followed run" }));
  await live.getByRole("heading", { name: "the followed run" }).waitFor();
  assert.match(await live.locator(".replay-source").innerText(), /FOLLOWING/);
  assert.ok(await buildings(live) > 0);
  assert.equal(RECORDING.run_states.at(-1).status.is_running, false);
  await writeFile(run_file, JSON.stringify({ ...RECORDING, name: "the followed run" }));
  await live.waitForFunction(() => document.querySelector(".replay-source").textContent.includes("RUN FINISHED"));
  await run_server.close();
  await live.waitForTimeout(4500);
  assert.equal(await live.getByRole("alert").count(), 0);
  checks.push("A server started on a run's recording waits for it, follows it without showing the bundled run, and stops asking once the run has finished");

  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ checks, console_errors: errors }, null, 2));
} finally {
  await browser.close();
  await server.close();
  await run_server.close();
}
