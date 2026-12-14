import { readFileSync } from "node:fs";
import { initSync, IfcModel } from "../vendor/ifcfast-wasm/ifcfast_wasm.js";
initSync({ module: readFileSync(new URL("../vendor/ifcfast-wasm/ifcfast_wasm_bg.wasm", import.meta.url)) });
for (const p of process.argv.slice(2)) {
const m = IfcModel.fromBytes(new Uint8Array(readFileSync(p)), "x.ifc");
const el = new Map();
m.streamMeshes(250,(meta,pos)=>{ for (const r of JSON.parse(meta)) { let lo=Infinity,hi=-Infinity; for(let v=r.v0;v<r.v0+r.vn;v++){const z=pos[v*3+2]; if(z<lo)lo=z; if(z>hi)hi=z;} el.set(r.guid,{lo,hi,storey:r.storey_guid,entity:r.entity}); }});
const shift = JSON.parse(m.streamShiftJson());
const s = JSON.parse(m.summaryJson()); const g = JSON.parse(m.graphJson());
console.log("\n==", p.split(/[\/]/).pop(), "scale", s.unit_scale, s.length_unit, "shift", shift, "products", g.products.length, "meshed", el.size, "contained", g.contained_in.length);
const cont = new Map(g.contained_in.map(c=>[c.product_guid,c.storey_guid]));
for (const st of [...g.storeys].sort((a,b)=>a.elevation-b.elevation)) {
  const lows = [...el.entries()].filter(([gid,e])=>cont.get(gid)===st.guid).map(([,e])=>e.lo+shift[2]).sort((a,b)=>a-b);
  const q=(f)=>lows.length?lows[Math.floor(f*(lows.length-1))].toFixed(2):"-";
  console.log(`  ${String(st.name).padEnd(24)} elev ${(st.elevation*s.unit_scale).toFixed(3).padStart(9)}  n ${String(lows.length).padStart(5)}  bottom p5 ${q(.05)} p25 ${q(.25)} p50 ${q(.5)} p95 ${q(.95)}`);
}
// product rows not meshed / by storey_guid in meta vs contained
let diff=0; for (const [gid,e] of el) if ((e.storey??null)!==(cont.get(gid)??null)) diff++;
console.log("  meta storey vs contained_in differ:", diff, " products with parent_guid:", g.products.filter(p=>p.parent_guid).length);
m.free();
}
