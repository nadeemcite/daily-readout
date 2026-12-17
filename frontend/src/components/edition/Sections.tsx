"use client";
// Word Wall, Tumne poocha tha, Paper Flashback, Curiosity Inbox.
import { useEffect, useState } from "react";
import { api, countWords } from "@/lib/api";
import type { StoredResponse } from "@/lib/types";
import { WORD_ART } from "./art.generated";
import { DoneButton, Highlight, SpeakButton } from "./common";
import { useEd } from "./context";

const RESULT: Record<string, string> = { correct: "🌟 Shabaash!", close: "👍 Almost there!", missed: "💡 Let's try again" };

function WordArt({ motif }: { motif: string }) {
  const [boop, setBoop] = useState(0);
  return (
    <div className={`word-art art-${motif}${boop ? " boop" : ""}`} aria-hidden="true" key={boop}
      onClick={() => setBoop((b) => b + 1)} dangerouslySetInnerHTML={{ __html: WORD_ART[motif] || "" }} />
  );
}

export function WordWall() {
  const { P, prog, update, markDone, setPoints, ready } = useEd();
  const w = P.edition.word_wall;
  const [text, setText] = useState("");
  const [fb, setFb] = useState<React.ReactNode>(null);
  const [busy, setBusy] = useState(false);

  const show = (r: StoredResponse) => {
    const f = r.feedback || {};
    setFb(<>
      <b>{RESULT[r.result || ""] || "👍"}</b> <span className="pts">{r.score}/{r.max}</span><p>{f.feedback || ""}</p>
      {f.better ? <p className="better">✍️ <i>Better:</i> {f.better}</p> : null}
      {r.graded_by === "rules" ? <p className="sample-note">Quick rules check (the grader was busy).</p> : null}
    </>);
  };
  useEffect(() => {
    const r = prog.res.word;
    if (ready && r) { setText(r.answer?.text || ""); show(r); }
    // only when answers first load
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    const txt = text.trim();
    if (countWords(txt) < 3) { setFb(<b>✏️ Write a full sentence first.</b>); return; }
    const stem = w.word.slice(0, Math.max(4, w.word.length - 3)).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (!new RegExp(`\\b${stem}`, "i").test(txt)) { setFb(<b>💡 Use the word “{w.word}” in your sentence.</b>); return; }
    setBusy(true);
    setFb(<b>⏳ Checking your sentence…</b>);
    try {
      const r = await api<StoredResponse>("/api/response", { date: P.edition.date, key: "word", answer: { text: txt } });
      update((p) => ({ ...p, res: { ...p.res, word: r } }));
      show(r); markDone("word"); setPoints("word", r.score || 0);
    } catch (e) { setFb(<b>😕 {(e as Error).message}</b>); }
    finally { setBusy(false); }
  }

  return (
    <section className="card c-word span-7" id="word" data-section="word">
      <span className="label">🔤 Word Wall</span>
      {w.source === "lafzi"
        ? <span className="sticker sticker-due">{w.overdue_days ? `${w.overdue_days} days overdue!` : "From the word bank"}</span>
        : <span className="sticker">Brand new!</span>}
      <div className="word-head">
        <div>
          <h2 className="word">{w.word}</h2>
          <p className="pron"><span className="pos">{w.part_of_speech}</span> <span className="ipa">{w.ipa}</span> · <span className="say">{w.say_it}</span></p>
          <div className="speak-row">
            <SpeakButton clip="word" className="btn btn-speak">🔊 Say it</SpeakButton>
            <SpeakButton clip="wordSlow" className="btn btn-ghost btn-speak">🐢 Slowly</SpeakButton>
          </div>
        </div>
        <WordArt motif={w.illustration} />
      </div>
      <p className="meaning">{w.meaning}</p>
      <p className="hinglish"><span>Hinglish hint</span> {w.hinglish_hint}</p>
      <ul className="examples">
        {w.examples.map((ex, i) => (
          <li key={i}>
            <SpeakButton clip={`ex${i}`} className="mini-speak btn-speak" label="Read example aloud">🔊</SpeakButton>
            <span><Highlight text={ex} word={w.word} /></span>
          </li>
        ))}
      </ul>
      <div className="chips">
        {w.synonyms.map((s) => <span key={`s${s}`} className="chip chip-syn">≈ {s}</span>)}
        {w.opposites.map((o) => <span key={`o${o}`} className="chip chip-opp">≠ {o}</span>)}
      </div>
      <form className="sentence-box" id="sentence-form" onSubmit={submit}>
        <label htmlFor="sentence">✏️ <b>Your turn:</b> {w.sentence_prompt}</label>
        <textarea id="sentence" rows={3} placeholder="Type your sentence here…" required value={text} onChange={(e) => setText(e.target.value)} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={busy}>Check my sentence</button>
          <span className="counter" id="sentence-count">{countWords(text)} words</span>
        </div>
        <div className="feedback" id="sentence-feedback" hidden={!fb}>{fb}</div>
      </form>
    </section>
  );
}

export function Asked() {
  const { P } = useEd();
  const a = P.edition.asked;
  if (!a || a.placement !== "feature") return null;
  return (
    <section className="card c-asked span-12" id="asked" data-section="asked">
      <span className="label">🙋 Tumne poocha tha</span>
      <span className="sticker sticker-wish">A reader asked this!</span>
      <p className="asked-q">“{a.wish}”</p>
      <h2>{a.title}</h2>
      {a.paragraphs.map((p, i) => <p className="para" key={i}>{p}</p>)}
      {a.fun_fact ? <p className="funfact"><b>Fun fact!</b> {a.fun_fact}</p> : null}
      <DoneButton section="asked">🤓 Now I know</DoneButton>
    </section>
  );
}

export function Flashback() {
  const { P, mark } = useEd();
  const f = P.edition.flashback;
  return (
    <section className="card c-flash span-7" id="flashback" data-section="flashback">
      <span className="label">📜 Paper Flashback</span>
      <span className="sticker sticker-series">#{f.series_no} of 100</span>
      <h2><a href={f.link} target="_blank" rel="noopener noreferrer">{f.paper}</a> <span className="year">{f.year}</span></h2>
      <p className="authors">{f.authors}</p>
      <p className="para">{f.paragraph}</p>
      <p className="funfact"><b>Fun fact!</b> {f.fun_fact}</p>
      <div className="row">
        <a className="btn btn-ghost" href={f.link} target="_blank" rel="noopener noreferrer" onClick={() => mark("flashback")}>📄 Read the paper</a>
        <DoneButton section="flashback">✓ Read it</DoneButton>
      </div>
    </section>
  );
}

/** Curiosity Inbox: wishes shape future editions. Owner only (restructure decision). */
export function Wish() {
  const { P, me } = useEd();
  const [queued, setQueued] = useState(P.edition.curiosity.queued);
  const [text, setText] = useState("");
  const [prio, setPrio] = useState("normal");
  const [msg, setMsg] = useState<{ t: string; err?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!me?.features.wishes) return null;

  async function send(ev: React.FormEvent) {
    ev.preventDefault();
    const t = text.trim().replace(/\s+/g, " ");
    if (t.length < 3) { setMsg({ t: "✏️ Type a wish first (at least 3 letters)!", err: true }); return; }
    setBusy(true);
    try {
      const r = await fetch("/api/wish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: t, priority: prio }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) {
        setText(""); setQueued(j.queued);
        setMsg({ t: `📬 Wish saved! It joins the queue (${j.queued} waiting) and shows up in a future edition, never today's.` });
      } else setMsg({ t: `😕 ${j.error || "Could not save the wish."}`, err: true });
    } catch { setMsg({ t: "😕 Network problem: the wish was not saved. Try again in a bit.", err: true }); }
    finally { setBusy(false); }
  }

  return (
    <section className="card c-wish span-12" id="wish" data-section="wish">
      <span className="label">💡 Curiosity Inbox</span>
      <span className="sticker sticker-wish">{queued} wish{queued === 1 ? "" : "es"} in the queue</span>
      <div className="wish-wrap">
        <div className="wish-intro">
          <h2>Kuch naya jaanna hai?</h2>
          <p>Wondering about something? Tell us. A future edition will turn your wish into a word, a story or a puzzle.</p>
        </div>
        <form className="wish-form" id="wish-form" onSubmit={send}>
          <label className="sr-only" htmlFor="wish-text">Your wish</label>
          <textarea id="wish-text" rows={2} minLength={3} maxLength={280} required value={text} onChange={(e) => setText(e.target.value)}
            placeholder="e.g. How do volcanoes work? What is a black hole?" />
          <div className="row wish-row">
            <fieldset className="wish-prio">
              <legend className="sr-only">Priority</legend>
              <label><input type="radio" name="priority" value="normal" checked={prio === "normal"} onChange={() => setPrio("normal")} /> 🙂 Whenever</label>
              <label><input type="radio" name="priority" value="high" checked={prio === "high"} onChange={() => setPrio("high")} /> 🔥 Really want to know!</label>
            </fieldset>
            <button type="submit" className="btn btn-primary" id="wish-btn" disabled={busy}>✨ Send my wish</button>
          </div>
          {msg ? <p className={`wish-msg${msg.err ? " err" : ""}`} id="wish-msg" role="status">{msg.t}</p> : null}
        </form>
      </div>
      <p className="sample-note">Wishes are never used on the day you send them. One wish per edition, high priority first.</p>
    </section>
  );
}
