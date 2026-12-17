// Tech Word scene templates. Each one is driven by the edition's labels (`tokens`) and exposes P phases;
// the page maps its 3-6 caption steps onto those phases (first step -> phase 0, last step -> last phase).
import {
  BoxGeometry, CylinderGeometry, GridHelper, IcosahedronGeometry, QuadraticBezierCurve3, SphereGeometry,
  TorusGeometry, TubeGeometry, Vector3,
} from "three";
import { CYCLE, PAL, hash, rng } from "./kit.js";

const xs = (n, span) => Array.from({ length: n }, (_, i) => (n === 1 ? 0 : -span / 2 + (span * i) / (n - 1)));
const softmax = (v, T = 1) => {
  const m = Math.max(...v), e = v.map((x) => Math.exp((x - m) / T)), s = e.reduce((a, b) => a + b, 0);
  return e.map((x) => x / s);
};
const pct = (p) => `${Math.round(p * 100)}%`;

// ---------------------------------------------------------------- attention: words look at each other
function attention(kit, labels) {
  const n = labels.length, X = xs(n, Math.min(5.8, n * 1.0)), Y = -0.9;
  const boxes = labels.map((w, i) => {
    const b = kit.mesh(new BoxGeometry(0.86, 0.46, 0.3), CYCLE[i % CYCLE.length]);
    const l = kit.label(w, { h: 0.3 });
    kit.hide(b, l);
    kit.put(b, { p: [X[i], Y, 0] }); kit.put(l, { p: [X[i], Y - 0.48, 0.2] });
    return { b, l };
  });
  const qkv = labels.map((_, i) => [PAL.sun, PAL.sky, PAL.pink].map((c, j) => {
    const m = kit.mesh(new BoxGeometry(0.17, 0.17, 0.17), c);
    kit.hide(m); kit.put(m, { p: [X[i] + (j - 1) * 0.24, Y + 0.38, 0] });
    return m;
  }));
  const qkvTag = kit.label("Q · K · V", { h: 0.24, bg: PAL.ink, fg: PAL.sun, border: PAL.sun });
  kit.hide(qkvTag); kit.put(qkvTag, { p: [X[0] - 0.2, Y + 0.85, 0] });
  // weights: deterministic per (word, word), softmaxed per focus; a word attends to itself a bit too.
  const W = labels.map((a, i) => softmax(labels.map((b, j) => (i === j ? 0.4 : ((hash(a + "|" + b) % 1000) / 1000) * 2.4)), 0.7));
  const arcs = labels.map((_, f) => labels.map((_, j) => {
    if (j === f) return null;
    const a = new Vector3(X[f], Y + 0.3, 0), b = new Vector3(X[j], Y + 0.3, 0);
    const h = 0.55 + Math.abs(X[f] - X[j]) * 0.32;
    const curve = new QuadraticBezierCurve3(a, new Vector3((X[f] + X[j]) / 2, Y + 0.3 + h * 1.6, -0.2), b);
    const tube = kit.mesh(new TubeGeometry(curve, 40, 0.012 + 0.07 * W[f][j], 6, false), PAL.sun);
    const dot = kit.mesh(new SphereGeometry(0.06, 12, 10), PAL.white);
    const tag = kit.label(pct(W[f][j]), { h: 0.22, bg: PAL.ink, fg: PAL.white, border: PAL.sun });
    const mid = curve.getPoint(0.5);
    kit.put(tag, { p: [mid.x, mid.y + 0.12, 0] });
    kit.hide(tube, dot, tag);
    return { tube, dot, tag, curve, w: W[f][j] };
  }));
  const ctx = labels.map((_, i) => {
    const s = kit.mesh(new SphereGeometry(0.2, 20, 14), CYCLE[i % CYCLE.length]);
    kit.hide(s); kit.put(s, { p: [X[i], Y + 2.3, 0] });
    return s;
  });
  const ctxTag = kit.label("each word, now with context", { h: 0.26, bg: PAL.ink, fg: PAL.white, border: PAL.mint });
  kit.hide(ctxTag); kit.put(ctxTag, { p: [0, Y + 2.85, 0] });
  let phase = -1, focus = n - 1;
  function showArcs(f, on) {
    arcs.forEach((row, i) => row.forEach((a) => {
      if (!a) return;
      const vis = on && i === f;
      kit.to(a.tube, { s: 1, a: vis ? 0.35 + 0.65 * a.w / Math.max(...W[f]) : 0 });
      kit.to(a.tag, { s: vis ? 1 : 0.001, a: vis ? 1 : 0 });
      if (!vis) kit.alpha(a.dot, 0);
    }));
    boxes.forEach(({ b }, i) => kit.to(b, { s: on && i === f ? 1.18 : 1, p: [X[i], Y + (on && i === f ? 0.08 : 0), 0] }));
  }
  return {
    P: 5,
    phase(k) {
      phase = k;
      boxes.forEach(({ b, l }, i) => { kit.to(b, { s: 1, a: 1, delay: i * 0.12 }); kit.to(l, { s: 1, a: 1, delay: i * 0.12 }); });
      qkv.forEach((g, i) => g.forEach((m) => kit.to(m, { s: k >= 1 ? 1 : 0.001, a: k >= 1 ? 1 : 0, delay: k === 1 ? i * 0.15 : 0 })));
      kit.to(qkvTag, { s: k === 1 ? 1 : 0.001, a: k === 1 ? 1 : 0 });
      focus = n - 1;
      showArcs(focus, k >= 2 && k < 4);
      ctx.forEach((s, i) => kit.to(s, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0, delay: k >= 4 ? i * 0.15 : 0 }));
      kit.to(ctxTag, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0 });
      if (k >= 4) arcs.flat().forEach((a) => a && (kit.to(a.tube, { a: 0.12 }), kit.to(a.tag, { a: 0, s: 0.001 })));
    },
    update(t) {
      if (phase === 3 && !kit.reduced) {
        const f = Math.floor(t / 1.7) % n;
        if (f !== focus) { focus = f; showArcs(f, true); }
      }
      if ((phase === 2 || phase === 3) && !kit.reduced) {
        arcs[focus].forEach((a, j) => {
          if (!a) return;
          const u = ((t * 0.6 + j * 0.17) % 1);
          a.dot.position.copy(a.curve.getPoint(1 - u));
          kit.alpha(a.dot, 0.9); a.dot.scale.setScalar(0.6 + a.w * 2.4); a.dot.visible = true;
        });
      }
    },
  };
}

