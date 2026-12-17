"use client";
// Answers are saved and scored on the server (/api/state, /api/response, /api/read, /api/submit).
// Sample editions that are not in the database fall back to this browser's localStorage.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, retryable, withRetry } from "@/lib/api";
import type { EditionPayload, MePayload, StatePayload, StoredResponse, Streak, Summary, WeekDay } from "@/lib/types";
import { Voice } from "@/lib/voice";

export interface Found { w: string; cells: { r: number; c: number }[] | null }
export interface Progress {
  done: Record<string, boolean>;
  points: Record<string, number>;
  found: Found[];
  quiz: Record<string, boolean>;
  quizChosen: Record<string, number | string>;
  mega: Record<string, boolean>;
  sundayChosen: Record<string, number | string>;
  spot: Record<string, { ok: boolean; w: string }>;
  submitted: Summary | false;
  res: Record<string, StoredResponse>;
  ivAnswer?: string;
}

const empty = (): Progress => ({ done: {}, points: {}, found: [], quiz: {}, quizChosen: {}, mega: {}, sundayChosen: {}, spot: {}, submitted: false, res: {} });

function fromServer(st: StatePayload, megaLen: number): Progress {
  const out = empty();
  out.submitted = st.submitted || false;
  out.res = st.responses;
  const R = st.responses;
  for (const [k, r] of Object.entries(R)) if (r.score != null && k !== "marks") out.points[k] = r.score;
  if (R.word) out.done.word = true;
  if (R.interview) { out.done.interview = true; out.ivAnswer = R.interview.answer?.text; }
  if (R.read) out.done.read = true;
  if (R.ws) out.found = (R.ws.answer.found as string[]).map((w) => ({ w, cells: null }));
  const picks = (r: StoredResponse | undefined, store: Record<string, boolean>, chosen: Record<string, number | string>) => {
    if (!r) return;
    Object.assign(chosen, r.answer.answers || {});
    for (const [qi, ok] of Object.entries(r.answer.right || {})) store[qi] = ok as boolean;
  };
  picks(R.quiz, out.quiz, out.quizChosen);
  picks(R.sunday, out.mega, out.sundayChosen);
  if (R.sunday && Object.keys(out.mega).length === megaLen) out.done.sunday = true;
  if (R.spot) for (const [qi, w] of Object.entries(R.spot.answer.picks || {})) out.spot[qi] = { ok: !!R.spot.answer.right?.[qi], w: w as string };
  if (R.marks) for (const [k, v] of Object.entries(R.marks.answer || {})) if (v) { out.done[k] = true; out.points[k] = st.max[k] || 1; }
  return out;
}

export interface Ctx {
  P: EditionPayload;
  me: MePayload | null;
  server: boolean; // answers are stored on the server (false: sample edition or offline)
  ready: boolean;
  loadFailed: boolean;
  prog: Progress;
  update: (fn: (p: Progress) => Progress) => void;
  setPoints: (k: string, v: number) => void;
  markDone: (s: string) => void;
  mark: (s: string) => void; // a "Got it" button: done + full points + saved
  sendAnswer: (key: string, answer: unknown) => Promise<unknown>;
  saveNote: string | null;
  setSaveNote: (s: string | null) => void;
  streak: Streak | null;
  setStreak: (s: Streak) => void;
  week: WeekDay[] | null;
  voice: Voice;
  checks: { key: string; label: string }[];
  total: number;
  maxTotal: number;
}

const C = createContext<Ctx | null>(null);
export const useEd = () => useContext(C)!;
export const useVoice = () => {
  const { voice } = useEd();
  return useSyncExternalStore(voice.subscribe, voice.getSnapshot, voice.getSnapshot);
};

