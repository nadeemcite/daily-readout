"use client";
// Tech Word: KV-cache animation, or a step-through with an optional three.js scene (loaded near the screen).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { reducedMotion } from "@/lib/api";
import type { TechCard } from "@/lib/types";
import { Help, SpeakButton } from "./common";
import { Quiz } from "./Puzzles";

/** Reserve the height of the tallest caption so the card never grows/shrinks mid-animation. */
function useFitCaption(ref: React.RefObject<HTMLParagraphElement | null>, htmls: string[]) {
  const key = htmls.join("\u0001");
  const fit = useCallback(() => {
    const cap = ref.current;
    if (!cap || !cap.parentNode) return;
    const probe = cap.cloneNode(false) as HTMLElement;
    probe.removeAttribute("id");
    probe.style.cssText = `position:absolute;visibility:hidden;width:${cap.clientWidth}px;min-height:0;margin:0`;
    cap.parentNode.appendChild(probe);
    let h = 0;
    for (const html of key.split("\u0001")) { probe.innerHTML = html; h = Math.max(h, probe.getBoundingClientRect().height); }
    probe.remove();
    cap.style.minHeight = `${Math.ceil(h)}px`;
  }, [ref, key]);
  useLayoutEffect(() => {
    fit();
    let t = 0;
    const onResize = () => { clearTimeout(t); t = window.setTimeout(fit, 150); };
    addEventListener("resize", onResize);
    document.fonts?.ready.then(fit);
    return () => { removeEventListener("resize", onResize); clearTimeout(t); };
  }, [fit]);
}

/** Autoplay once when 60% visible (unless reduced motion). */
function useAutoplay(ref: React.RefObject<HTMLElement | null>, play: () => void) {
  const cb = useRef(play);
  cb.current = play;
  useEffect(() => {
    const el = ref.current;
    if (!el || reducedMotion()) return;
    const io = new IntersectionObserver((es) => { if (es[0].isIntersecting) { cb.current(); io.disconnect(); } }, { threshold: 0.6 });
    io.observe(el);
    return () => io.disconnect();
  }, [ref]);
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));

function KvCache({ toks }: { toks: string[] }) {
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [finished, setFinished] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const cap = useRef<HTMLParagraphElement>(null);
  const capDone = (n: number, c: number) => `Done! Without a cache: <b>${n}</b> K/V computations. With it: <b>${c}</b>. That's the speed-up. 🚀`;
  const capStep = (i: number) => i === 1
    ? `Token 1 “${esc(toks[0])}”: compute its key &amp; value, save them in the cache.`
    : `Token ${i} “${esc(toks[i - 1])}”: compute only <b>its own</b> k,v, reuse ${i - 1} from the cache, then attend over all ${i}.`;
  const all = ["Press play ▶", capDone((toks.length * (toks.length + 1)) / 2, toks.length), ...toks.map((_, i) => capStep(i + 1))];
  useFitCaption(cap, all);
  const naive = (step * (step + 1)) / 2, cached = step;

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      setStep((s) => {
        if (s >= toks.length) { setPlaying(false); setFinished(true); return s; }
        return s + 1;
      });
    }, 2600);
    return () => clearInterval(t);
  }, [playing, toks.length]);

  const play = () => {
    if (playing) { setPlaying(false); return; }
    if (finished || step >= toks.length) { setStep(1); setFinished(false); } else setStep((s) => s + 1);
    setPlaying(true);
  };
  useAutoplay(stage, () => { if (step === 0) play(); });
  const reset = () => { setPlaying(false); setFinished(false); setStep(0); };
  const caption = finished ? capDone(naive, cached) : step === 0 ? "Press play ▶" : capStep(step);

  return (
    <div className="kv-stage" id="kv" ref={stage} aria-label="Animation: how a KV cache grows token by token">
      <div className="kv-row kv-tokens" id="kv-tokens">
        {toks.slice(0, step).map((t, i) => <span key={i} className={`tok${i === step - 1 ? " now" : ""}`}>{t}</span>)}
      </div>
      <div className="kv-cache">
        <div className="kv-label">K</div>
        <div className="kv-row" id="kv-k">{toks.slice(0, step).map((_, i) => <span key={i} className={`cell-k ${i === step - 1 ? "fresh" : "reused"}`}>k{i + 1}</span>)}</div>
        <div className="kv-label">V</div>
        <div className="kv-row" id="kv-v">{toks.slice(0, step).map((_, i) => <span key={i} className={`cell-v ${i === step - 1 ? "fresh" : "reused"}`}>v{i + 1}</span>)}</div>
      </div>
      <p className="kv-caption" id="kv-caption" ref={cap} dangerouslySetInnerHTML={{ __html: caption }} />
      <div className="kv-meter"><span>Work without cache <b id="kv-naive">{naive}</b></span><span>with cache <b id="kv-cached">{cached}</b></span></div>
      <div className="kv-controls">
        <button type="button" className="btn btn-small" id="kv-play" onClick={play}>{playing ? "⏸ Pause" : finished ? "▶ Replay" : "▶ Play"}</button>
        <button type="button" className="btn btn-small btn-ghost" id="kv-reset" onClick={reset}>↺ Restart</button>
      </div>
    </div>
  );
}