// ---------------------------------------------------------------- vectors: meaning as positions in space
function vectors(kit, labels) {
  const n = labels.length, r = rng(hash(labels.join("|")));
  const Q = new Vector3(0.9, 0.45, 0.2);
  const pos = labels.map((_, i) => {
    if (i === 0) return Q.clone();
    if (i <= 2) return Q.clone().add(new Vector3(i === 1 ? -0.75 : 0.55, i === 1 ? 0.35 : -0.55, i === 1 ? 0.3 : -0.25));
    let p;
    for (let tries = 0; tries < 40; tries++) {
      p = new Vector3(-2.7 + r() * 4.2, -0.9 + r() * 2.4, -1 + r() * 2);
      if (p.distanceTo(Q) > 1.9) break;
    }
    return p;
  });
  const grid = new GridHelper(6.4, 8, PAL.frost, PAL.gray);
  grid.position.set(0, -1.25, 0);
  grid.traverse((x) => { if (x.material) { x.material.transparent = true; x.userData.alphaMul = 0.45; } });
  kit.root.add(grid); kit.disposables.push(grid.geometry, grid.material); kit.hide(grid);
  const X0 = xs(n, Math.min(6, n * 0.85));
  const pts = labels.map((w, i) => {
    const s = kit.mesh(new SphereGeometry(i === 0 ? 0.2 : 0.15, 20, 14), i === 0 ? PAL.sun : CYCLE[(i + 1) % CYCLE.length]);
    const l = kit.label(i === 0 ? `query: ${w}` : w, { h: 0.26, bg: i === 0 ? PAL.sun : PAL.white });
    kit.hide(s, l);
    kit.put(s, { p: [X0[i], -1.6, 0] }); kit.put(l, { p: [X0[i], -1.6, 0.2] });
    return { s, l };
  });
  const lines = pos.map((p, i) => {
    if (i === 0) return null;
    const near = i <= 2;
    const d = p.clone().sub(Q), len = d.length();
    const c = kit.mesh(new CylinderGeometry(near ? 0.025 : 0.01, near ? 0.025 : 0.01, len, 6), near ? PAL.mint : PAL.gray);
    c.position.copy(Q).addScaledVector(d, 0.5);
    c.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), d.clone().normalize());
    kit.hide(c);
    return c;
  });
  const ranks = [1, 2].map((i) => {
    const l = kit.label(`#${i}`, { h: 0.24, bg: PAL.mint, fg: PAL.ink });
    kit.hide(l); kit.put(l, { p: [pos[i].x - 0.32, pos[i].y + 0.05, pos[i].z + 0.2] });
    return l;
  });
  let phase = -1;
  return {
    P: 5,
    phase(k) {
      phase = k;
      kit.to(grid, { s: k >= 1 ? 1 : 0.001, a: k >= 1 ? 1 : 0 });
      pts.forEach(({ s, l }, i) => {
        const show = i > 0 || k >= 2;
        const at = k >= 1 ? pos[i] : new Vector3(X0[i], -0.4, 0);
        const dim = k >= 4 && i > 2;
        kit.to(s, { p: [at.x, at.y, at.z], s: show ? (k >= 4 && i > 0 && i <= 2 ? 1.5 : 1) : 0.001, a: show ? (dim ? 0.25 : 1) : 0, delay: i * 0.1 });
        kit.to(l, { p: [at.x, at.y + 0.32, at.z + 0.1], s: show ? 1 : 0.001, a: show ? (dim ? 0.3 : 1) : 0, delay: i * 0.1 });
      });
      lines.forEach((c, i) => c && kit.to(c, { s: k >= 3 ? 1 : 0.001, a: k >= 3 ? (i <= 2 ? 1 : (k >= 4 ? 0.1 : 0.45)) : 0, delay: k === 3 ? i * 0.1 : 0 }));
      ranks.forEach((l) => kit.to(l, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0 }));
    },
    update(t) {
      if (phase >= 2 && !kit.reduced) pts[0].s.scale.setScalar(1 + 0.12 * Math.sin(t * 4));
    },
  };
}

