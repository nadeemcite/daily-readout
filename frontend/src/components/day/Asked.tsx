"use client";
// Curiosity Inbox: the answer to the reader's own question, and the box to ask the next one. Only they see either.
import { useState } from "react";
import { api } from "@/lib/api";
import type { Inbox } from "@/lib/types";
import { Help } from "./common";
import { useDay } from "./context";

export function YouAsked() {
  const { H } = useDay();
  const a = H.asked.answer;
  if (!a) return null;
  return (
    <section className="card c-asked span-12" id="you_asked">
      <span className="label">🙋 You asked</span>
      <p className="asked-q">“{a.question}”</p>
      {a.content ? (
        <>
          <h2>{a.content.title}</h2>
          {a.content.paragraphs.map((p, i) => <p className="para" key={i}>{p}</p>)}
          {a.content.fun_fact ? <p className="funfact"><b>Fun fact!</b> {a.content.fun_fact}</p> : null}
          {a.help ? <Help card={a}><p>{a.help.answer}</p></Help> : null}
        </>
      ) : <p>Sorry, we can&apos;t answer this one here. Try another question below.</p>}
    </section>
  );
}

export function AskBox() {
  const { H } = useDay();
  const [box, setBox] = useState<Inbox>(H.asked);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<{ t: string; err?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  async function post(body: { text: string } | { remove: number }, done: string | null) {
    setBusy(true); setMsg(null);
    try {
      setBox(await api<Inbox & { ok: true }>("/api/ask", body));
      if ("text" in body) setText("");
      if (done) setMsg({ t: done });
    } catch (e) { setMsg({ t: `😕 ${(e as Error).message}`, err: true }); }
    finally { setBusy(false); }
  }

  return (
    <section className="card c-wish span-12" id="ask">
      <span className="label">💡 Ask anything</span>
      <h2>What do you want to know?</h2>
      <p>Ask one thing, and the answer comes with the next edition. Only you can see it. One answer a day.</p>
      {box.left ? (
        <form onSubmit={(e) => { e.preventDefault(); void post({ text }, "📬 Got it! The answer comes with an edition soon."); }}>
          <label className="sr" htmlFor="ask-text">Your question</label>
          <textarea id="ask-text" rows={2} minLength={5} maxLength={280} required value={text} onChange={(e) => setText(e.target.value)}
            placeholder="How do volcanoes work? What is a black hole?" />
          <div className="row"><button type="submit" className="btn btn-primary" disabled={busy || text.trim().length < 5}>Ask</button></div>
        </form>
      ) : <p>Your list is full. You can ask again after the next answer.</p>}
      {msg ? <p className={`wish-msg${msg.err ? " err" : ""}`} role="status">{msg.t}</p> : null}
      {box.waiting.length ? (
        <ol className="ask-list" aria-label="Waiting questions">
          {box.waiting.map((q) => (
            <li key={q.id}><span>{q.text}</span>
              <button type="button" className="btn btn-small btn-ghost" disabled={busy} onClick={() => void post({ remove: q.id }, null)}>Remove</button></li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
