// Tech Word 3D scenes (P4). Lazy-loaded by edition.js only when the Tech Word card comes near the
// viewport; everything is self-hosted. If WebGL is missing, mount() throws and the page keeps the plain
// step-through. With prefers-reduced-motion: no ambient motion, tweens snap, frames render only on change.
import { DirectionalLight, HemisphereLight, PerspectiveCamera, Scene, WebGLRenderer } from "three";
import { makeKit } from "./kit.js";
import { SCENES } from "./scenes.js";

export const VERSION = "p4-1";

export async function mount(host, { scene, labels, steps, reduced }) {
  const build = SCENES[scene];
  if (!build) throw new Error(`unknown scene ${scene}`);
  if (document.fonts && document.fonts.load) {
    try { await document.fonts.load('600 64px Fredoka'); } catch (e) { /* system font is fine */ }
  }
  const renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-hidden", "true");
  host.appendChild(canvas);

  const sc = new Scene();
  sc.add(new HemisphereLight(0xffffff, 0x2a2650, 2.2));
  const sun = new DirectionalLight(0xffffff, 2.2);
  sun.position.set(3, 5, 6);
  sc.add(sun);
  const camera = new PerspectiveCamera(38, 16 / 10, 0.1, 60);
  const kit = makeKit(sc, reduced);
  const root = kit.group(sc);
  kit.root = root;
  const s = build(kit, labels, steps);

  // ---- view: fit width on narrow cards, gentle sway, drag to turn (horizontal only on touch)
  let w = 0, h = 0, yaw = 0, pitch = 0, dragging = false, px = 0, py = 0, touched = 0;
  function resize() {
    const r = host.getBoundingClientRect();
    if (!r.width || (r.width === w && r.height === h)) return;
    w = r.width; h = r.height;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    const dist = 7.6 / Math.min(1, camera.aspect / 1.55);
    camera.position.set(0, 1.0, dist);
    camera.lookAt(0, 0.2, 0);
    camera.updateProjectionMatrix();
    kick();
  }
  canvas.addEventListener("pointerdown", (e) => { dragging = true; px = e.clientX; py = e.clientY; canvas.setPointerCapture(e.pointerId); kick(); });
  canvas.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    yaw = Math.max(-0.9, Math.min(0.9, yaw + (e.clientX - px) * 0.008));
    if (e.pointerType === "mouse") pitch = Math.max(-0.3, Math.min(0.45, pitch + (e.clientY - py) * 0.006));
    px = e.clientX; py = e.clientY; touched = kit.t; kick();
  });
  const end = () => { dragging = false; };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("dblclick", () => { yaw = 0; pitch = 0; kick(); });

  // ---- loop: only while on screen and the tab is visible
  let raf = 0, last = 0, visible = true;
  const wanted = () => visible && !document.hidden && (!reduced || kit.busy || dragging);
  function frame(now) {
    raf = 0;
    const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    s.update(kit.t, dt);
    kit.tick(dt);
    const idle = !reduced && !dragging && kit.t - touched > 4;
    root.rotation.y += ((idle ? Math.sin(kit.t * 0.35) * 0.22 : yaw) - root.rotation.y) * (reduced ? 1 : 0.08);
    root.rotation.x += ((idle ? 0.05 : pitch) - root.rotation.x) * (reduced ? 1 : 0.08);
    renderer.render(sc, camera);
    if (wanted()) raf = requestAnimationFrame(frame);
  }
  function kick() { if (!raf && visible && !document.hidden) { last = performance.now(); raf = requestAnimationFrame(frame); } }
  const ro = new ResizeObserver(resize);
  ro.observe(host);
  const io = new IntersectionObserver((es) => { visible = es[0].isIntersecting; if (visible) kick(); });
  io.observe(host);
  const onVis = () => kick();
  document.addEventListener("visibilitychange", onVis);

  const P = s.P;
  let cur = null;
  function goto(i, n) {  // caption step i of n -> scene phase 1..P-1 (first..last); i < 0 (before play): intro 0
    const k = i < 0 ? 0 : n <= 1 ? P - 1 : 1 + Math.round((i * (P - 2)) / (n - 1));
    if (k === cur) return;
    cur = k;
    s.phase(k);
    kick();
  }
  resize();
  goto(-1, steps);
  host.classList.add("ready");
  return {
    goto,
    dispose() {
      cancelAnimationFrame(raf); ro.disconnect(); io.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      kit.disposables.forEach((d) => d.dispose && d.dispose());
      renderer.dispose(); canvas.remove();
    },
  };
}