// ---------------------------------------------------------------- chunks: split, score, rerank
function chunks(kit, labels) {
  const n = labels.length, H = 2.6, h = H / n - 0.06, X = xs(n, Math.min(6, n * 1.15));
  const score = labels.map((w) => 0.25 + ((hash(w) % 1000) / 1000) * 0.75);
  const order = [...score.keys()].sort((a, b) => score[b] - score[a]);
  const top = new Set(order.slice(0, 2));
  const doc = kit.mesh(new BoxGeometry(1.25, H + 0.25, 0.06), PAL.frost);
  const docTag = kit.label("one long document", { h: 0.28 });
  kit.put(docTag, { p: [0, H / 2 + 0.45, 0.1] });
  const pieces = labels.map((w, i) => {
    const g = kit.group();
    const slab = kit.mesh(new BoxGeometry(1.0, h, 0.1), PAL.white, g);
    for (let r = 0; r < 3; r++) {
      const line = kit.mesh(new BoxGeometry(0.75 - r * 0.12, Math.min(0.05, h / 8), 0.02), CYCLE[i % CYCLE.length], g);
      line.position.set(-0.05 * r, h / 2 - (h / 4) * (r + 1), 0.06);
    }
    const l = kit.label(w, { h: 0.24, parent: g });
    l.position.set(0, -h / 2 - 0.2, 0.15);
    const vec = kit.mesh(new SphereGeometry(0.11, 16, 12), CYCLE[i % CYCLE.length], g);
    vec.position.set(0, h / 2 + 0.22, 0);
    kit.hide(vec);
    const bar = kit.mesh(new BoxGeometry(0.18, 1, 0.18), PAL.sun, g);
    bar.geometry.translate(0, 0.5, 0);
    bar.position.set(0.62, -h / 2, -0.05);
    kit.hide(bar);
    const pt = kit.label(pct(score[i]), { h: 0.2, bg: PAL.ink, fg: PAL.sun, border: PAL.sun, parent: g });
    pt.position.set(0.62, -h / 2 + score[i] * 1.2 + 0.18, 0.1);
    kit.hide(pt);
    kit.put(g, { p: [0, H / 2 - h / 2 - i * (h + 0.06) - 0.03, 0.08] });
    kit.hide(l);
    return { g, l, vec, bar, pt };
  });
  const beam = kit.mesh(new BoxGeometry(0.06, 3.4, 0.06), PAL.sun);
  kit.hide(beam);
  const q = kit.label("query", { h: 0.26, bg: PAL.sun });
  kit.hide(q); kit.put(q, { p: [0, 1.95, 0.2] });
  let phase = -1;
  return {
    P: 5,
    phase(k) {
      phase = k;
      kit.to(doc, { s: 1, a: k === 0 ? 1 : 0 });
      kit.to(docTag, { s: k === 0 ? 1 : 0.001, a: k === 0 ? 1 : 0 });
      pieces.forEach(({ g, l, vec, bar, pt }, i) => {
        const slot = k >= 4 ? order.indexOf(i) : i;
        const y = k >= 1 ? -0.35 : H / 2 - h / 2 - i * (h + 0.06) - 0.03;
        const z = k >= 4 && top.has(i) ? 0.7 : 0.08;
        kit.to(g, { p: [k >= 1 ? X[slot] : 0, y, z], s: 1, a: k >= 4 && !top.has(i) ? 0.3 : 1, delay: k === 1 ? i * 0.12 : 0 });
        kit.to(l, { s: k >= 1 ? 1 : 0.001, a: k >= 1 ? 1 : 0 });
        kit.to(vec, { s: k >= 2 ? 1 : 0.001, a: k >= 2 ? 1 : 0, delay: k === 2 ? i * 0.12 : 0 });
        kit.to(bar, { s: k >= 3 ? [1, score[i] * 1.2, 1] : [1, 0.001, 1], a: k >= 3 ? 1 : 0, delay: k === 3 ? 0.4 + i * 0.25 : 0 });
        kit.to(pt, { s: k >= 3 ? 1 : 0.001, a: k >= 3 ? 1 : 0, delay: k === 3 ? 0.6 + i * 0.25 : 0 });
      });
      kit.to(q, { s: k >= 3 ? 1 : 0.001, a: k >= 3 ? 1 : 0 });
      kit.to(beam, { s: k === 3 ? 1 : 0.001, a: k === 3 ? 0.8 : 0 });
    },
    update(t) {
      if (phase === 3) {
        const x = kit.reduced ? 0 : Math.sin(t * 1.6) * (X[X.length - 1] + 0.3);
        beam.position.set(x, 0.2, 0.3);
        q.position.x = x;
      }
    },
  };
}

