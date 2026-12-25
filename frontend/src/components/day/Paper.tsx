"use client";
import type { PaperCard } from "@/lib/types";
import { Help, SpeakButton } from "./common";

export function Paper({ card }: { card: PaperCard }) {
  const p = card.content;
  return (
    <section className="card c-flash span-12" id="research_paper">
      <span className="label">📜 Research paper</span>
      <span className="sticker sticker-series">#{p.no} of 100</span>
      <h2><a href={p.link} target="_blank" rel="noopener noreferrer">{p.paper}</a> <span className="year">{p.year}</span></h2>
      <div className="speak-row"><SpeakButton clip="paper" className="btn btn-small btn-ghost btn-speak">🔊 Listen</SpeakButton></div>
      <div className="paper-parts">
        <div><h3>The problem</h3><p>{p.problem}</p></div>
        <div><h3>The idea</h3><p>{p.idea}</p></div>
        <div><h3>Why it mattered</h3><p>{p.impact}</p></div>
      </div>
      <Help card={card}><p>{card.help?.gist}</p></Help>
      <p className="funfact"><b>Fun fact!</b> {p.fun_fact}</p>
    </section>
  );
}
