"use client";
// Puzzle Page (word search, quick quiz, spot the wrong word) and the Sunday mega-quiz.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Question } from "@/lib/types";
import { useEd } from "./context";

type Cell = { r: number; c: number };
const DIRS = [[0, 1], [1, 0], [1, 1], [-1, 1], [0, -1], [-1, 0], [-1, -1], [1, -1]];

function line(a: Cell, b: Cell): Cell[] | null {
  const dr = Math.sign(b.r - a.r), dc = Math.sign(b.c - a.c);
  const lr = Math.abs(b.r - a.r), lc = Math.abs(b.c - a.c);
  if (!(lr === 0 || lc === 0 || lr === lc)) return null;
  return Array.from({ length: Math.max(lr, lc) + 1 }, (_, i) => ({ r: a.r + i * dr, c: a.c + i * dc }));
}

function WordSearch() {
  const { P, prog, update, setPoints, sendAnswer, ready } = useEd();
  const grid = P.grid, n = P.edition.puzzle.grid_size, words = P.words;
  const maxWs = P.max.ws ?? 4;
  const [sel, setSel] = useState<Cell[]>([]);
  const [anchor, setAnchor] = useState<Cell | null>(null);
  const [flash, setFlash] = useState<Record<string, number>>({});
  const st = useRef<{ start: Cell | null; dragging: boolean; moved: boolean; cur: Cell[] }>({ start: null, dragging: false, moved: false, cur: [] });
  const gridEl = useRef<HTMLDivElement>(null);

  const locate = (word: string): Cell[] => { // cells of a placed word, for answers restored from the server
    const at = (r: number, c: number) => (r >= 0 && c >= 0 && r < n && c < n ? grid[r][c] : "");
    for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) for (const [dr, dc] of DIRS) {
      let ok = true;
      for (let i = 0; i < word.length && ok; i++) ok = at(r + i * dr, c + i * dc) === word[i];
      if (ok) return Array.from({ length: word.length }, (_, i) => ({ r: r + i * dr, c: c + i * dc }));
    }
    return [];
  };
  const found = useMemo(() => prog.found.map((f) => ({ w: f.w, cells: f.cells || locate(f.w) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [prog.found]);
  const foundAt = useMemo(() => {
    const m = new Map<string, number>();
    for (const f of found) for (const p of f.cells) m.set(`${p.r},${p.c}`, words.indexOf(f.w));
    return m;
  }, [found, words]);

  function check(cells: Cell[] | null) {
    if (!cells || cells.length < 2) return;
    const s = cells.map((p) => grid[p.r][p.c]).join("");
    const rev = [...s].reverse().join("");
    const w = words.find((x) => (x === s || x === rev) && !prog.found.some((f) => f.w === x));
    if (!w) return;
    const nf = [...prog.found, { w, cells }];
    update((p) => ({ ...p, found: nf }));
    setFlash((f) => ({ ...f, [w]: (f[w] || 0) + 1 }));
    setPoints("ws", (nf.length / words.length) * maxWs);
    void sendAnswer("ws", { found: [w] });
  }

  const target = (ev: React.PointerEvent): Cell | null => {
    const el = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null;
    if (!el || !el.classList?.contains("cell") || !gridEl.current?.contains(el)) return null;
    return { r: +el.dataset.r!, c: +el.dataset.c! };
  };
  const down = (ev: React.PointerEvent) => {
    const p = target(ev);
    if (!p || !ready) return;
    ev.preventDefault();
    const s = st.current;
    if (s.start && !s.dragging) { // second tap of tap-tap mode
      if (!(s.start.r === p.r && s.start.c === p.c)) check(line(s.start, p));
      s.start = null; setAnchor(null); setSel([]); return;
    }
    s.start = p; s.dragging = true; s.moved = false; s.cur = [p]; setSel([p]);
  };
  const move = (ev: React.PointerEvent) => {
    const s = st.current;
    if (!s.dragging || !s.start) return;
    const p = target(ev);
    if (!p) return;
    if (p.r !== s.start.r || p.c !== s.start.c) s.moved = true;
    const l = line(s.start, p);
    if (l) { s.cur = l; setSel(l); }
  };
  useEffect(() => {
    const end = () => {
      const s = st.current;
      if (!s.dragging) return;
      s.dragging = false;
      if (s.moved) { check(s.cur); s.start = null; setSel([]); }
      else { setAnchor(s.start); setSel([]); } // wait for the second tap
    };
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
    return () => { removeEventListener("pointerup", end); removeEventListener("pointercancel", end); };
  });

  const selSet = new Set(sel.map((p) => `${p.r},${p.c}`));
  const flashCells = new Set<string>();
  for (const f of found) if (flash[f.w]) for (const p of f.cells) flashCells.add(`${p.r},${p.c}`);

  return (
    <div className="ws-wrap">
      <h3>Word Search <small id="ws-count">{prog.found.length}/{words.length}</small></h3>
      <p className="how">Drag across letters (or tap the first and last letter). Words hide in all 8 directions!</p>
      <div className="ws" id="ws" ref={gridEl} style={{ "--n": n } as React.CSSProperties} role="grid" aria-label="Word search grid"
        onPointerDown={down} onPointerMove={move}>
        {grid.map((row, r) => row.map((ch, c) => {
          const k = `${r},${c}`, fi = foundAt.get(k);
          const cls = ["cell", selSet.has(k) ? "sel" : "", anchor && anchor.r === r && anchor.c === c ? "anchor" : "",
            fi !== undefined ? `found f${fi % 8}` : "", flashCells.has(k) ? "flash" : ""].filter(Boolean).join(" ");
          return <button type="button" key={k} className={cls} data-r={r} data-c={c} tabIndex={-1}>{ch}</button>;
        }))}
      </div>
      <ul className="ws-list" id="ws-list">
        {P.edition.puzzle.word_search.map((ww) => (
          <li key={ww.word} data-word={ww.word.toUpperCase()} className={prog.found.some((f) => f.w === ww.word.toUpperCase()) ? "found" : undefined}>
            <b>{ww.word.toUpperCase()}</b><small>{ww.clue}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One quiz (main or Sunday mega). First answer to each question counts. */
export function Quiz({ qs, kind, onAll }: { qs: Question[]; kind: "quiz" | "sunday"; onAll?: () => void }) {
  const { prog, update, setPoints, sendAnswer, ready } = useEd();
  const store = kind === "quiz" ? prog.quiz : prog.mega;
  const chosen = kind === "quiz" ? prog.quizChosen : prog.sundayChosen;
  const [blanks, setBlanks] = useState<Record<number, string>>({});

  function record(qi: number, ok: boolean, pick: number | string) {
    if (!ready || qi in store) return;
    const ns = { ...store, [qi]: ok }, nc = { ...chosen, [qi]: pick };
    update((p) => (kind === "quiz" ? { ...p, quiz: ns, quizChosen: nc } : { ...p, mega: ns, sundayChosen: nc }));
    setPoints(kind, Object.values(ns).filter(Boolean).length);
    void sendAnswer(kind, { answers: { [qi]: pick } });
    if (Object.keys(ns).length === qs.length) onAll?.();
  }

  return (
    <ol className="quiz" data-quiz={kind === "quiz" ? "main" : "mega"}>
      {qs.map((q, qi) => {
        const done = qi in store, ok = store[qi], pick = chosen[qi];
        const why = done ? `${ok ? "✅ Correct! " : `❌ Answer: ${q.type === "blank" ? q.answer : q.options[q.answer]}. `}${q.why}` : null;
        return (
          <li className="q" data-q={qi} key={qi}>
            {q.type === "mcq" ? (
              <>
                <p>{q.q}</p>
                <div className="opts">
                  {q.options.map((o, oi) => (
                    <button type="button" key={oi} className={["opt", done && oi === q.answer ? "right" : "", done && oi === pick && oi !== q.answer ? "wrong" : ""].filter(Boolean).join(" ")}
                      disabled={done} onClick={() => record(qi, oi === q.answer, oi)}>{o}</button>
                  ))}
                </div>
              </>
            ) : (() => {
              const [a, b] = q.q.split("____");
              const val = done ? String(pick ?? "") : blanks[qi] || "";
              return (
                <form className="blank" data-q={qi} onSubmit={(ev) => {
                  ev.preventDefault();
                  const v = (blanks[qi] || "").trim();
                  if (!v) return;
                  record(qi, [q.answer, ...q.accept].map((x) => x.toLowerCase()).includes(v.toLowerCase()), v);
                }}>
                  <p>{a}<input type="text" aria-label="fill in the blank" autoComplete="off" autoCapitalize="off" spellCheck={false} size={10}
                    className={done ? (ok ? "right" : "wrong") : undefined} readOnly={done} value={val}
                    onChange={(e) => setBlanks((s) => ({ ...s, [qi]: e.target.value }))} />{b}</p>
                  <button className="btn btn-small" type="submit" disabled={done}>Check</button>
                </form>
              );
            })()}
            {why ? <p className={`why${ok ? "" : " bad"}`}>{why}</p> : null}
          </li>
        );
      })}
    </ol>
  );
}

function Spot() {
  const { P, prog, update, setPoints, sendAnswer, ready } = useEd();
  const spots = P.edition.puzzle.spot_the_wrong_word;
  const maxSpot = P.max.spot ?? 2;
  const pick = (si: number, w: string) => {
    if (!ready || si in prog.spot) return;
    const ok = w === spots[si].wrong.toLowerCase();
    const ns: Record<string, { ok: boolean; w: string }> = { ...prog.spot, [si]: { ok, w } };
    update((p) => ({ ...p, spot: ns }));
    setPoints("spot", Object.values(ns).filter((x) => x.ok).length * (maxSpot / spots.length));
    void sendAnswer("spot", { picks: { [si]: w } });
  };
  return (
    <div className="spot-box">
      <h3>Spot the Wrong Word 🕵️</h3>
      <p className="how">One word in each sentence doesn&apos;t belong. Tap it!</p>
      {spots.map((s, si) => {
        const got = prog.spot[si];
        return (
          <div className="spot" data-s={si} key={si}>
            <p>{s.sentence.split(" ").map((word, wi) => {
              const key = word.toLowerCase().replace(/[.,]/g, "");
              const cls = ["sw", got && key === s.wrong.toLowerCase() ? "right" : "", got && !got.ok && key === got.w ? "wrong" : ""].filter(Boolean).join(" ");
              return <span key={wi}><button type="button" className={cls} disabled={!!got} onClick={() => pick(si, key)}>{word}</button> </span>;
            })}</p>
            {got ? <p className={`why${got.ok ? "" : " bad"}`}>{got.ok ? "🕵️ Caught it! " : `Not quite — it was “${s.wrong}”. `}Better: “{s.fix}”. {s.why}</p> : null}
          </div>
        );
      })}
    </div>
  );
}

export function Puzzles() {
  const { P, prog, markDone, ready } = useEd();
  const pz = P.edition.puzzle;
  useEffect(() => {
    if (!ready || prog.done.puzzles) return;
    if (Object.keys(prog.quiz).length === pz.quiz.length && Object.keys(prog.spot).length === pz.spot_the_wrong_word.length
      && prog.found.length >= Math.ceil(P.words.length / 2)) markDone("puzzles");
  }, [ready, prog.quiz, prog.spot, prog.found, prog.done.puzzles, pz, P.words.length, markDone]);
  return (
    <section className="card c-puzzle span-12" id="puzzles" data-section="puzzles">
      <span className="label">🧩 Puzzle Page</span>
      <div className="puzzle-grid">
        <WordSearch />
        <div className="side">
          <div className="quiz-box">
            <h3>Quick Quiz <small id="quiz-count">{Object.keys(prog.quiz).length}/{pz.quiz.length}</small></h3>
            <Quiz qs={pz.quiz} kind="quiz" />
          </div>
          <Spot />
        </div>
      </div>
    </section>
  );
}

export function Sunday() {
  const { P, week, markDone } = useEd();
  const s = P.edition.sunday;
  if (!s) return null;
  return (
    <section className="card c-sunday span-12" id="sunday" data-section="sunday">
      <div className="sunday-cover">
        {P.media.cover ? (
          <div className="cover-art cover-img">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={P.media.cover} alt="Sunday cover illustration" width={1024} height={1024} decoding="async" />
          </div>
        ) : (
          <div className="cover-art" aria-hidden="true">
            <span className="sun" /><span className="ray r1" /><span className="ray r2" /><span className="ray r3" />
            <span className="cloud c1" /><span className="cloud c2" /><span className="hill h1" /><span className="hill h2" />
          </div>
        )}
        <div className="cover-text">
          <span className="label">🌞 Sunday Special</span>
          <h2>{s.cover_title}</h2>
          <p>{s.cover_blurb}</p>
        </div>
      </div>
      <div className="sunday-grid">
        <div className="report">
          <h3>📒 Your report card</h3>
          <table>
            <thead><tr><th>Day</th><th>Word</th><th>Score</th></tr></thead>
            <tbody>
              {(week || []).map((d) => (
                <tr key={d.day} className={d.done ? "done" : "missed"}>
                  <td>{d.day}</td><td>{d.word}</td>
                  <td><span className="bar" style={{ "--p": Math.round((100 * d.score) / (d.max || 1)) } as React.CSSProperties}><i /></span> {Math.round(d.score)}/{Math.round(d.max)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="teacher">✍️ <i>{s.teacher_note}</i></p>
        </div>
        <div className="mega">
          <h3>🏆 Mega-quiz</h3>
          <Quiz qs={s.mega_quiz} kind="sunday" onAll={() => markDone("sunday")} />
        </div>
      </div>
    </section>
  );
}