// ---------------------------------------------------------------- agent_loop: think -> act -> observe
function agentLoop(kit, labels) {
  const n = labels.length;
  const core = kit.mesh(new IcosahedronGeometry(0.55, 0), PAL.grape);
  const coreTag = kit.label("LLM", { h: 0.28 });
  kit.put(coreTag, { p: [0, -0.85, 0.3] });
  const ring = kit.mesh(new TorusGeometry(0.95, 0.04, 8, 48), PAL.sun);
  ring.rotation.x = Math.PI / 2.4;
  const thinkTag = kit.label("think", { h: 0.24, bg: PAL.ink, fg: PAL.sun, border: PAL.sun });
  kit.put(thinkTag, { p: [0.9, 0.95, 0.3] });
  const user = kit.mesh(new SphereGeometry(0.3, 20, 14), PAL.mint);
  const userTag = kit.label("you", { h: 0.26 });
  const U = new Vector3(-2.75, -0.6, 0);
  kit.put(user, { p: [U.x, U.y, U.z] }); kit.put(userTag, { p: [U.x, U.y - 0.5, 0.3] });
  const T = labels.map((_, i) => {
    const a = (-55 + (110 * i) / Math.max(1, n - 1)) * (Math.PI / 180);
    return new Vector3(2.35 * Math.cos(a) + 0.2, 1.75 * Math.sin(a) + 0.2, -0.3);
  });
  const tools = labels.map((w, i) => {
    const b = kit.mesh(new BoxGeometry(0.42, 0.42, 0.42), CYCLE[(i + 3) % CYCLE.length]);
    const l = kit.label(w, { h: 0.24 });
    kit.put(b, { p: [T[i].x, T[i].y, T[i].z] }); kit.put(l, { p: [T[i].x, T[i].y - 0.42, T[i].z + 0.3] });
    return { b, l };
  });
  const packet = kit.mesh(new SphereGeometry(0.11, 16, 12), PAL.sun);
  const loopTag = kit.label("loop 1", { h: 0.24, bg: PAL.ink, fg: PAL.white, border: PAL.mint });
  kit.put(loopTag, { p: [-1.1, 1.55, 0.3] });
  const done = kit.label("answer ✓", { h: 0.28, bg: PAL.mint });
  kit.put(done, { p: [U.x + 0.2, U.y + 0.62, 0.3] });
  kit.hide(core, coreTag, ring, thinkTag, user, userTag, packet, loopTag, done, ...tools.flatMap((t) => [t.b, t.l]));
  let phase = -1, loops = 0, lastCycle = -1;
  const C = new Vector3(0, 0.1, 0), tmp = new Vector3();
  return {
    P: 4,
    phase(k) {
      phase = k;
      [core, coreTag, user, userTag].forEach((o) => kit.to(o, { s: 1, a: 1 }));
      kit.to(ring, { s: k >= 1 ? 1 : 0.001, a: k >= 1 ? 1 : 0 });
      kit.to(thinkTag, { s: k >= 1 && k < 3 ? 1 : 0.001, a: k >= 1 && k < 3 ? 1 : 0 });
      tools.forEach(({ b, l }, i) => { kit.to(b, { s: k >= 2 ? 1 : 0.001, a: k >= 2 ? 1 : 0, delay: i * 0.1 }); kit.to(l, { s: k >= 2 ? 1 : 0.001, a: k >= 2 ? 1 : 0, delay: i * 0.1 }); });
      kit.to(loopTag, { s: k === 2 ? 1 : 0.001, a: k === 2 ? 1 : 0 });
      kit.to(done, { s: k >= 3 ? 1 : 0.001, a: k >= 3 ? 1 : 0, delay: k >= 3 ? 1 : 0 });
      kit.to(user, { s: k >= 3 ? 1.25 : 1 });
      if (kit.reduced) {
        const at = k === 0 ? C : k === 2 ? T[0] : k === 3 ? U : C;
        kit.put(packet, { p: [at.x, at.y + 0.6, at.z + 0.2], s: 1, a: 1 });
      }
    },
    update(t) {
      if (phase < 0) return;
      if (!kit.reduced) { core.rotation.y = t * 0.6; core.rotation.x = Math.sin(t * 0.7) * 0.2; ring.rotation.z = t * 1.4; }
      if (kit.reduced) return;
      kit.alpha(packet, 1); packet.scale.setScalar(1);
      if (phase === 0 || phase === 1) {
        const u = phase === 0 ? Math.min(1, (t % 3) / 1.6) : (t % 2) / 2;
        if (phase === 0) packet.position.lerpVectors(U, C, u);
        else packet.position.set(C.x + Math.cos(u * Math.PI * 2) * 0.95, C.y + Math.sin(u * Math.PI * 2) * 0.4, C.z + Math.sin(u * Math.PI * 2) * 0.6);
      } else if (phase === 2) {
        const cyc = Math.floor(t / 2.6), u = (t % 2.6) / 2.6, i = cyc % n;
        if (cyc !== lastCycle) { lastCycle = cyc; loops = (loops % 9) + 1; kit.retext(loopTag, `act → observe · loop ${loops}`); }
        tmp.copy(T[i]);
        packet.position.lerpVectors(u < 0.5 ? C : tmp, u < 0.5 ? tmp : C, u < 0.5 ? u * 2 : (u - 0.5) * 2);
        tools.forEach(({ b }, j) => b.scale.setScalar(j === i && Math.abs(u - 0.5) < 0.12 ? 1.35 : 1));
      } else {
        const u = Math.min(1, (t % 3.2) / 1.4);
        packet.position.lerpVectors(C, U, u);
      }
    },
  };
}

