"use client";
import { useState } from "react";
import { api, countWords } from "@/lib/api";
import type { AnswerReply, Stored, VocabularyCard } from "@/lib/types";
import { WORD_ART } from "./art";
import { Help, Highlight, SpeakButton } from "./common";
import { useDay } from "./context";

const RESULT: Record<string, string> = { correct: "🌟 Well done!", close: "👍 Almost there!", missed: "💡 Let's try again" };

export function Vocabulary({ card, span }: { card: VocabularyCard; span: number }) {
  const { applied } = useDay();
  const w = card.content, max = card.parts.sentence;
  const saved = card.answers.sentence as Stored | undefined;
  const [text, setText] = useState<string>(saved?.answer.text || "");
  const [res, setRes] = useState<(Stored & { best?: number }) | null>(saved || null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    const txt = text.trim();
    if (countWords(txt) < 3) { setNote("✏️ Write a full sentence first."); return; }
    const stem = w.word.slice(0, Math.max(4, w.word.length - 3)).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (!new RegExp(`\\b${stem}`, "i").test(txt)) { setNote(`💡 Use the word “${w.word}” in your sentence.`); return; }
    setBusy(true);
    setNote("⏳ Checking your sentence…");
    try {
      const r = await api<AnswerReply>("/api/answer", { id: card.id, part: "sentence", answer: { text: txt } });
      setRes(r); setNote(null);
      applied(card.key, "sentence", r);
    } catch (e) { setNote(`😕 ${(e as Error).message}`); }
    finally { setBusy(false); }
  }

  return (
    <section className={`card c-word span-${span}`} id="vocabulary">
      <span className="label">🔤 Word of the day</span>
      <div className="word-head">
        <div>
          <h2 className="word">{w.word}</h2>
          <p className="pron"><span className="pos">{w.part_of_speech}</span> <span className="ipa">{w.ipa}</span> · <span className="say">{w.say_it}</span></p>
          <div className="speak-row">
            <SpeakButton clip="word" className="btn btn-speak">🔊 Say it</SpeakButton>
            <SpeakButton clip="wordSlow" className="btn btn-ghost btn-speak">🐢 Slowly</SpeakButton>
          </div>
        </div>
        <div className="word-art art-sparkle" aria-hidden="true" dangerouslySetInnerHTML={{ __html: WORD_ART.sparkle }} />
      </div>
      <p className="meaning">{w.meaning}</p>
      <ul className="examples">
        {w.examples.map((ex, i) => (
          <li key={i}>
            <SpeakButton clip={`ex${i}`} className="mini-speak btn-speak" label="Read example aloud">🔊</SpeakButton>
            <span><Highlight text={ex} word={w.word} /></span>
          </li>
        ))}
      </ul>
      <Help card={card}>
        {card.help ? <>
          <p><b>{card.help.meaning}</b></p>
          <p>{card.help.hint}</p>
          <ul>{card.help.examples.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </> : null}
      </Help>
      <div className="chips">
        {w.synonyms.map((s) => <span key={`s${s}`} className="chip chip-syn">≈ {s}</span>)}
        {w.opposites.map((o) => <span key={`o${o}`} className="chip chip-opp">≠ {o}</span>)}
      </div>
      <form className="sentence-box" onSubmit={submit}>
        <label htmlFor="sentence">✏️ <b>Your turn:</b> {w.sentence_prompt}</label>
        <textarea id="sentence" rows={3} maxLength={400} placeholder="Type your sentence here…" required value={text} onChange={(e) => setText(e.target.value)} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={busy}>Check my sentence</button>
          <span className="counter">{countWords(text)} words</span>
        </div>
        {note || res ? (
          <div className="feedback" role="status">
            {note ? <b>{note}</b> : res ? <>
              <b>{RESULT[res.result || ""] || "👍"}</b> <span className="pts">{res.score}/{max}</span><p>{res.feedback?.feedback || ""}</p>
              {res.feedback?.better ? <p className="better">✍️ <i>Better:</i> {res.feedback.better}</p> : null}
              {res.best !== undefined && res.best > res.score ? <p>Your best stays {res.best}/{max}.</p> : null}
              {res.grader === "rules" ? <p className="sample-note">Quick check only: the grader was busy. Press the button again later for real feedback.</p> : null}
            </> : null}
          </div>
        ) : null}
      </form>
    </section>
  );
}
