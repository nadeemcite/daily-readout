"use client";
import { useEffect, useRef, useState } from "react";
import { reducedMotion } from "@/lib/api";
import type { ComicCard } from "@/lib/types";
import { BACKDROP, PIXEL, PROP, ZARA } from "./art";
import { Help, Highlight } from "./common";

const SFX_STAR = "M60 2 l10 16 20 -10 -2 20 26 2 -18 14 18 16 -26 2 4 18 -22 -10 -10 18 -10 -18 -22 10 4 -18 -26 -2 18 -16 -18 -14 26 -2 -2 -20 20 10z";
const raw = (html: string | undefined) => ({ __html: html || "" }); // fixed SVG from art.ts only

export function Comic({ card }: { card: ComicCard }) {
  const c = card.content;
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
  return (
    <section className="card c-comic span-12" id="comic">
      <span className="label">😄 Comic</span>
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
                  <span className="sr">{l.who[0].toUpperCase() + l.who.slice(1)}: </span><Highlight text={l.text} word={c.word} />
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
      <Help card={card}><p>{card.help?.joke}</p></Help>
    </section>
  );
}
