// Local mechanism check (NOT live): headless Chrome over CDP against `vite preview`.
// Real input via CDP Input.dispatchMouseEvent (trusted events, pointer capture engages).
// Asserts: a click selects (zoom-to-selection enables, pixels change) and, after Escape
// clears the selection, the canvas is pixel-identical to before the click (camera unchanged).
// Usage: node tmp/click-probe.mjs <baseUrl> <port>
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
const base = process.argv[2];
const port = Number(process.argv[3] ?? 9334);
const here = resolve("tmp");
const profile = resolve(here, `chrome-profile-${port}`);
mkdirSync(profile, { recursive: true });
const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe",
  ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--no-first-run", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets;
for (let i = 0; i < 50; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); if (targets.some((t) => t.type === "page")) break; } catch {} await sleep(200); }
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let seq = 0; const pending = new Map();
ws.addEventListener("message", (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } });
const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, (m) => (m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result))); ws.send(JSON.stringify({ id, method, params })); });
const evaluate = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.value;
const result0 = {};
await send("Page.enable"); await send("Runtime.enable"); await send("DOM.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: base + "#lang=en" }); await sleep(2000);
const { root } = await send("DOM.getDocument");
const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[type=file][accept=".ifc,.ifczip"]' });
await send("DOM.setFileInputFiles", { nodeId, files: [resolve(here, "sample-b.ifc")] });
await sleep(7000);
writeFileSync(resolve(here, `probe-${port}-page.png`), Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"));
result0.canvases = await evaluate(`JSON.stringify([...document.querySelectorAll('canvas')].map(c => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height, c.width, c.height]; }))`);
const rect = JSON.parse(await evaluate(`(() => { const c = document.querySelector('canvas'); const r = c.getBoundingClientRect(); return JSON.stringify({x:r.x,y:r.y,w:r.width,h:r.height}); })()`));
const zoomEnabled = () => evaluate(`(() => { const b = [...document.querySelector('canvas').parentElement.querySelectorAll('button')]; return b.length ? !b[b.length-1].disabled : null; })()`);
const clip = { x: rect.x, y: rect.y, width: rect.w, height: rect.h, scale: 1 };
const shot = async () => (await send("Page.captureScreenshot", { format: "png", clip })).data;
const mouse = (type, x, y, extra = {}) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1, ...extra });
const result = { ...result0, base, canvas: rect, tries: [] };
let ok = false;
// Candidate click points: canvas pixels that differ strongly from the field
// colour (sampled at the bottom-right corner), found by decoding a screenshot
// in the page's own 2D canvas.
const seed = await shot();
const candidates = JSON.parse(await evaluate(`new Promise((done) => { const img = new Image(); img.onload = () => {
  const c = document.createElement('canvas'); c.width = img.width; c.height = img.height; const g = c.getContext('2d'); g.drawImage(img, 0, 0);
  const d = g.getImageData(0, 0, c.width, c.height).data; const at = (x, y) => (y * c.width + x) * 4;
  const bg = at(c.width - 5, c.height - 5); const out = [];
  for (let y = 30; y < c.height - 5; y += 1) for (let x = 5; x < c.width - 5; x += 1) {
    const i = at(x, y); const diff = Math.abs(d[i]-d[bg]) + Math.abs(d[i+1]-d[bg+1]) + Math.abs(d[i+2]-d[bg+2]);
    if (diff > 120) out.push([x / c.width, y / c.height, diff]);
  }
  // Farthest from the canvas centre first: a re-aim toward the selection is
  // largest there, so that is where a camera move cannot hide.
  out.sort((p, q) => Math.abs(q[0] - 0.5) - Math.abs(p[0] - 0.5)); done(JSON.stringify(out.filter((_, k) => k % 3 === 0).slice(0, 25)));
}; img.src = 'data:image/png;base64,${seed}'; })`));
result.candidates = candidates.length;
for (const [fx, fy] of candidates) {
  const x = rect.x + rect.w * fx, y = rect.y + rect.h * fy;
  await mouse("mouseMoved", x, y, { button: "none" }); await sleep(400);
  const a = await shot();
  await mouse("mousePressed", x, y); await mouse("mouseReleased", x, y); await sleep(500);
  const selected = await zoomEnabled();
  const b = await shot();
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await sleep(500);
  const cleared = !(await zoomEnabled());
  const c = await shot();
  const diff = JSON.parse(await evaluate(`Promise.all(['${a}','${b}'].map((src) => new Promise((ok) => { const i = new Image(); i.onload = () => ok(i); i.src = 'data:image/png;base64,' + src; }))).then(([p, q]) => {
    const c = document.createElement('canvas'); c.width = p.width; c.height = p.height; const g = c.getContext('2d');
    g.drawImage(p, 0, 0); const d1 = g.getImageData(0, 0, c.width, c.height).data; g.drawImage(q, 0, 0); const d2 = g.getImageData(0, 0, c.width, c.height).data;
    const cx = ${fx} * c.width, cy = ${fy} * c.height; let far = 0;
    let n = 0, x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
    for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) { const k = (y * c.width + x) * 4;
      if (Math.abs(d1[k]-d2[k]) + Math.abs(d1[k+1]-d2[k+1]) + Math.abs(d1[k+2]-d2[k+2]) > 30) { if (y >= 30 && Math.hypot(x - cx, y - cy) > 40) far++; n++; x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); } }
    return JSON.stringify({ changedPixels: n, changedAwayFromClickBelowHud: far, bbox: n ? [x0, y0, x1, y1] : null, clickPx: [Math.round(${fx} * c.width), Math.round(${fy} * c.height)] });
  })`));
  const t = { at: [fx, fy], clickVsSelectedDiff: diff, selectedAfterClick: selected, highlightDrawn: a !== b, clearedByEscape: cleared, viewIdenticalAfterClear: a === c };
  result.tries.push(t);
  if (selected) {
    writeFileSync(resolve(here, `probe-${port}-before.png`), Buffer.from(a, "base64"));
    writeFileSync(resolve(here, `probe-${port}-selected.png`), Buffer.from(b, "base64"));
    writeFileSync(resolve(here, `probe-${port}-cleared.png`), Buffer.from(c, "base64"));
    ok = t.highlightDrawn && t.clearedByEscape && t.viewIdenticalAfterClear && diff.changedAwayFromClickBelowHud === 0;
    break;
  }
}
result.pass = ok;
console.log(JSON.stringify(result, null, 2));
ws.close(); chrome.kill(); process.exit(ok ? 0 : 1);
