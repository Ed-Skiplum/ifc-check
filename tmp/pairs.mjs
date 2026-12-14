import { readFileSync } from "node:fs";
import { initSync, IfcModel } from "../vendor/ifcfast-wasm/ifcfast_wasm.js";
import { checkMeshPlacement, collectBoxes, unshiftBoxes } from "../src/engine/placement.ts";
initSync({ module: readFileSync(new URL("../vendor/ifcfast-wasm/ifcfast_wasm_bg.wasm", import.meta.url)) });
for (const p of process.argv.slice(2)) {
  const m = IfcModel.fromBytes(new Uint8Array(readFileSync(p)), "x");
  const boxes = new Map(); m.streamMeshes(250,(meta,pos)=>collectBoxes(boxes, JSON.parse(meta), pos));
  unshiftBoxes(boxes, JSON.parse(m.streamShiftJson()));
  const s = JSON.parse(m.summaryJson()), g = JSON.parse(m.graphJson());
  const c = checkMeshPlacement(g, s, boxes);
  console.log("\n==", p.split("/").pop(), c.findings.length, c.detail);
  const pairs = new Map();
  for (const f of c.findings) { if (f.code!=="storey-mismatch") continue; const k=`${f.params.storey} -> ${f.params.expected} | ${f.entity}`; const d=(f.params.bottom-f.params.elevation); const e=pairs.get(k)??{n:0,d:[]}; e.n++; e.d.push(d); pairs.set(k,e);}
  for (const [k,e] of [...pairs].sort((a,b)=>b[1].n-a[1].n).slice(0,14)) { e.d.sort((a,b)=>a-b); console.log(`  ${String(e.n).padStart(4)}  ${k}   delta ${e.d[0].toFixed(2)}..${e.d[e.d.length-1].toFixed(2)}`); }
}
