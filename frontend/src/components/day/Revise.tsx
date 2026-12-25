"use client";
// Word revision: old words come back after a few days. The reader sees the meaning and types the word.
import { useState } from "react";
import { api } from "@/lib/api";
import { LANGS } from "@/lib/langs";
import type { ReviseReply } from "@/lib/types";
import { useDay } from "./context";

const TITLE = { correct: "🌟 Yes!", close: "👍 So close!", missed: "💡 Not this time" };

export function Revise() {
  const { H, lang, setStreak } = useDay();
  const { cards, waiting, total } = H.revision;
  const [at, setAt] = useState(0);
  const [text, setText] = useState("");
  const [res, setRes] = useState<ReviseReply | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!total) return null;
  const c = cards[at];

  async function check(said: string) {
    setBusy(true); setErr(null);
    try {
      const r = await api<ReviseReply>("/api/revise", { id: c.id, text: said });
      setRes(r); setStreak(r.streak);
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  }
  const next = () => { setAt((n) => n + 1); setRes(null); setText(""); setErr(null); };

  return (
    <section className="card c-revise span-12" id="revise">
      <span className="label">🔁 Words to revise</span>
      {c ? (
        <>
          <p className="revise-n">Word {at + 1} of {cards.length}</p>
          <p className="meaning">{res ? res.meaning : c.meaning}</p>
          {!res && c.sentence ? <p className="revise-sentence">{c.sentence}</p> : null}
          {!res && c.help && lang && lang !== "none" ? (
            <details className="help"><summary>💬 {LANGS[lang].help}</summary><p lang={LANGS[lang].code}>{c.help}</p></details>
          ) : null}
          {res ? (
            <div className="feedback" role="status">
              <b>{TITLE[res.result]}</b> The word is <b className="revise-word">{res.word}</b>.
              {res.examples[0] ? <p>{res.examples[0]}</p> : null}
              <p className="small">It comes back {res.days === 1 ? "tomorrow" : `in ${res.days} days`}.</p>
              <button type="button" className="btn btn-primary" autoFocus onClick={next}>{at + 1 < cards.length ? "Next word" : "Finish"}</button>
            </div>
          ) : (
            <form className="revise-form" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void check(text); }}>
              <label htmlFor="revise-in">Which word is it? Starts with <b>{c.first.toUpperCase()}</b>, {c.letters} letters.</label>
              <div className="row">
                <input id="revise-in" type="text" autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} maxLength={60}
                  value={text} onChange={(e) => setText(e.target.value)} />
                <button className="btn btn-primary" type="submit" disabled={busy || !text.trim()}>Check</button>
                <button className="btn btn-ghost" type="button" disabled={busy} onClick={() => void check("")}>Show me</button>
              </div>
            </form>
          )}
          {err ? <p className="wish-msg err" role="alert">😕 {err}</p> : null}
        </>
      ) : (
        <p>{at || waiting ? "✅ Done for today." : "Nothing to revise today."}{" "}
          {waiting ? `${waiting} more ${waiting === 1 ? "word is" : "words are"} waiting for tomorrow. ` : ""}
          You have {total} {total === 1 ? "word" : "words"} in your list.</p>
      )}
    </section>
  );
}
