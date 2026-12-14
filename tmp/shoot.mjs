// Local mechanism check: headless Chrome over CDP against `vite preview`.
// Not a live verification. Usage: node tmp/shoot.mjs <baseUrl>
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const base = process.argv[2] ?? "http://localhost:4173/";
const here = resolve("tmp");
const profile = resolve(here, "chrome-profile");
mkdirSync(profile, { recursive: true });

const chrome = spawn(
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  ["--headless=new", "--remote-debugging-port=9333", `--user-data-dir=${profile}`, "--no-first-run", "about:blank"],
  { stdio: "ignore" },
);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let targets;
for (let i = 0; i < 50; i++) {
  try {
    targets = await (await fetch("http://127.0.0.1:9333/json")).json();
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

// 1. Fresh profile: first visit, empty cache.
await viewport(1440, 900);
await go(base + "#lang=nb");
await shot("landing-1440-empty-nb.png");

// 2. Put two models through the real flow, then clear the board.
const { root } = await send("DOM.getDocument");
const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[type=file][accept=".ifc,.ifczip"]' });
await send("DOM.setFileInputFiles", { nodeId, files: [resolve(here, "sample-a.ifc"), resolve(here, "sample-b.ifc")] });
await sleep(6000);
await shot("board-1440-after-drop.png");
await evaluate(`[...document.querySelectorAll('button')].find(b => /Tøm alle|Clear all/.test(b.textContent)).click()`);
await sleep(1500);
await shot("landing-1440-recent-nb.png");
console.log("overflow 1440", await overflow());

await go(base + "#lang=en");
await sleep(500);
await shot("landing-1440-recent-en.png");

// 3. Phone.
await viewport(390, 844);
await go(base + "#lang=nb");
await shot("landing-390-nb.png");
await evaluate(`(() => { const m = document.querySelector('main'); m.scrollTop = m.scrollHeight; })()`);
await sleep(300);
await shot("landing-390-nb-scrolled.png");
console.log("overflow 390", await overflow());

// 4. Reopen from the recent list, without the file.
await viewport(1440, 900);
await go(base + "#lang=nb");
await evaluate(`[...document.querySelectorAll('li button')][0].click()`);
await sleep(3000);
await shot("board-1440-reopened-from-cache.png");
console.log("after reopen", await evaluate(`document.querySelector('header')?.textContent.slice(0,120)`));

// 5. Inside an iframe the size of a skiplum.com content column.
await evaluate(`[...document.querySelectorAll('button')].find(b => /Tøm alle|Clear all/.test(b.textContent)).click()`);
await sleep(800);
writeFileSync(
  resolve(here, "iframe.html"),
  `<!doctype html><body style="margin:0;background:#fff;padding:40px"><iframe src="${base}#lang=nb" style="width:1100px;height:720px;border:1px solid #ccc"></iframe></body>`,
);
await go("file:///" + resolve(here, "iframe.html").replace(/\\/g, "/"));
await sleep(1500);
await shot("landing-iframe-1100.png");

ws.close();
chrome.kill();
process.exit(0);
