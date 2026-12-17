"use client";
// Interview Arena: one graded attempt; the model answer unlocks only after the reader locks in theirs.
import { useEffect, useRef, useState } from "react";
import { api, countWords } from "@/lib/api";
import type { StoredResponse } from "@/lib/types";
import { useEd } from "./context";

export function Interview() {
  const { P, prog, update, markDone, setPoints, ready } = useEd();
  const iv = P.edition.interview;
  const [text, setText] = useState("");
  const [res, setRes] = useState<StoredResponse | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [placeholder, setPlaceholder] = useState("Answer like you're in the interview. Bullet points are fine.");
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (ready && prog.res.interview) { setText(prog.ivAnswer || ""); setRes(prog.res.interview); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);
  if (!iv) return null;

  async function lockIn(ev: React.FormEvent) {
    ev.preventDefault();
    if (countWords(text) < 15) {
      box.current?.focus();
      setPlaceholder("Write at least 15 words first — then the model answer unlocks!");
      if (text) setNote("Write at least 15 words first 🙂");
      return;
    }
    setBusy(true);
    setNote("⏳ Grading your answer…");
    try {
      const r = await api<StoredResponse>("/api/response", { date: P.edition.date, key: "interview", answer: { text } });
      update((p) => ({ ...p, ivAnswer: text, res: { ...p.res, interview: r } }));
      markDone("interview"); setPoints("interview", r.score || 0); setRes(r); setNote(null);
    } catch (e) { setNote(`😕 ${(e as Error).message}`); setBusy(false); }
  }

  const g = res?.feedback || {};
  const stars: number = g.stars || 0;
  let saved: string | null = note;
  if (res && !note) {
    saved = res.graded_by === "rules" ? "Rough score: the grader was busy. Compare with the model answer below." : null;
    if (stars < 3) saved = "This topic comes back in a few days for another try. 💪";
  }
  const locked = !res;
  const model = res?.model_answer;

  return (
    <section className="card c-interview span-7" id="interview" data-section="interview">
      <span className="label">🎤 Interview Arena</span>
      <div className="iv-meta"><span className="chip">{iv.topic}</span><span className={`chip diff-${iv.difficulty}`}>{iv.difficulty}</span></div>
      <h2 className="question">{iv.question}</h2>
      <details className="hint"><summary>🫣 Need a hint?</summary><p>{iv.hint}</p></details>
      <form id="iv-form" onSubmit={lockIn}>
        <label htmlFor="iv-answer" className="sr">Your answer</label>
        <textarea id="iv-answer" ref={box} rows={6} placeholder={placeholder} value={text} readOnly={!locked}
          onChange={(e) => setText(e.target.value)} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={busy || !locked}>🔒 Lock in my answer</button>
          <span className="counter" id="iv-count">{countWords(text)} words</span>
        </div>
      </form>
      {res ? (
        <div className="iv-result" id="iv-result">
          <div className="grade">
            <div className="stars" id="iv-stars" aria-label="score">
              {Array.from({ length: 5 }, (_, i) => <span key={i} className={i < stars ? "" : "off"}>⭐</span>)} <b>{stars}/5</b>
            </div>
          </div>
          <div className="missed" id="iv-missed-box" hidden={!(g.missed || []).length}>
            <b>You missed:</b><ul id="iv-missed">{(g.missed || []).map((m: string, i: number) => <li key={i}>{m}</li>)}</ul>
          </div>
          <p className="nice" id="iv-nice">{g.nice ? `✨ ${g.nice}` : ""}</p>
        </div>
      ) : null}
      {saved ? <p className="sample-note iv-saved" id="iv-saved">{saved}</p> : null}
      <div className="model-answer" id="iv-model" data-locked={locked ? "true" : "false"}>
        <h3>🏅 Model answer <span className="lock" aria-hidden="true">🔒</span></h3>
        <ol id="iv-model-list">
          {model
            ? model.map((p, i) => <li key={i}>{p}</li>)
            : Array.from({ length: iv.model_answer_count }, (_, i) => <li key={i}>Locked until you lock in your own answer. No peeking!</li>)}
        </ol>
        <p className="locked-msg">Unlocks after you lock in your answer.</p>
      </div>
    </section>
  );
}