// ---------------------------------------------------------------- layers: a network, frozen + adapters
function layers(kit, labels) {
  const n = labels.length, gap = Math.min(0.7, 3.2 / n), Y = labels.map((_, i) => -1.35 + i * gap);
  const plates = labels.map((w, i) => {
    const p = kit.mesh(new BoxGeometry(2.6, 0.1, 1.3), CYCLE[i % CYCLE.length]);
    const l = kit.label(w, { h: 0.24 });
    const dots = [];
    for (let a = 0; a < 5; a++) for (let b = 0; b < 2; b++) {
      const d = kit.mesh(new SphereGeometry(0.06, 10, 8), PAL.white, p);
      d.position.set(-1 + a * 0.5, 0.09, -0.3 + b * 0.6);
      dots.push(d);
    }
    kit.hide(p, l);
    kit.put(p, { p: [-0.35, Y[i], 0] }); kit.put(l, { p: [-2.4, Y[i] + 0.05, 0.6] });
    const ad = kit.mesh(new BoxGeometry(0.8, 0.08, 1.0), PAL.sun);
    kit.hide(ad); kit.put(ad, { p: [3.2, Y[i], 0] });
    return { p, l, ad, color: CYCLE[i % CYCLE.length] };
  });
  const frozen = kit.label("base weights frozen", { h: 0.26, bg: PAL.frost });
  const adTag = kit.label("+ small adapters", { h: 0.26, bg: PAL.sun });
  const merged = kit.label("✓ merged: new skill", { h: 0.26, bg: PAL.mint });
  const top = Y[n - 1] + 0.62;
  kit.put(frozen, { p: [-0.35, top, 0.5] }); kit.put(adTag, { p: [1.9, top, 0.5] }); kit.put(merged, { p: [-0.35, top, 0.5] });
  kit.hide(frozen, adTag, merged);
  const pulses = [0, 1, 2].map(() => { const s = kit.mesh(new SphereGeometry(0.09, 12, 10), PAL.white); kit.hide(s); return s; });
  let phase = -1;
  return {
    P: 5,
    phase(k) {
      phase = k;
      plates.forEach(({ p, l, ad, color }, i) => {
        kit.to(p, { s: 1, a: 1, c: k === 2 || k === 3 ? PAL.frost : color, delay: k === 0 ? i * 0.15 : 0 });
        kit.to(l, { s: 1, a: 1, delay: k === 0 ? i * 0.15 : 0 });
        kit.to(ad, { p: k >= 4 ? [0.6, Y[i], 0] : [1.55, Y[i], 0], s: k >= 4 ? 0.001 : (k >= 3 ? 1 : 0.001), a: k === 3 ? 1 : 0, delay: k === 3 ? i * 0.12 : 0 });
      });
      kit.to(frozen, { s: k === 2 ? 1 : 0.001, a: k === 2 ? 1 : 0 });
      kit.to(adTag, { s: k === 3 ? 1 : 0.001, a: k === 3 ? 1 : 0 });
      kit.to(merged, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0, delay: k >= 4 ? 0.6 : 0 });
      if (kit.reduced) pulses.forEach((s) => kit.put(s, { a: 0, s: 0.001 }));
    },
    update(t) {
      if (phase < 1 || kit.reduced) return;
      const via = phase === 3;
      pulses.forEach((s, j) => {
        const u = ((t * 0.45 + j / 3) % 1), y = Y[0] + u * (Y[n - 1] - Y[0] + 0.3);
        s.position.set(via ? 1.55 : -0.35 + (j - 1) * 0.6, y + 0.12, via ? 0 : (j - 1) * 0.25);
        kit.alpha(s, 1); s.scale.setScalar(1);
      });
    },
  };
}

