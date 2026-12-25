"use client";
// One marked answer; the model answer comes back from the server only with it.
import { useState } from "react";
import { api, countWords } from "@/lib/api";
import type { AnswerReply, InterviewCard, Stored } from "@/lib/types";
import { Help, SpeakButton } from "./common";
import { useDay } from "./context";

const MIN = 15;

export function Interview({ card }: { card: InterviewCard }) {
  const { applied } = useDay();
  const iv = card.content;
  const res = card.answers.answer as Stored | undefined;
  const [text, setText] = useState<string>(res?.answer.text || "");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const rough = res?.grader === "rules";

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    if (countWords(text) < MIN) { setNote(`✏️ Write at least ${MIN} words first.`); return; }
    setBusy(true);
    setNote("⏳ Reading your answer…");
    try {
      applied(card.key, "answer", await api<AnswerReply>("/api/answer", { id: card.id, part: "answer", answer: { text } }));
      setNote(null);
    } catch (e) { setNote(`😕 ${(e as Error).message}`); }
    finally { setBusy(false); }
  }

  const g = res?.feedback;
  return (
    <section className="card c-interview span-12" id="interview">
      <span className="label">🎤 Interview question</span>
      <div className="iv-meta"><span className="chip">{iv.topic}</span> <span className={`chip diff-${iv.difficulty}`}>{iv.difficulty}</span></div>
      <h2 className="question">{iv.question}</h2>
      <div className="speak-row"><SpeakButton clip="ivQuestion" className="btn btn-small btn-ghost btn-speak">🔊 Hear it</SpeakButton></div>
      <details className="hint"><summary>Need a hint?</summary><p>{iv.hint}</p></details>
      <Help card={card}>{card.help ? <><p>{card.help.question}</p><p>💡 {card.help.hint}</p></> : null}</Help>
      <form onSubmit={submit}>
        <label htmlFor="iv-answer" className="sr">Your answer</label>
        <textarea id="iv-answer" rows={6} maxLength={3000} placeholder="Answer as if you were in the interview. Bullet points are fine."
          value={text} readOnly={!!res} onChange={(e) => setText(e.target.value)} />
        <div className="row">
          {!res || rough ? <button className="btn btn-primary" type="submit" disabled={busy}>{rough ? "Mark it again" : "Submit my answer"}</button> : null}
          <span className="counter">{countWords(text)} words</span>
          {!res ? <span className="small">One try. The model answer opens after it.</span> : null}
        </div>
      </form>
      {note ? <p className="sample-note" role="status">{note}</p> : null}
      {res && g ? (
        <>
          <div className="iv-result" role="status">
            <div className="stars" aria-label={`${g.stars} of 5 stars`}>
              {Array.from({ length: 5 }, (_, i) => <span key={i} className={i < g.stars ? "" : "off"}>⭐</span>)} <b>{res.score}/{card.parts.answer}</b>
            </div>
            <p className="nice">{g.nice}</p>
            {g.missed.length ? <div className="missed"><b>What was missing:</b><ul>{g.missed.map((m: string, i: number) => <li key={i}>{m}</li>)}</ul></div> : null}
          </div>
          <div className="model-answer" data-locked="false">
            <h3>🏅 A strong answer</h3>
            <ol>{g.model_answer.map((p: string, i: number) => <li key={i}>{p}</li>)}</ol>
          </div>
        </>
      ) : null}
    </section>
  );
}