export function EditionProvider({ P, me, children }: { P: EditionPayload; me: MePayload | null; children: React.ReactNode }) {
  const e = P.edition;
  const KEY = `readout:${e.date}`;
  const [S, setS] = useState<StatePayload | null>(null);
  const [ready, setReady] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [prog, setProg] = useState<Progress>(empty);
  const [saveNote, setSaveNote] = useState<string | null>(null);
  const [streak, setStreak] = useState<Streak | null>(null);
  const server = !!(S && S.stored);
  const serverRef = useRef(false);
  serverRef.current = server;

  useEffect(() => {
    let live = true;
    (async () => {
      let s: StatePayload | null = null;
      try {
        s = await withRetry(() => api<StatePayload>(`/api/state?date=${e.date}`));
      } catch (err) {
        if (live) setLoadFailed(retryable(err)); // never let a hiccup silently turn a real edition into "this browser only"
      }
      if (!live) return;
      setS(s);
      if (s?.streak) setStreak(s.streak);
      if (s && s.stored) setProg(fromServer(s, e.sunday?.mega_quiz.length || 0));
      else {
        try { setProg({ ...empty(), ...JSON.parse(localStorage.getItem(KEY) || "{}") }); } catch { /* fresh start */ }
        setSaveNote(s ? "Sample edition: graded, but kept in this browser only (not counted for streaks)." : "Offline: answers are kept in this browser for now.");
      }
      setReady(true);
    })();
    return () => { live = false; };
  }, [e.date, KEY, e.sunday]);

  const update = useCallback((fn: (p: Progress) => Progress) => {
    setProg((p) => {
      const n = fn(p);
      if (!serverRef.current) { try { localStorage.setItem(KEY, JSON.stringify(n)); } catch { /* full */ } }
      return n;
    });
  }, [KEY]);

  const setPoints = useCallback((k: string, v: number) => update((p) => ({ ...p, points: { ...p.points, [k]: Math.round(v * 10) / 10 } })), [update]);
  const markDone = useCallback((s: string) => update((p) => ({ ...p, done: { ...p.done, [s]: true } })), [update]);

  const sendAnswer = useCallback((key: string, answer: unknown) => {
    if (!serverRef.current) return Promise.resolve(null);
    return withRetry(() => api("/api/response", { date: e.date, key, answer })) // upsert: safe to retry
      .then((j) => { if (key !== "marks" && j.score != null) setPoints(key, j.score); return j; })
      .catch((err: Error) => { setSaveNote(`⚠️ Not saved: ${err.message}`); return null; });
  }, [e.date, setPoints]);

  const mark = useCallback((s: string) => {
    setProg((p) => {
      if (p.done[s]) return p;
      queueMicrotask(() => { void sendAnswer("marks", { [s]: true }); });
      const n = { ...p, done: { ...p.done, [s]: true }, points: { ...p.points, [s]: P.max[s] ?? 1 } };
      if (!serverRef.current) { try { localStorage.setItem(KEY, JSON.stringify(n)); } catch { /* full */ } }
      return n;
    });
  }, [P.max, KEY, sendAnswer]);

  const voice = useMemo(() => new Voice(P.media.clips, P.say, P.media.read), [P]);
  useEffect(() => () => voice.stop(), [voice]);

  const checks = useMemo(() => {
    const out: { key: string; label: string }[] = [];
    if (e.sunday) out.push({ key: "sunday", label: "Sunday mega-quiz" });
    out.push({ key: "word", label: "Word Wall sentence" });
    if (e.asked?.placement === "feature") out.push({ key: "asked", label: "Tumne poocha tha" });
    if (e.tech_word) out.push({ key: "tech", label: "Tech Word" });
    if (e.interview) out.push({ key: "interview", label: "Interview answer" });
    if (e.read_aloud) out.push({ key: "read", label: "Read aloud" });
    out.push({ key: "puzzles", label: "Puzzles" });
    if (e.comic) out.push({ key: "comic", label: "Comic" });
    out.push({ key: "flashback", label: "Paper flashback" });
    return out;
  }, [e]);

  const total = Math.round(Object.values(prog.points).reduce((a, b) => a + b, 0) * 10) / 10;
  const maxTotal = Math.round(Object.values(P.max).reduce((a, b) => a + b, 0) * 10) / 10;

  const value: Ctx = {
    P, me, server, ready, loadFailed, prog, update, setPoints, markDone, mark, sendAnswer, saveNote, setSaveNote,
    streak, setStreak, week: S?.week ?? null, voice, checks, total, maxTotal,
  };
  return <C.Provider value={value}>{children}</C.Provider>;
}
