"use client";
// Read-Aloud Corner: record yourself (graded by the backend; audio is never stored), hear the Phonon track,
// and tap (click only, never hover) any word to hear it and see what it means in this story.
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import type { StoredResponse } from "@/lib/types";
import { SpeakButton, bare } from "./common";
import { useEd, useVoice } from "./context";

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function ReadMsg({ r }: { r: StoredResponse }) {
  const f = r.feedback || {};
  const n = (f.stumbles || []).length;
  const cov = Math.round(100 * (f.coverage || 0));
  const fl = f.fluency;
  const fw = fl ? Object.entries(fl.filler_words || {}).map(([w, k]) => `“${w}” ×${k}`).join(", ") : "";
  return (
    <>
      {cov >= 80 ? "🎉 Nice reading!" : "👍 Good try!"} You read {cov}% of the story
      {n ? `; ${n} word${n === 1 ? "" : "s"} to practise ${n === 1 ? "is" : "are"} highlighted below.` : " with no stumbles! 🌟"}{" "}
      <b>{r.score}/{r.max}</b>
      {fl ? (
        <span className="fluency">🗣️ <b>{fl.fillers}</b> filler{fl.fillers === 1 ? "" : "s"}{fw ? ` (${fw})` : ""}
          {" · "}<b>{fl.long_pauses}</b> long pause{fl.long_pauses === 1 ? "" : "s"} · <b>{Math.round(fl.wpm)}</b> words/min</span>
      ) : null}
    </>
  );
}

function Tip({ anchor, word, onClose, recording }: { anchor: HTMLElement; word: string; onClose: () => void; recording: boolean }) {
  const { P, voice } = useEd();
  const v = useVoice();
  const key = bare(word);
  const g = P.gloss[key];
  const shown = word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; ax: number; below: boolean } | null>(null);
  const [paused, setPaused] = useState(false);

  const place = useCallback(() => {
    const tip = ref.current;
    if (!tip) return;
    const r = anchor.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight, pad = 8;
    const cx = r.left + r.width / 2;
    const left = Math.min(Math.max(pad, cx - tw / 2), document.documentElement.clientWidth - tw - pad);
    let top = r.top - th - 14, below = false;
    if (top < pad) { top = r.bottom + 14; below = true; }
    setPos({ left: left + scrollX, top: top + scrollY, ax: Math.min(Math.max(18, cx - left), tw - 18), below });
  }, [anchor]);
  useLayoutEffect(() => { place(); }, [place]);
  useEffect(() => {
    addEventListener("resize", place);
    return () => removeEventListener("resize", place);
  }, [place]);

  const say = useCallback(() => {
    if (recording) { setPaused(true); return; } // the mic would hear it
    void voice.playClip(`w:${key}`, "tip");
  }, [recording, voice, key]);
  useEffect(() => { say(); return () => { if (voice.getSnapshot().speaking === "tip") voice.stop(); }; }, [say, voice]);

  return createPortal(
    <div ref={ref} className={`word-tip${pos?.below ? " below" : ""}`} role="dialog" aria-label={`${shown}: meaning`}
      onClick={(e) => e.stopPropagation()}
      style={pos ? { left: pos.left, top: pos.top, "--ax": `${pos.ax}px` } as React.CSSProperties : { visibility: "hidden" }}>
      <button type="button" className="tip-x" aria-label="Close" onClick={onClose}>×</button>
      <div className="tip-head">
        <b className="tip-word">{shown}</b>
        {g ? <span className="tip-pos">{g.pos}</span> : null}
        <button type="button" className={`tip-say${v.speaking === "tip" ? " speaking" : ""}${v.loading === "tip" ? " loading" : ""}`}
          aria-label={`Say “${shown}” again`} title={paused ? "Paused while you record" : undefined} onClick={say}>🔊</button>
      </div>
      <p className="tip-meaning">{g ? g.meaning : "The meaning of this word isn't ready yet. Tap 🔊 to hear it."}</p>
    </div>,
    document.body,
  );
}