// ---------------------------------------------------------------- pipeline: requests through stages
function pipeline(kit, labels) {
  const n = labels.length, X = xs(n, Math.min(6, n * 1.3)), P = X.map((x, i) => new Vector3(x, i % 2 ? 0.35 : -0.35, 0));
  const fail = Math.max(1, n - 2), via = Math.max(0, fail - 1);
  const nodes = labels.map((w, i) => {
    const b = kit.mesh(new BoxGeometry(0.62, 0.5, 0.5), CYCLE[(i + 1) % CYCLE.length]);
    const l = kit.label(w, { h: 0.24 });
    kit.hide(b, l);
    kit.put(b, { p: [P[i].x, P[i].y, 0] }); kit.put(l, { p: [P[i].x, P[i].y + (i % 2 ? 0.52 : -0.52), 0.3] });
    return { b, l, color: CYCLE[(i + 1) % CYCLE.length] };
  });
  const link = (a, b, color, lift = 0) => {
    const curve = new QuadraticBezierCurve3(a, new Vector3((a.x + b.x) / 2, (a.y + b.y) / 2 + lift, -0.1), b);
    const m = kit.mesh(new TubeGeometry(curve, 24, 0.03, 6, false), color);
    kit.hide(m);
    return { m, curve };
  };
  const links = P.slice(1).map((p, i) => link(P[i], p, PAL.gray));
  const detour = link(P[via], P[n - 1], PAL.mint, 1.6);
  const blocked = kit.label("too many: wait!", { h: 0.24, bg: PAL.coral, fg: PAL.white });
  const down = kit.label("down!", { h: 0.24, bg: PAL.coral, fg: PAL.white });
  const ok = kit.label("✓ every request served", { h: 0.28, bg: PAL.mint });
  kit.put(blocked, { p: [P[1].x, P[1].y + 0.95, 0.3] }); kit.put(down, { p: [P[fail].x, P[fail].y - 0.9, 0.3] }); kit.put(ok, { p: [0, 1.6, 0.3] });
  kit.hide(blocked, down, ok);
  const pk = Array.from({ length: 9 }, () => { const s = kit.mesh(new SphereGeometry(0.08, 12, 10), PAL.white); kit.hide(s); return s; });
  let phase = -1;
  const route = (useDetour) => (useDetour ? [...links.slice(0, via), detour] : links);
  return {
    P: 5,
    phase(k) {
      phase = k;
      nodes.forEach(({ b, l, color }, i) => {
        const broken = k === 3 && i === fail;
        kit.to(b, { s: 1, a: broken ? 0.45 : 1, c: broken ? PAL.coral : color, delay: k === 0 ? i * 0.15 : 0 });
        kit.to(l, { s: 1, a: 1, delay: k === 0 ? i * 0.15 : 0 });
      });
      links.forEach(({ m }, i) => kit.to(m, { s: 1, a: k === 3 && (i === fail - 1 || i === fail) ? 0.15 : 0.9, delay: k === 0 ? 0.3 + i * 0.15 : 0 }));
      kit.to(detour.m, { s: 1, a: k === 3 ? 1 : 0 });
      kit.to(blocked, { s: k === 2 ? 1 : 0.001, a: k === 2 ? 1 : 0 });
      kit.to(down, { s: k === 3 ? 1 : 0.001, a: k === 3 ? 1 : 0 });
      kit.to(ok, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0 });
      if (kit.reduced) pk.forEach((s, j) => {
        const r = route(k === 3), seg = r[Math.min(r.length - 1, j % r.length)];
        const p = seg.curve.getPoint(0.5);
        kit.put(s, { p: [p.x, p.y, p.z], s: k >= 1 && j < r.length ? 1 : 0.001, a: k >= 1 && j < r.length ? 1 : 0 });
      });
    },
    update(t) {
      if (phase < 1 || kit.reduced) return;
      const r = route(phase === 3), len = r.length, rate = phase === 2 ? 0.75 : 0.42;
      pk.forEach((s, j) => {
        const u = ((t * rate + j / pk.length) % 1) * len, seg = Math.min(len - 1, Math.floor(u)), f = u - seg;
        const reject = phase === 2 && j % 3 === 0 && seg >= 1;
        if (reject) {  // bounced at stage 1: shrink back, coral
          const back = r[0].curve.getPoint(1 - Math.min(1, (u - 1) * 0.8));
          s.position.copy(back); s.material.color.setHex(PAL.coral); kit.alpha(s, Math.max(0, 1 - (u - 1)));
        } else {
          s.position.copy(r[seg].curve.getPoint(f)); s.material.color.setHex(phase >= 4 ? PAL.mint : PAL.white); kit.alpha(s, 1);
        }
        s.scale.setScalar(1);
      });
      if (phase === 3) nodes[fail].b.position.x = P[fail].x + Math.sin(t * 40) * 0.02;
    },
  };
}

