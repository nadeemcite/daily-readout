"use client";
// Puzzle Page (word search, quick quiz, spot the wrong word).
import { useEffect, useMemo, useRef, useState } from "react";
import type { Card, PuzzlesCard, Question } from "@/lib/types";
import { Help, bare } from "./common";
import { useDay } from "./context";

type Cell = { r: number; c: number };
const DIRS = [[0, 1], [1, 0], [1, 1], [-1, 1], [0, -1], [-1, 0], [-1, -1], [1, -1]];

function line(a: Cell, b: Cell): Cell[] | null {
  const dr = Math.sign(b.r - a.r), dc = Math.sign(b.c - a.c);
  const lr = Math.abs(b.r - a.r), lc = Math.abs(b.c - a.c);
  if (!(lr === 0 || lc === 0 || lr === lc)) return null;
  return Array.from({ length: Math.max(lr, lc) + 1 }, (_, i) => ({ r: a.r + i * dr, c: a.c + i * dc }));
}

function WordSearch({ card }: { card: PuzzlesCard }) {
  const { send } = useDay();
  const { grid, words, grid_size: n } = card.content;
  const got: string[] = card.answers.ws?.answer.found || [];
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
  const found = useMemo(() => got.map((w) => ({ w, cells: locate(w) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [got.join(",")]);
  const foundAt = useMemo(() => {
    const m = new Map<string, number>();
    for (const f of found) for (const p of f.cells) m.set(`${p.r},${p.c}`, words.indexOf(f.w));
    return m;
  }, [found, words]);

  function check(cells: Cell[] | null) {
    if (!cells || cells.length < 2) return;
    const s = cells.map((p) => grid[p.r][p.c]).join("");
    const rev = [...s].reverse().join("");
    const w = words.find((x) => (x === s || x === rev) && !got.includes(x));
    if (!w) return;
    setFlash((f) => ({ ...f, [w]: (f[w] || 0) + 1 }));
    send(card, "ws", { found: [...got, w] });
  }

  const target = (ev: React.PointerEvent): Cell | null => {
    const el = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null;
    if (!el || !el.classList?.contains("cell") || !gridEl.current?.contains(el)) return null;
    return { r: +el.dataset.r!, c: +el.dataset.c! };
  };
  const down = (ev: React.PointerEvent) => {
    const p = target(ev);
    if (!p) return;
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
      <h3>Word Search <small>{got.length}/{words.length}</small></h3>
      <p className="how">Drag across letters (or tap the first and last letter). Words hide in all 8 directions!</p>
      <div className="ws" ref={gridEl} style={{ "--n": n } as React.CSSProperties} role="grid" aria-label="Word search grid"
        onPointerDown={down} onPointerMove={move}>
        {grid.map((row, r) => row.map((ch, c) => {
          const k = `${r},${c}`, fi = foundAt.get(k);
          const cls = ["cell", selSet.has(k) ? "sel" : "", anchor && anchor.r === r && anchor.c === c ? "anchor" : "",
            fi !== undefined ? `found f${fi % 8}` : "", flashCells.has(k) ? "flash" : ""].filter(Boolean).join(" ");
          return <button type="button" key={k} className={cls} data-r={r} data-c={c} tabIndex={-1}>{ch}</button>;
        }))}
      </div>
      <ul className="ws-list">
        {card.content.word_search.map((ww) => (
          <li key={ww.word} data-word={ww.word.toUpperCase()} className={got.includes(ww.word.toUpperCase()) ? "found" : undefined}>
            <b>{ww.word.toUpperCase()}</b><small>{ww.clue}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The first answer to each question counts. */
export function Quiz({ card, qs }: { card: Card; qs: Question[] }) {
  const { send } = useDay();
  const chosen: Record<string, number | string> = card.answers.quiz?.answer.picks || {};
  const [blanks, setBlanks] = useState<Record<number, string>>({});
  const right = (qi: number) => {
    const q = qs[qi], v = chosen[qi];
    return q.type === "mcq" ? v === q.answer : [q.answer, ...q.accept].some((x) => x.toLowerCase() === String(v).toLowerCase());
  };
  const record = (qi: number, pick: number | string) => { if (!(qi in chosen)) send(card, "quiz", { picks: { ...chosen, [qi]: pick } }); };

  return (
    <ol className="quiz">
      {qs.map((q, qi) => {
        const done = qi in chosen, ok = done && right(qi), pick = chosen[qi];
        const why = done ? `${ok ? "✅ Correct! " : `❌ Answer: ${(q.type === "blank" ? q.answer : q.options[q.answer]).replace(/([^.?!])$/, "$1.")} `}${q.why}` : null;
        return (
          <li className="q" data-q={qi} key={qi}>
            {q.type === "mcq" ? (
              <>
                <p>{q.q}</p>
                <div className="opts">
                  {q.options.map((o, oi) => (
                    <button type="button" key={oi} className={["opt", done && oi === q.answer ? "right" : "", done && oi === pick && oi !== q.answer ? "wrong" : ""].filter(Boolean).join(" ")}
                      disabled={done} onClick={() => record(qi, oi)}>{o}</button>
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
                  record(qi, v);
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

function Spot({ card }: { card: PuzzlesCard }) {
  const { send } = useDay();
  const spots = card.content.spot_the_wrong_word;
  const picks: Record<string, string> = card.answers.spot?.answer.picks || {};
  const pick = (si: number, w: string) => { if (!(si in picks)) send(card, "spot", { picks: { ...picks, [si]: w } }); };
  return (
    <div className="spot-box">
      <h3>Spot the Wrong Word 🕵️</h3>
      <p className="how">One word in each sentence doesn&apos;t belong. Tap it!</p>
      {spots.map((s, si) => {
        const wrong = bare(s.wrong), got = si in picks ? { w: picks[si], ok: picks[si] === wrong } : null;
        return (
          <div className="spot" data-s={si} key={si}>
            <p>{s.sentence.split(" ").map((word, wi) => {
              const key = bare(word);
              const cls = ["sw", got && key === wrong ? "right" : "", got && !got.ok && key === got.w ? "wrong" : ""].filter(Boolean).join(" ");
              return <span key={wi}><button type="button" className={cls} disabled={!!got} onClick={() => pick(si, key)}>{word}</button> </span>;
            })}</p>
            {got ? <p className={`why${got.ok ? "" : " bad"}`}>{got.ok ? "🕵️ Caught it! " : `Not quite: it was “${s.wrong}”. `}Better: “{s.fix}”. {s.why}</p> : null}
          </div>
        );
      })}
    </div>
  );
}

export function Puzzles({ card }: { card: PuzzlesCard }) {
  const n = Object.keys(card.answers.quiz?.answer.picks || {}).length;
  return (
    <section className="card c-puzzle span-12" id="puzzles">
      <span className="label">🧩 Puzzles</span>
      <div className="puzzle-grid">
        <WordSearch card={card} />
        <div className="side">
          <div className="quiz-box">
            <h3>Quick Quiz <small>{n}/{card.content.quiz.length}</small></h3>
            <Quiz card={card} qs={card.content.quiz} />
          </div>
          <Spot card={card} />
        </div>
      </div>
      <Help card={card}>
        <ul className="help-words">{card.help?.words.map((w) => <li key={w.word}><b lang="en">{w.word}</b> {w.meaning}</li>)}</ul>
      </Help>
    </section>
  );
}
