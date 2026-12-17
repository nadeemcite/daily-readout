"use client";
// Comic strip, Submit & Score (with confetti) and the page shell.
import { useEffect, useRef, useState } from "react";
import { api, reducedMotion } from "@/lib/api";
import type { Summary } from "@/lib/types";
import { BACKDROP, PIXEL, PROP, ZARA } from "./art.generated";
import { DoneButton, Highlight } from "./common";
import { useEd } from "./context";

const SFX_STAR = "M60 2 l10 16 20 -10 -2 20 26 2 -18 14 18 16 -26 2 4 18 -22 -10 -10 18 -10 -18 -22 10 4 -18 -26 -2 18 -16 -18 -14 26 -2 -2 -20 20 10z";
const raw = (html: string | undefined) => ({ __html: html || "" }); // fixed SVG from art.generated.ts only

export function Comic() {
  const { P } = useEd();
  const c = P.edition.comic;
  const word = P.edition.word_wall.word;
  const strip = useRef<HTMLDivElement>(null);
  const [anim, setAnim] = useState<"" | "anim" | "anim in">("");
  useEffect(() => {
    const el = strip.current;
    if (!el || reducedMotion() || !("IntersectionObserver" in window)) return;
    setAnim("anim");
    const io = new IntersectionObserver((es) => { if (es[0].isIntersecting) { setAnim("anim in"); io.disconnect(); } }, { threshold: 0.2 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  if (!c) return null;
  return (
    <section className="card c-comic span-12" id="comic" data-section="comic">
      <span className="label">💬 Comic Strip</span>
      <h2 className="comic-title">{c.title}</h2>
      <div className={`strip${anim ? ` ${anim}` : ""}`} ref={strip}>
        {c.panels.map((p, i) => (
          <figure key={i} className={`panel scene-${p.scene}`} style={{ "--i": i } as React.CSSProperties}>
            <span style={{ display: "contents" }} dangerouslySetInnerHTML={raw(BACKDROP[p.scene])} />
            {p.caption ? <figcaption className="cap">{p.caption}</figcaption> : null}
            {p.sfx ? <div className="sfx" aria-hidden="true"><svg viewBox="0 0 120 80"><path d={SFX_STAR} /></svg><span>{p.sfx}</span></div> : null}
            <div className="bubbles">
              {p.lines.map((l, k) => (
                <p key={k} className={`bubble from-${l.who}`}>
                  <span className="sr">{l.who[0].toUpperCase() + l.who.slice(1)}: </span><Highlight text={l.text} word={word} />
                </p>
              ))}
            </div>
            <div className="cast">
              {(["zara", "pixel"] as const).map((who) => {
                const act = p.actor === who;
                const actor = (
                  <div key={who} className={`actor actor-${who}${act ? ` act-${p.action}` : ""}`}>
                    <span style={{ display: "contents" }} dangerouslySetInnerHTML={raw((who === "zara" ? ZARA : PIXEL)[p.mood[who] || "happy"])} />
                    {act && p.action === "think" ? <i className="think-dots" aria-hidden="true"><b /><b /><b /></i> : null}
                  </div>
                );
                return who === "zara" ? [actor, p.prop ? <span key="prop" style={{ display: "contents" }} dangerouslySetInnerHTML={raw(PROP[p.prop])} /> : null] : actor;
              })}
            </div>
          </figure>
        ))}
      </div>
      <DoneButton section="comic">😂 Ha! Read it</DoneButton>
    </section>
  );
}

function confetti(cv: HTMLCanvasElement | null) {
  if (!cv || reducedMotion()) return;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = innerWidth * dpr; cv.height = innerHeight * dpr; ctx.scale(dpr, dpr);
  const colors = ["#ff6b6b", "#ffd23f", "#4cc9f0", "#7b5cff", "#2ec4b6", "#ff70a6", "#8ac926"];
  const ps = Array.from({ length: 160 }, () => ({
    x: innerWidth / 2, y: innerHeight * 0.65, vx: (Math.random() - 0.5) * 14, vy: -Math.random() * 16 - 6,
    s: Math.random() * 8 + 5, c: colors[(Math.random() * colors.length) | 0], a: Math.random() * 6, va: (Math.random() - 0.5) * 0.4,
  }));
  let frames = 0;
  (function loop() {
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    for (const p of ps) {
      p.vy += 0.42; p.x += p.vx; p.y += p.vy; p.a += p.va;
      ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.a); ctx.fillStyle = p.c; ctx.fillRect(-p.s / 2, -p.s / 4, p.s, p.s / 2); ctx.restore();
    }
    if (++frames < 200) requestAnimationFrame(loop); else ctx.clearRect(0, 0, innerWidth, innerHeight);
  })();
}

export function Done() {
  const { P, prog, update, checks, total, maxTotal, server, saveNote, setSaveNote, setStreak, streak } = useEd();
  const [busy, setBusy] = useState(false);

  const localSummary = (): Summary => {
    const pct = Math.round((100 * total) / (maxTotal || 1)), badges: string[] = [];
    if (prog.found.length === P.words.length) badges.push("🔎 Word Detective");
    const q = P.edition.puzzle.quiz.length;
    if (Object.keys(prog.quiz).length === q && Object.values(prog.quiz).every(Boolean)) badges.push("🧠 Quiz Whiz");
    if (pct >= 80) badges.push("🏆 Gold Star");
    return { score: total, max: maxTotal, pct, badges, streak: null, stored: false };
  };

  async function submit() {
    const missing = checks.filter((c) => !prog.done[c.key]).map((c) => c.label);
    if (missing.length && !prog.submitted && !confirm(`Still to do: ${missing.join(", ")}.\n\nSubmit anyway?`)) return;
    let sm: Summary;
    if (server) {
      setBusy(true);
      try { sm = (await api<{ summary: Summary }>("/api/submit", { date: P.edition.date })).summary; }
      catch (e) { setSaveNote(`⚠️ Not submitted: ${(e as Error).message}`); setBusy(false); return; }
      setBusy(false);
      if (sm.stored) setStreak({ current: sm.streak, best: sm.best_streak ?? sm.streak, yesterday: streak?.yesterday ?? null });
    } else sm = localSummary();
    const first = !prog.submitted;
    update((p) => ({ ...p, submitted: sm }));
    if (first) confetti(document.getElementById("confetti") as HTMLCanvasElement | null);
  }

  const sm = prog.submitted;
  return (
    <section className="card c-done span-5" id="done" data-section="done">
      <span className="label">✅ Submit &amp; Score</span>
      <h2>All done for today?</h2>
      <ul className="checklist" id="checklist">
        {checks.map((c) => <li key={c.key} data-check={c.key} className={prog.done[c.key] ? "ok" : undefined}>{c.label}</li>)}
      </ul>
      <div className="scoreboard"><span>Score so far</span><b id="score-now">{sm && sm.stored ? sm.score : total}</b><small>/ <span id="score-max">{maxTotal}</span></small></div>
      <button type="button" className="btn btn-big" id="submit-btn" disabled={busy} onClick={submit}>
        {busy ? "⏳ Scoring…" : sm ? "✅ Submitted — see you tomorrow!" : "📰 I'm done!"}
      </button>
      {sm ? (
        <div className="result" id="submit-result">
          <span>{sm.pct >= 80 ? "Zabardast! 🎉" : sm.pct >= 50 ? "Well done! 👏" : "Every bit counts! 🌱"}</span>
          <span className="big">{sm.score} / {sm.max}</span>
          <span>{sm.stored ? `🔥 ${sm.streak}-day streak${(sm.best_streak ?? 0) > (sm.streak ?? 0) ? ` (best ${sm.best_streak})` : ""}` : "Sample edition: not counted for streaks"}</span>
          {sm.words ? <span className="sr-note">📚 Words for review: {sm.words.correct} ✅ {sm.words.close} 🤏 {sm.words.missed} 🔁</span> : null}
          <div className="badges">{(sm.badges || []).map((b) => <span key={b} className="badge">{b}</span>)}</div>
        </div>
      ) : null}
      <p className="sample-note" id="save-note">{saveNote || "Your answers are saved as you go. Submit to count today's streak."}</p>
    </section>
  );
}

export function LoadWarn() {
  const { loadFailed } = useEd();
  if (!loadFailed) return null;
  return (
    <div className="load-warn" role="alert">
      ⚠️ Couldn&apos;t load your saved answers. <button type="button" onClick={() => location.reload()}>Reload</button> before answering, so nothing is lost.
    </div>
  );
}