export function ReadAloud() {
  const { P, prog, update, markDone, setPoints, ready } = useEd();
  const v = useVoice();
  const ra = P.edition.read_aloud;
  const ask = P.edition.asked;
  const words = useMemo(() => (ra ? ra.text.split(" ") : []), [ra]);
  const tricky = useMemo(() => new Set(ra?.tricky_words || []), [ra]);
  const [recording, setRecording] = useState(false);
  const [secs, setSecs] = useState(0);
  const [label, setLabel] = useState("Record");
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [msg, setMsg] = useState<React.ReactNode>(null);
  const [result, setResult] = useState<StoredResponse | null>(null);
  const [open, setOpen] = useState<{ i: number; el: HTMLElement } | null>(null);
  const rec = useRef<MediaRecorder | null>(null);

  useEffect(() => {
    if (ready && prog.res.read) { setResult(prog.res.read); setMsg(<ReadMsg r={prog.res.read} />); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(null);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("click", close);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("click", close); document.removeEventListener("keydown", key); };
  }, [open]);

  if (!ra) return null;
  const stumbles = new Set<number>((result?.feedback || {}).stumble_idx || []);

  async function upload(blob: Blob, s: number) {
    setMsg("⏳ Listening to your reading…");
    try {
      const r = await api<StoredResponse>(`/api/read?date=${P.edition.date}&seconds=${s.toFixed(1)}`, blob);
      update((p) => ({ ...p, res: { ...p.res, read: r } }));
      setResult(r); setMsg(<ReadMsg r={r} />);
      markDone("read"); setPoints("read", r.score || 0);
    } catch (e) { setMsg(`😕 ${(e as Error).message} Your recording is still here to replay.`); }
  }

  async function toggleRec() {
    if (rec.current && rec.current.state === "recording") { rec.current.stop(); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      setMsg("Recording isn't available here (needs HTTPS or localhost and a mic). You can still read it aloud and tap Record later.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks: Blob[] = [];
      const r = (rec.current = new MediaRecorder(stream));
      const t0 = Date.now();
      const tick = setInterval(() => setSecs((Date.now() - t0) / 1000), 250);
      r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      r.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        clearInterval(tick);
        setRecording(false); setLabel("Record again");
        const blob = new Blob(chunks, { type: r.mimeType || "audio/webm" });
        setAudioUrl(URL.createObjectURL(blob));
        const s = (Date.now() - t0) / 1000;
        if (s > 20) void upload(blob, s);
        else setMsg("That was quick! Try reading the whole story — at least 20 seconds.");
      };
      r.start();
      setRecording(true); setLabel("Stop"); setSecs(0);
    } catch {
      setMsg("Microphone permission was blocked. Allow it in the browser to record.");
    }
  }

  return (
    <section className="card c-read span-5" id="read" data-section="read">
      <span className="label">📣 Read-Aloud Corner</span>
      {ask?.placement === "story" ? <span className="sticker sticker-wish" title={ask.wish}>🙋 A reader asked</span> : null}
      <span className="sticker sticker-kind">{ra.kind}</span>
      <h2>{ra.title}</h2>
      <div className="rec">
        <button type="button" className="rec-btn" id="rec-btn" aria-pressed={recording} onClick={toggleRec}>
          <span className="dot" /><span className="rec-label">{label}</span>
        </button>
        <span className="rec-time" id="rec-time">{fmt(secs)}</span>
        <SpeakButton clip="story" className="btn btn-small btn-ghost btn-speak">🔊 Hear it first</SpeakButton>
      </div>
      {audioUrl ? <audio id="rec-audio" controls src={audioUrl} /> : null}
      {msg ? <p className="rec-msg" id="rec-msg">{msg}</p> : null}
      <div className="story" id="story">
        {words.map((w, i) => {
          const key = bare(w);
          const cls = ["w", tricky.has(key) ? "tricky" : "", stumbles.has(i) ? "stumble" : "", v.reading === i ? "reading" : "",
            open?.i === i ? "tip-open" : ""].filter(Boolean).join(" ");
          return (
            <Fragment key={i}>
              <span className={cls} data-w={key} onClick={(e) => {
                e.stopPropagation();
                if (!key) return;
                const el = e.currentTarget; // read now: React clears it once the handler returns
                setOpen((o) => (o?.i === i ? null : { i, el }));
              }}>{w}</span>{" "}
            </Fragment>
          );
        })}
      </div>
      <p className="legend">👆 Tap any word to hear it and see what it means · <span className="tricky">dotted</span> = tricky words · <span className="stumble">highlighted</span> = words you stumbled on</p>
      {open ? <Tip key={open.i} anchor={open.el} word={words[open.i]} recording={recording} onClose={() => setOpen(null)} /> : null}
    </section>
  );
}
