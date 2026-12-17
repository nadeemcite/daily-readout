// Shared helpers for the Tech Word scenes: palette, toon materials, text labels and a tiny tween system.
import {
  CanvasTexture, Color, DataTexture, Group, Mesh, MeshToonMaterial, NearestFilter, RedFormat, SRGBColorSpace,
  Sprite, SpriteMaterial, Vector3,
} from "three";

export const PAL = {
  sun: 0xffd23f, sky: 0x4cc9f0, grape: 0x7b5cff, coral: 0xff6b6b, mint: 0x2ec4b6, pink: 0xff70a6,
  orange: 0xff9f1c, lime: 0x8ac926, white: 0xfffdf7, ink: 0x1d1b2f, gray: 0x6f6b8f, frost: 0x9fb8ff,
};
export const CYCLE = [PAL.sky, PAL.pink, PAL.sun, PAL.mint, PAL.orange, PAL.grape, PAL.lime, PAL.coral];
const css = (hex) => `#${hex.toString(16).padStart(6, "0")}`;

export function hash(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
export function rng(seed) {  // mulberry32: deterministic per label set
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function makeKit(root, reduced) {
  const grad = new DataTexture(new Uint8Array([110, 185, 255]), 3, 1, RedFormat);
  grad.minFilter = grad.magFilter = NearestFilter;
  grad.needsUpdate = true;
  const tracked = new Set();
  const kit = {
    root, reduced, t: 0, busy: false, disposables: [grad],
    mat(color) {
      const m = new MeshToonMaterial({ color, gradientMap: grad, transparent: true, opacity: 1 });
      kit.disposables.push(m);
      return m;
    },
    mesh(geom, color, parent = root) {
      kit.disposables.push(geom);
      const m = new Mesh(geom, kit.mat(color));
      parent.add(m);
      return m;
    },
    group(parent = root) { const g = new Group(); parent.add(g); return g; },
    label(text, o = {}) {
      const s = new Sprite(new SpriteMaterial({ transparent: true, depthWrite: false, depthTest: false }));
      s.renderOrder = 10;
      s.userData.opts = { bg: PAL.white, fg: PAL.ink, h: 0.3, border: PAL.ink, ...o };
      kit.retext(s, text);
      (o.parent || root).add(s);
      kit.disposables.push(s.material);
      return s;
    },
    retext(s, text) {
      const o = s.userData.opts, px = 64, pad = 22;
      const c = document.createElement("canvas"), g = c.getContext("2d");
      const font = `600 ${px}px Fredoka, "Baloo 2", system-ui, sans-serif`;
      g.font = font;
      const w = Math.ceil(g.measureText(text).width) + pad * 2, h = px + pad * 1.4;
      c.width = w; c.height = h;
      g.font = font; g.textBaseline = "middle"; g.textAlign = "center";
      if (o.bg !== null) {
        const r = h / 2.6;
        g.beginPath();
        if (g.roundRect) g.roundRect(4, 4, w - 8, h - 8, r); else g.rect(4, 4, w - 8, h - 8);
        g.fillStyle = css(o.bg); g.fill();
        if (o.border !== null) { g.lineWidth = 6; g.strokeStyle = css(o.border); g.stroke(); }
      }
      g.fillStyle = css(o.fg);
      g.fillText(text, w / 2, h / 2 + 3);
      const old = s.material.map;
      const tex = new CanvasTexture(c);
      tex.colorSpace = SRGBColorSpace;
      s.material.map = tex; s.material.needsUpdate = true;
      if (old) old.dispose();
      s.userData.tex = tex;
      const base = o.h * (w / h);
      s.userData.base = [base, o.h];
      s.scale.set(base * (s.userData.k ?? 1), o.h * (s.userData.k ?? 1), 1);
    },
    // Tween targets: p = position [x,y,z], s = uniform scale or [x,y,z], a = opacity, c = color, delay = seconds.
    to(o, { p, s, a, c, delay = 0 }) {
      const u = o.userData;
      if (!u.tw) {
        u.tw = { p: o.position.clone(), s: o.isSprite ? (u.k ?? 1) : o.scale.clone(), a: u.alpha ?? 1, c: null, at: 0 };
        u.alpha = u.alpha ?? 1;
        u.k = u.k ?? 1;
      }
      if (p) { u.tw.p.set(p[0], p[1], p[2]); u.tw.moveP = true; }
      if (s !== undefined) u.tw.s = o.isSprite ? s : (Array.isArray(s) ? new Vector3(...s) : new Vector3(s, s, s));
      if (a !== undefined) u.tw.a = a;
      if (c !== undefined) u.tw.c = new Color(c);
      u.tw.at = reduced ? 0 : kit.t + delay;
      tracked.add(o);
      kit.busy = true;
      if (reduced) kit.settle(o);
      return o;
    },
    // Place instantly (no tween), e.g. the hidden start state.
    put(o, { p, s, a }) {
      if (p) o.position.set(p[0], p[1], p[2]);
      if (s !== undefined) kit.applyScale(o, s);
      if (a !== undefined) kit.alpha(o, a);
      if (o.userData.tw) {
        if (p) o.userData.tw.p.copy(o.position);
        if (s !== undefined) o.userData.tw.s = o.isSprite ? s : (Array.isArray(s) ? new Vector3(...s) : new Vector3(s, s, s));
        if (a !== undefined) o.userData.tw.a = a;
      }
      return o;
    },
    applyScale(o, s) {
      if (o.isSprite) { o.userData.k = s; const [bw, bh] = o.userData.base; o.scale.set(bw * s, bh * s, 1); }
      else if (Array.isArray(s)) o.scale.set(...s);
      else if (s.isVector3) o.scale.copy(s);
      else o.scale.setScalar(s);
    },
    alpha(o, a) {
      o.userData.alpha = a;
      o.visible = a > 0.01;
      o.traverse((x) => { if (x.material) x.material.opacity = a * (x.userData.alphaMul ?? 1); });
    },
    settle(o) {
      const tw = o.userData.tw;
      if (tw.moveP) o.position.copy(tw.p);
      kit.applyScale(o, tw.s); kit.alpha(o, tw.a);
      if (tw.c && o.material && o.material.color) o.material.color.copy(tw.c);
    },
    tick(dt) {
      kit.t += dt;
      const k = reduced ? 1 : 1 - Math.exp(-dt * 6.5);
      let busy = false;
      for (const o of tracked) {
        const tw = o.userData.tw;
        if (tw.at > kit.t) { busy = true; continue; }
        if (tw.moveP) o.position.lerp(tw.p, k);
        if (o.isSprite) {
          const cur = o.userData.k + (tw.s - o.userData.k) * k;
          kit.applyScale(o, cur);
          if (Math.abs(tw.s - cur) > 1e-3) busy = true;
        } else {
          o.scale.lerp(tw.s, k);
          if (o.scale.distanceToSquared(tw.s) > 1e-6) busy = true;
        }
        const a = o.userData.alpha + (tw.a - o.userData.alpha) * k;
        kit.alpha(o, a);
        if (tw.c && o.material && o.material.color) { o.material.color.lerp(tw.c, k); }
        if (Math.abs(tw.a - a) > 1e-3 || (tw.moveP && o.position.distanceToSquared(tw.p) > 1e-6)) busy = true;
      }
      kit.busy = busy;
    },
    hide(...objs) { for (const o of objs) kit.put(o, { s: 0.001, a: 0 }); },
  };
  return kit;
}
