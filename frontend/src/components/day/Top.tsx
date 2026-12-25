"use client";
// Masthead with streak and score, the row of open days, and the language question on the first visit.
import { useState } from "react";
import { longDate, shortDate } from "@/lib/dates";
import { LANG_CHOICES } from "@/lib/langs";
import type { Lang } from "@/lib/types";
import UserChip from "../UserChip";
import { useDay } from "./context";

export function Masthead() {
  const { H, streak, score } = useDay();
  const old = H.day !== H.today;
  const pct = score?.max ? Math.round((100 * score.score) / score.max) : 0;
  return (
    <header className="masthead" id="top">
      <div className="mast-strip">
        <span className="mast-day">{H.day ? longDate(H.day) : "Welcome"}</span>
        <UserChip user={H.user} />
      </div>
      <div className="mast-main">
        <div className="mast-title">
          <h1><span className="t1">Daily</span> <span className="t3">Reader</span></h1>
          <p className="mast-sub">Read, listen, learn a word, play.</p>
        </div>
        <div className="mast-stats">
          <div className={`stat stat-flame${streak.today ? "" : " is-out"}`}>
            <span className="flame" aria-hidden="true">🔥</span>
            <b>{streak.current}</b><small>day streak</small><em>best {streak.best}</em>
          </div>
          {score?.max ? (
            <div className="stat stat-score" style={{ "--pct": pct } as React.CSSProperties}>
              <div className="ring"><b>{score.score}</b><small>/{score.max}</small></div><small>{old ? "that day" : "today"}</small>
            </div>
          ) : null}
        </div>
      </div>
      {H.day ? (
        <p className="mast-note">{old
          ? <>You are reading an older day. Answers here still count for today&apos;s streak. <a href="/">Go to today</a></>
          : streak.today ? "Today counts for your streak. Finish everything for the full score!"
            : streak.current ? `Do any one activity to make it ${streak.current + 1} days.` : "Do any one activity to start a streak."}</p>
      ) : null}
    </header>
  );
}

export function Days() {
  const { H, streak, score } = useDay();
  if (H.days.length < 2) return null;
  return (
    <nav className="days" aria-label="The last 14 days">
      <ul>
        {H.days.map((d) => {
          const s = shortDate(d.day), here = d.day === H.day, today = d.day === H.today;
          const done = today ? streak.today : d.done;
          const points = here && score ? score.score : d.score;
          return (
            <li key={d.day}>
              <a href={today ? "/" : `/d/${d.day}`} aria-current={here ? "page" : undefined} className={done ? "done" : undefined}>
                <span>{today ? "Today" : s.week}</span><b>{s.day}</b><small>{points === null ? "–" : `${points} pts`}</small>
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function LangPick({ value, onPick, busy }: { value: Lang | null; onPick: (l: Lang) => void; busy: boolean }) {
  return (
    <div className="lang-pick" role="group" aria-label="Help language">
      {LANG_CHOICES.map((l) => (
        <button key={l.key} type="button" className="lang" aria-pressed={value === l.key} disabled={busy} onClick={() => onPick(l.key)}>
          <b>{l.name}</b><small>{l.own}</small>
        </button>
      ))}
    </div>
  );
}

export function Welcome() {
  const { lang, chooseLang } = useDay();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (lang) return null;
  const pick = async (l: Lang) => {
    setBusy(true); setErr(null);
    try { await chooseLang(l); } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  return (
    <section className="card c-welcome span-12" id="welcome">
      <span className="label">👋 Welcome</span>
      <h2>Which language should help be in?</h2>
      <p>Everything here is in English. When a word or a joke is hard, open a short help note in this language. You can change it in your profile.</p>
      <LangPick value={null} onPick={(l) => void pick(l)} busy={busy} />
      {err ? <p className="wish-msg err" role="alert">😕 {err}</p> : null}
    </section>
  );
}
