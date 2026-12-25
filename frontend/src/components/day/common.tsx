"use client";
import { Fragment } from "react";
import { LANGS } from "@/lib/langs";
import { useDay, useVoice } from "./context";

/** Same key as backend readout.speech.bare: edge punctuation off, lower case. */
export const bare = (w: string) => w.replace(/^[^\p{L}\p{N}_]+|[^\p{L}\p{N}_]+$/gu, "").toLowerCase();

const escRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Wrap whole-word, case-insensitive occurrences of `word` in <mark> (backend render.highlight). */
export function Highlight({ text, word }: { text: string; word: string }) {
  if (!word) return <>{text}</>;
  const parts = text.split(new RegExp(`\\b(${escRe(word)})\\b`, "i"));
  return (
    <>
      {parts.map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : <Fragment key={i}>{p}</Fragment>))}
    </>
  );
}

/** A Phonon speak button. `clip` is the clip key; tapping again while it plays stops it. */
export function SpeakButton({ clip, className, label, children, as }: {
  clip: string; className: string; label?: string; children: React.ReactNode; as?: string;
}) {
  const { voice } = useDay();
  const v = useVoice();
  const id = as || clip;
  const cls = [className, v.speaking === id ? "speaking" : "", v.loading === id ? "loading" : ""].filter(Boolean).join(" ");
  return (
    <button type="button" className={cls} aria-label={label} onClick={() => voice.toggle(clip, id)}
      title={v.failed === id ? "Audio isn't available right now. Try again in a bit." : undefined}>
      {children}
    </button>
  );
}

/** Help in the reader's own language, closed until they ask for it. Nothing while they read in English only. */
export function Help({ card, children }: { card: { help: unknown }; children: React.ReactNode }) {
  const { lang, waiting } = useDay();
  if (!lang || lang === "none") return null;
  const l = LANGS[lang];
  if (!card.help) return waiting ? <p className="help-wait" role="status">⏳ Help in {l.name} is being written. It appears here in a minute or two.</p> : null;
  return (
    <details className="help">
      <summary>💬 {l.help}</summary>
      <div lang={l.code}>{children}</div>
    </details>
  );
}
