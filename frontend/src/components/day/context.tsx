"use client";
// One day's page: what the server sent, plus every answer since. Answers are saved and scored on the server.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, withRetry } from "@/lib/api";
import type { AnswerReply, Card, HomePayload, Lang, Score, Stored, Streak } from "@/lib/types";
import { Voice } from "@/lib/voice";

const HELP_EVERY_MS = 10_000, HELP_TRIES = 18; // new help takes a minute or two to write

interface Ctx {
  H: HomePayload;
  lang: Lang | null;
  streak: Streak;
  score: Score | null;
  voice: Voice;
  waiting: boolean; // help in the chosen language is being written
  problem: string | null;
  setStreak: (s: Streak) => void;
  chooseLang: (l: Lang) => Promise<void>;
  /** Show an answer at once and save it. For puzzles: `answer` holds everything picked so far. */
  send: (card: Card, part: string, answer: unknown) => void;
  /** Take over the server's reply to an answer. */
  applied: (key: Card["key"], part: string, r: AnswerReply) => void;
}

const C = createContext<Ctx | null>(null);
export const useDay = () => useContext(C)!;
export const useVoice = () => {
  const { voice } = useDay();
  return useSyncExternalStore(voice.subscribe, voice.getSnapshot, voice.getSnapshot);
};

const withCard = (H: HomePayload, key: string, fn: (c: Card) => Card): HomePayload =>
  ({ ...H, cards: H.cards.map((c) => (c.key === key && c.id !== null ? fn(c as Card) : c)) });
const missingHelp = (H: HomePayload) =>
  !!H.user.help_lang && H.user.help_lang !== "none" && H.day === H.today && H.cards.some((c) => c.id !== null && !(c as Card).help);

export function DayProvider({ initial, children }: { initial: HomePayload; children: React.ReactNode }) {
  const [H, setH] = useState(initial);
  const [streak, setStreak] = useState(initial.streak);
  const [score, setScore] = useState(initial.score);
  const [problem, setProblem] = useState<string | null>(null);
  const [gaveUp, setGaveUp] = useState(false);
  const queue = useRef<Promise<unknown>>(Promise.resolve()); // one save at a time: no answer overtakes another

  const applied = useCallback((key: Card["key"], part: string, r: AnswerReply) => {
    setH((h) => withCard(h, key, (c) => {
      const old = c.answers[part];
      if (part !== "ws" && part !== "quiz" && part !== "spot" && old && old.score > r.score) return c; // the better try stays
      return { ...c, answers: { ...c.answers, [part]: r } } as Card;
    }));
    setScore(r.day_score);
    setStreak(r.streak);
  }, []);

  const send = useCallback((card: Card, part: string, answer: unknown) => {
    const old = card.answers[part] as Stored | undefined;
    const shown: Stored = { ...(old || { score: 0, result: null, feedback: null, grader: null }), answer };
    setH((h) => withCard(h, card.key, (c) => ({ ...c, answers: { ...c.answers, [part]: shown } }) as Card));
    queue.current = queue.current.then(async () => {
      try {
        const r = await withRetry(() => api<AnswerReply>("/api/answer", { id: card.id, part, answer }));
        setProblem(null);
        setScore(r.day_score);
        setStreak(r.streak);
      } catch (e) { setProblem(`Your last answer is not saved: ${(e as Error).message}`); }
    });
  }, []);

  const chooseLang = useCallback(async (l: Lang) => {
    await api("/api/me", { help_lang: l }, "PATCH");
    setGaveUp(false);
    setH((h) => ({ ...h, user: { ...h.user, help_lang: l } }));
  }, []);

  // Fetch help that is still being written; only the help is taken over, never the answers on the page.
  const missing = missingHelp(H) && !gaveUp;
  useEffect(() => {
    if (!missing) return;
    let n = 0;
    const t = setInterval(async () => {
      if (++n > HELP_TRIES) { setGaveUp(true); return; }
      try {
        const fresh = await api<HomePayload>("/api/home");
        setH((h) => (fresh.day !== h.day ? h : fresh.cards.reduce((acc, c) =>
          (c.id !== null && (c as Card).help ? withCard(acc, c.key, (o) => ({ ...o, help: (c as Card).help }) as Card) : acc), h)));
      } catch { /* the next round tries again */ }
    }, HELP_EVERY_MS);
    return () => clearInterval(t);
  }, [missing]);

  const voice = useMemo(() => {
    const cards = initial.cards.filter((c): c is Card => c.id !== null);
    return new Voice(Object.assign({}, ...cards.map((c) => c.media.clips)), Object.assign({}, ...cards.map((c) => c.media.say)),
      cards.map((c) => c.media.read).find(Boolean) || null);
  }, [initial]);
  useEffect(() => () => voice.stop(), [voice]);

  const value: Ctx = {
    H, lang: H.user.help_lang, streak, score, voice, waiting: missing, problem, setStreak, chooseLang, send, applied,
  };
  return <C.Provider value={value}>{children}</C.Provider>;
}