// ---------------------------------------------------------------- sampling: probabilities, temperature, top-p
function sampling(kit, labels) {
  const n = labels.length, X = xs(n, Math.min(5.8, n * 0.95)), base = -1.2;
  const logits = labels.map((w, i) => 2.6 - i * 0.7 + ((hash(w) % 100) / 100) * 0.25);
  const bars = labels.map((w, i) => {
    const b = kit.mesh(new BoxGeometry(0.56, 1, 0.4), CYCLE[i % CYCLE.length]);
    b.geometry.translate(0, 0.5, 0);
    const l = kit.label(w, { h: 0.26 });
    const p = kit.label("0%", { h: 0.22, bg: PAL.ink, fg: PAL.white, border: PAL.sun });
    kit.put(b, { p: [X[i], base, 0], s: [1, 0.001, 1], a: 0 });
    kit.put(l, { p: [X[i], base - 0.32, 0.3] }); kit.put(p, { p: [X[i], base + 0.2, 0.3] });
    kit.hide(l, p);
    return { b, l, p };
  });
  const tTag = kit.label("temperature 1.0", { h: 0.28, bg: PAL.ink, fg: PAL.sun, border: PAL.sun });
  kit.put(tTag, { p: [0, 2.05, 0.3] }); kit.hide(tTag);
  const ball = kit.mesh(new SphereGeometry(0.16, 18, 14), PAL.white);
  kit.hide(ball);
  const nextTag = kit.label("next →", { h: 0.3, bg: PAL.sun });
  kit.put(nextTag, { p: [0, 1.5, 0.4] }); kit.hide(nextTag);
  const nucleus = (probs, P) => { let c = 0; return probs.map((p) => { const keep = c < P; c += p; return keep; }); };
  const pickIdx = (keep) => { const ks = keep.map((k, i) => (k ? i : -1)).filter((i) => i >= 0); return ks[hash(labels.join("")) % Math.min(2, ks.length)]; };
  let phase = -1, chosen = 0;
  return {
    P: 5,
    phase(k) {
      phase = k;
      const T = k === 1 ? 0.3 : k === 2 ? 1.6 : 1.0;
      const probs = softmax(logits, T);
      const keep = k >= 3 ? nucleus(probs, 0.9) : probs.map(() => true);
      const ps = k >= 3 ? (() => { const s = probs.reduce((a, p, i) => a + (keep[i] ? p : 0), 0); return probs.map((p, i) => (keep[i] ? p / s : 0)); })() : probs;
      chosen = pickIdx(keep);
      bars.forEach(({ b, l, p }, i) => {
        const hgt = Math.max(0.02, ps[i] * 3.0), lit = k >= 4 && i === chosen;
        kit.to(b, { s: [lit ? 1.15 : 1, hgt, 1], a: keep[i] ? 1 : 0.18, c: lit ? PAL.sun : CYCLE[i % CYCLE.length], delay: k === 0 ? i * 0.1 : 0 });
        kit.to(l, { s: 1, a: keep[i] ? 1 : 0.35, delay: k === 0 ? i * 0.1 : 0 });
        kit.retext(p, pct(ps[i]));
        kit.to(p, { p: [X[i], base + hgt + 0.2, 0.3], s: keep[i] ? 1 : 0.001, a: keep[i] ? 1 : 0 });
      });
      kit.retext(tTag, k >= 3 ? "top-p 0.9: keep the likely few" : `temperature ${T.toFixed(1)}`);
      kit.to(tTag, { s: k >= 4 ? 0.001 : 1, a: k >= 4 ? 0 : 1 });
      kit.retext(nextTag, `next token → ${labels[chosen]}`);
      kit.to(nextTag, { s: k >= 4 ? 1 : 0.001, a: k >= 4 ? 1 : 0, delay: k >= 4 ? 1.2 : 0 });
      const hgt = Math.max(0.02, ps[chosen] * 3.0);
      if (k >= 4) {
        kit.put(ball, { p: [X[chosen], 2.4, 0], s: 1, a: 1 });
        kit.to(ball, { p: [X[chosen], base + hgt + 0.16, 0] });
      } else kit.to(ball, { s: 0.001, a: 0 });
    },
    update() {},
  };
}

export const SCENES = { attention, vectors, chunks, agent_loop: agentLoop, layers, pipeline, sampling };
