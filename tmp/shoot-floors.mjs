// Local mechanism check: headless Chrome over CDP against `vite preview`.
// Not a live verification. Usage: node tmp/shoot.mjs <baseUrl>
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const base = process.argv[2] ?? "http://localhost:4175/";
const here = resolve("tmp");
const profile = resolve(here, "chrome-profile-floors");
mkdirSync(profile, { recursive: true });

const chrome = spawn(
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  ["--headless=new", "--remote-debugging-port=9346", `--user-data-dir=${profile}`, "--no-first-run", "about:blank"],
  { stdio: "ignore" },
);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let targets;
for (let i = 0; i < 50; i++) {
  try {
    targets = await (await fetch("http://127.0.0.1:9346/json")).json();
    if (targets.some((t) => t.type === "page")) break;
  } catch {}
  await sleep(200);
}
const page = targets.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let seq = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
const send = (method, params = {}) =>
  new Promise((res, rej) => {
    const id = ++seq;
    pending.set(id, (m) => (m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result)));
    ws.send(JSON.stringify({ id, method, params }));
  });
const evaluate = async (expr) =>
  (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.value;

await send("Page.enable");
await send("Runtime.enable");
await send("DOM.enable");

async function viewport(w, h) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 });
}
async function go(url) {
  await send("Page.navigate", { url });
  await sleep(1800);
}
async function shot(name, full = false) {
  const params = { format: "png" };
  if (full) {
    const m = await send("Page.getLayoutMetrics");
    params.captureBeyondViewport = true;
    params.clip = { x: 0, y: 0, width: m.cssContentSize.width, height: m.cssContentSize.height, scale: 1 };
  }
  const { data } = await send("Page.captureScreenshot", params);
  writeFileSync(resolve(here, name), Buffer.from(data, "base64"));
  console.log("wrote", name);
}
async function overflow() {
  return evaluate(
    `JSON.stringify({sw: document.scrollingElement.scrollWidth, cw: document.documentElement.clientWidth,
      wide: [...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1).length})`,
  );
}


const D = "C:/workspace/skiplum/client-projects/10016-kistefos/underprosjekter";
const ARK = D + "/KNM_Void-demo/01_inn/export_2026-09-14/KNM_ARK.ifc";
const RIB = D + "/KNM_Mottakskontroll/02_arbeid/KNM_RIB.ifc";
const logs = [];
ws.addEventListener("message", (e) => { const m = JSON.parse(e.data); if (m.method === "Runtime.consoleAPICalled" && ["error","warning"].includes(m.params.type)) logs.push(m.params.args.map(a=>a.value ?? a.description).join(" ")); if (m.method==="Runtime.exceptionThrown") logs.push("EXC " + m.params.exceptionDetails.text); });

async function load(file) {
  const { root } = await send("DOM.getDocument");
  const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[type=file][accept=".ifc,.ifczip"]' });
  await send("DOM.setFileInputFiles", { nodeId, files: [file] });
}
const cards = () => evaluate(`JSON.stringify([...document.querySelectorAll('[data-tile-id=kpis] > div > *')].map(e => e.textContent))`);


const RIV = D + "/KNM_Void-demo/01_inn/export_2026-09-14/KNM_RIV.ifc";
const RULES = resolve(here, "knm-floors-TEST.ruleset.json");
async function loadMany(files) {
  const { root } = await send("DOM.getDocument");
  const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[type=file][accept=".ifc,.ifczip"]' });
  await send("DOM.setFileInputFiles", { nodeId, files });
}
async function loadRules() {
  const { root } = await send("DOM.getDocument");
  const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[type=file][accept=".ids,.xml,.json"]' });
  await send("DOM.setFileInputFiles", { nodeId, files: [RULES] });
}
await viewport(1440, 900);
await go(base + "#lang=nb");
await loadMany([ARK, RIV, RIB]);
await sleep(14000);
await shot("floors-1440-no-config.png");
await loadRules();
await sleep(4000);
await shot("floors-1440-config.png");
console.log("storeys tile", await evaluate(`[...document.querySelectorAll('[data-tile-id=storeys]')].map(e=>e.innerText.replace(/\s+/g,' ').slice(0,400)).join('\n---\n')`));
console.log("verify rows", await evaluate(`[...document.querySelectorAll('[data-tile-id=verify]')].map(e=>(e.innerText.match(/Etasjeoppsett[^\n]*\n[^\n]*\n[^\n]*/)||[''])[0].replace(/\s+/g,' ')).join(' | ')`));
// Zoom into the storeys tile of the first board.
const rect = await evaluate(`JSON.stringify(document.querySelector('[data-tile-id=storeys]').getBoundingClientRect())`);
const r = JSON.parse(rect);
const { data } = await send("Page.captureScreenshot", { format: "png", clip: { x: r.x, y: r.y, width: r.width, height: r.height, scale: 2 } });
writeFileSync(resolve(here, "floors-1440-storeys-tile.png"), Buffer.from(data, "base64"));
console.log("wrote floors-1440-storeys-tile.png");
await go(base + "#lang=nb&page=setup");
await sleep(1500);
await shot("floors-1440-setup.png");
await viewport(390, 844);
await go(base + "#lang=nb");
await sleep(2500);
await shot("floors-390-config.png");
console.log("overflow 390", await evaluate(`JSON.stringify({sw: document.scrollingElement.scrollWidth, cw: document.documentElement.clientWidth})`));
console.log("console", JSON.stringify(logs.slice(0, 10)));
ws.close();
chrome.kill();
process.exit(0);
