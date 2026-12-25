// Which card goes where on a wide screen. Works for any set of cards: it only looks at their real heights.

export interface Item { h: [number, number]; wide: boolean; cost: number } // h: height in the left and right column; wide: always the full width
export type Place = 0 | 1 | "top" | "bottom"; // left column, right column, full width above or below the columns

const MAX_PAD = 60;     // a card may grow this much so that both columns end on the same line
const MAX_PROMOTED = 2; // cards that take the full width only because the columns don't fit otherwise

/** Splits the cards into two columns of about the same height, in reading order. When that can't work (an odd card out,
 *  one very tall card), one or two cards take the full width instead; `cost` says how much we mind that for each. */
export function arrange(items: Item[], gap: number): { place: Place[]; pad: [number, number]; score: number } {
  const half = items.map((_, i) => i).filter((i) => !items[i].wide);
  let best = Infinity, pick: (0 | 1 | 2)[] = [];
  const now: (0 | 1 | 2)[] = [];
  const walk = (k: number, a: number, b: number, na: number, nb: number, up: number, cost: number) => {
    if (cost >= best) return;
    if (k === half.length) {
      if (!na !== !nb) return; // one empty column is never right
      const gapLeft = Math.abs(a - b), room = MAX_PAD * (a < b ? na : nb);
      const total = cost + Math.max(0, gapLeft - room) + gapLeft / 20;
      if (total < best) { best = total; pick = now.slice(0, k); }
      return;
    }
    const it = items[half[k]];
    now[k] = 0; walk(k + 1, a + it.h[0] + gap, b, na + 1, nb, up, cost);
    if (na) { now[k] = 1; walk(k + 1, a, b + it.h[1] + gap, na, nb + 1, up, cost); } // the first card always starts on the left
    if (up < MAX_PROMOTED) { now[k] = 2; walk(k + 1, a, b, na, nb, up + 1, cost + it.cost); }
  };
  walk(0, 0, 0, 0, 0, 0, 0);

  const place: Place[] = items.map(() => "bottom");
  half.forEach((i, k) => { if (pick[k] !== 2) place[i] = pick[k] as 0 | 1; });
  const first = place.findIndex((p) => p === 0);
  items.forEach((_, i) => { if (place[i] === "bottom" && i < first) place[i] = "top"; });
  const sum = (c: 0 | 1) => items.reduce((s, it, i) => (place[i] === c ? s + it.h[c] + gap : s), 0);
  const count = (c: 0 | 1) => place.filter((p) => p === c).length;
  const d = sum(0) - sum(1), low = d < 0 ? 0 : 1;
  const each = count(low) ? Math.min(MAX_PAD, Math.abs(d) / count(low)) : 0;
  return { place, pad: low ? [0, each] : [each, 0], score: best };
}

export const SHARES = [6 / 12, 7 / 12, 5 / 12]; // width of the left column: even, or one side wider when that fits much better
const UNEVEN = 40;

/** Tries each column width and keeps the best. `sizes[k]` holds the cards measured for SHARES[k]. */
export function bestLayout(sizes: Item[][], gap: number) {
  const all = sizes.map((items, k) => ({ ...arrange(items, gap), share: SHARES[k], k }));
  return all.reduce((a, b) => (b.score + (b.k ? UNEVEN : 0) < a.score + (a.k ? UNEVEN : 0) ? b : a));
}