interface SceneCtl { goto: (i: number, n: number) => void }

function Steps({ scene, steps, labels, term }: { scene: string; steps: { label: string; caption: string }[]; labels: string[]; term: string }) {
  const [i, setI] = useState(-1);
  const [playing, setPlaying] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const cap = useRef<HTMLParagraphElement>(null);
  const ctl = useRef<SceneCtl | null>(null);
  const [scene3d, setScene3d] = useState(scene !== "steps");
  const capFor = (k: number) => `<b>${k + 1}. ${esc(steps[k].label)}</b> ${esc(steps[k].caption)}`;
  useFitCaption(cap, ["Press play ▶", ...steps.map((_, k) => capFor(k))]);

  // three.js scene, imported only when the card comes near the screen. If WebGL or the import fails,
  // the box is removed and the plain step-through still works on its own.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const near = new IntersectionObserver((es) => {
      if (!es[0].isIntersecting) return;
      near.disconnect();
      import("@/tech3d/main.js")
        .then((m) => m.mount(el, { scene, labels, steps: steps.length, reduced: reducedMotion() }))
        .then((c: SceneCtl) => { ctl.current = c; c.goto(-1, steps.length); })
        .catch(() => setScene3d(false));
    }, { rootMargin: "300px" });
    near.observe(el);
    return () => near.disconnect();
  }, [scene, labels, steps.length]);

  useEffect(() => { ctl.current?.goto(i, steps.length); }, [i, steps.length]);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setI((k) => {
      if (k >= steps.length - 1) { setPlaying(false); return k; }
      return k + 1;
    }), 5000); // ~5 s a step
    return () => clearInterval(t);
  }, [playing, steps.length]);

  const play = () => {
    if (playing) { setPlaying(false); return; }
    setI((k) => (k >= steps.length - 1 ? 0 : k + 1));
    setPlaying(true);
  };
  useAutoplay(stage, () => { if (i < 0) play(); });
  const atEnd = i >= steps.length - 1;

  return (
    <div className="kv-stage steps-stage" id="steps" ref={stage} aria-label={`Animation: ${term} step by step`}>
      {scene3d ? (
        <div className="scene3d" id="scene3d" ref={box} data-scene={scene}>
          <span className="scene3d-hint" aria-hidden="true">↔ drag to turn</span>
        </div>
      ) : null}
      <ol className="steps-row" id="steps-row">
        {steps.map((s, k) => (
          <li key={k} className={`step-chip${k === i ? " now" : ""}${k < i ? " seen" : ""}`} data-i={k}
            onClick={() => { setPlaying(false); setI(k); }}><b>{k + 1}</b> {s.label}</li>
        ))}
      </ol>
      <p className="kv-caption" id="steps-caption" ref={cap} dangerouslySetInnerHTML={{ __html: i < 0 ? "Press play ▶" : capFor(i) }} />
      <div className="kv-controls">
        <button type="button" className="btn btn-small" id="steps-play" onClick={play}>{playing ? "⏸ Pause" : atEnd ? "▶ Replay" : "▶ Play"}</button>
        <button type="button" className="btn btn-small btn-ghost" id="steps-reset" onClick={() => { setPlaying(false); setI(-1); }}>↺ Restart</button>
      </div>
    </div>
  );
}

export function Tech({ card }: { card: TechCard }) {
  const t = card.content;
  return (
    <section className="card c-tech span-12" id="tech_word">
      <span className="label">🤖 Tech word</span>
      <div className="tech-grid">
        <div>
          <h2 className="term">{t.term}</h2>
          <p className="expansion">{t.expansion}</p>
          <div className="speak-row">
            <SpeakButton clip="techTerm" className="btn btn-speak">🔊 Say it</SpeakButton>
            <SpeakButton clip="techLine" className="btn btn-ghost btn-speak">🔊 What it is</SpeakButton>
          </div>
          <p className="one-liner">{t.one_liner}</p>
          <p className="analogy">💡 {t.analogy}</p>
          <Help card={card}>{card.help ? <><p>{card.help.meaning}</p><p>{card.help.analogy}</p></> : null}</Help>
          <blockquote className="interview-line"><span>In a sentence</span>{t.in_a_sentence}</blockquote>
        </div>
        {t.animation === "kv_cache"
          ? <KvCache toks={t.labels} />
          : <Steps scene={t.animation} steps={t.steps} labels={t.labels} term={t.term} />}
      </div>
      <div className="quiz-box"><h3>Quick check</h3><Quiz card={card} qs={t.quiz} /></div>
    </section>
  );
}
