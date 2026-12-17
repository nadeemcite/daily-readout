"use client";
// Masthead (live per-user streak + yesterday's score) and the sticky section nav with progress.
import { useEffect, useRef, useState } from "react";
import { useEd } from "./context";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "Thursday, 17 December 2026" (same as the old renderer; no locale data, so server and browser agree). */
export function longDate(iso: string) {
  const d = new Date(`${iso}T12:00:00Z`);
  return `${DAYS[d.getUTCDay()]}, ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

export function Masthead() {
  const { P, streak, me } = useEd();
  const e = P.edition;
  const y = streak?.yesterday;
  const pct = y && y.max ? Math.round((100 * y.score) / y.max) : 0;
  const u = me?.user;
  return (
    <header className="masthead" id="top">
      <div className="mast-strip">
        <span>No. {e.masthead.edition_no}</span>
        <span className="mast-date">{longDate(e.date)}</span>
        {u ? (
          <a className="mast-user" href="/profile" title="Your profile">
            {u.avatar ? <img src={u.avatar} alt="" width={22} height={22} referrerPolicy="no-referrer" /> : <span aria-hidden="true">🙂</span>}
            <span>@{u.username}</span>
          </a>
        ) : <span>Price: one smile 🙂</span>}
      </div>
      <div className="mast-main">
        <div className="mast-title">
          <h1><span className="t1">Roz</span> <span className="t2">ka</span> <span className="t3">Akhbaar</span></h1>
          <p className="mast-sub">The Daily Readout · {e.masthead.tagline}</p>
        </div>
        <div className="mast-stats">
          <div className="stat stat-flame" title="Current streak">
            <span className="flame" aria-hidden="true">🔥</span>
            <b id="stat-streak">{streak?.current ?? "–"}</b><small>day streak</small>
            <em>best <span id="stat-best">{streak?.best ?? "–"}</span></em>
          </div>
          <div className="stat stat-score" id="stat-yesterday" title="Yesterday's score"
            style={{ "--pct": pct } as React.CSSProperties} hidden={!(y && y.max)}>
            <div className="ring"><b>{y ? Math.round(y.score) : 0}</b><small>/{y ? Math.round(y.max) : 0}</small></div>
            <small>yesterday</small>
          </div>
        </div>
      </div>
      <div className="mast-headline">
        <span className="extra">EXTRA!</span>
        <p>{e.masthead.headline}</p>
        <p className="forecast">☀️ <b>Forecast:</b> {e.masthead.forecast}</p>
      </div>
    </header>
  );
}

export function SecNav() {
  const { P, prog, checks, me } = useEd();
  const e = P.edition;
  const links: [string, string][] = [];
  if (e.sunday) links.push(["sunday", "🌞 Sunday"]);
  links.push(["word", "🔤 Word"]);
  if (e.asked?.placement === "feature") links.push(["asked", "🙋 Asked"]);
  if (e.tech_word) links.push(["tech", "🤖 Tech"]);
  if (e.interview) links.push(["interview", "🎤 Arena"]);
  if (e.read_aloud) links.push(["read", "📣 Read"]);
  links.push(["puzzles", "🧩 Puzzles"]);
  if (e.comic) links.push(["comic", "💬 Comic"]);
  links.push(["flashback", "📜 Flashback"], ["done", "✅ Done"]);
  if (me?.features.wishes) links.push(["wish", "💡 Wish"]);

  const [active, setActive] = useState<string | null>(null);
  const strip = useRef<HTMLUListElement>(null);
  const ids = links.map(([id]) => id).join(",");

  // One active tab, picked from scroll position (cards sharing a row have the same top, so the first wins).
  useEffect(() => {
    const list = ids.split(",");
    let tick = false, idle = 0, cur: string | null = null;
    const update = () => {
      tick = false;
      const probe = window.innerHeight * 0.4;
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      let pick = list[0], best = -Infinity;
      for (const id of list) {
        const el = document.getElementById(id);
        if (!el) continue;
        const top = el.getBoundingClientRect().top;
        if (top <= probe && top > best) { best = top; pick = id; }
      }
      if (atBottom) pick = list[list.length - 1];
      if (pick !== cur) { cur = pick; setActive(pick); }
    };
    // Slide the tab strip only once scrolling stops, and only if the active tab is out of sight.
    const reveal = () => {
      const s = strip.current, a = s?.querySelector<HTMLElement>("a.active");
      if (!s || !a) return;
      const l = a.offsetLeft, r = l + a.offsetWidth;
      if (l >= s.scrollLeft && r <= s.scrollLeft + s.clientWidth) return;
      s.scrollLeft = Math.max(0, l - (s.clientWidth - a.offsetWidth) / 2);
    };
    const onScroll = () => {
      if (!tick) { tick = true; requestAnimationFrame(update); }
      clearTimeout(idle);
      idle = window.setTimeout(reveal, 250);
    };
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("resize", update);
    update();
    setTimeout(reveal, 50);
    return () => { removeEventListener("scroll", onScroll); removeEventListener("resize", update); clearTimeout(idle); };
  }, [ids]);

  const n = checks.filter((c) => prog.done[c.key]).length;
  return (
    <nav className="secnav" aria-label="Sections">
      <div className="progress" aria-hidden="true"><i id="progress-bar" style={{ width: `${(100 * n) / checks.length}%` }} /></div>
      <ul ref={strip}>
        {links.map(([id, label]) => (
          <li key={id}>
            <a href={`#${id}`} data-nav={id} className={[active === id ? "active" : "", prog.done[id] ? "done" : ""].filter(Boolean).join(" ") || undefined}>{label}</a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
