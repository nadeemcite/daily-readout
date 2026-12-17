"use client";
import { Fragment } from "react";
import { useEd, useVoice } from "./context";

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
  const { voice } = useEd();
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

/** A "Got it" / "Read it" button that marks a section done (full points, saved on the server). */
export function DoneButton({ section, children }: { section: string; children: React.ReactNode }) {
  const { prog, mark } = useEd();
  return (
    <button type="button" className={`btn btn-done${prog.done[section] ? " is-done" : ""}`} onClick={() => mark(section)}>
      {children}
    </button>
  );
}

export function Svg({ html, className }: { html: string | undefined; className?: string }) {
  // Fixed, trusted SVG art generated from backend/templates/partials (art.generated.ts). Never user text.
  return <span className={className} style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: html || "" }} />;
}
