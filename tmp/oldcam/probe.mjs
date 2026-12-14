import { PerspectiveCamera, Vector3 } from "three";
for (const [label, mod] of [["HEAD", "./camera.ts"], ["fix", "../../src/viewer/camera.ts"]]) {
  const { Turntable } = await import(mod);
  const cam = new PerspectiveCamera(45, 640 / 560, 0.1, 1000);
  const t = new Turntable(); t.setExtent(100); t.radius = 60; t.apply(cam);
  const eye = cam.position.clone(), dir = cam.getWorldDirection(new Vector3());
  t.setPivot(new Vector3(12, 3, -8)); t.apply(cam);
  console.log(label, "eyeDrift", eye.distanceTo(cam.position).toExponential(2), "viewTurnDeg", (dir.angleTo(cam.getWorldDirection(new Vector3())) * 180 / Math.PI).toFixed(3));
}
