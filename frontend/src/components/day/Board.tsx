"use client";
// The cards of the day. Phone: one column. Wide screen: two columns that end on the same line (lib/layout.ts). The cards stay in reading order
// in the page; only their position changes, so nothing is reloaded and the Tab key follows the reading order.
import { useEffect, useLayoutEffect, useRef } from "react";
import { bestLayout, SHARES, type Item, type Place } from "@/lib/layout";

const WIDE = "(min-width: 900px)", GAP = 28, GAP_X = 26;
const useLayout = typeof window === "undefined" ? useEffect : useLayoutEffect;

/** `wide`: always the full width. `cost`: how much we mind giving it the full width when the columns need it. */
export function Slot({ children, wide, cost = 200 }: { children: React.ReactNode; wide?: boolean; cost?: number }) {
  return <div className="slot" data-wide={wide ? "" : undefined} data-cost={cost}>{children}</div>;
}

export function Board({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  useLayout(() => {
    const el = ref.current!;
    const mq = matchMedia(WIDE);
    let plan = new Map<HTMLElement, Place>(), width = 0, share = 0.5;
    const slots = () => [...el.children].filter((s): s is HTMLElement => s instanceof HTMLElement && s.offsetHeight > 0);
    const reset = () => {
      el.classList.remove("ready");
      for (const s of Array.from(el.children) as HTMLElement[]) { s.style.cssText = ""; s.classList.remove("half"); }
    };
    const inner = () => { const c = getComputedStyle(el); return el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); };

    const decide = () => {
      width = el.clientWidth;
      reset();
      if (!mq.matches) { el.style.height = ""; return; }
      if (!el.style.height) el.style.height = `${el.offsetHeight}px`; // keeps the scroll position while we measure
      const full = inner(), cols = full - GAP_X;
      const all = slots();
      el.classList.add("ready");
      const narrow = all.filter((s) => s.dataset.wide === undefined);
      for (const s of narrow) s.classList.add("half");
      const heights = SHARES.map((f) => { // each card at each possible width
        for (const s of narrow) s.style.width = `${cols * f}px`;
        return all.map((s) => s.offsetHeight);
      });
      const other = SHARES.map((f) => SHARES.findIndex((g) => Math.abs(f + g - 1) < 0.01));
      const sizes = SHARES.map((_, k) => all.map((s, i): Item => ({ h: [heights[k][i], heights[other[k]][i]], wide: s.dataset.wide !== undefined, cost: Number(s.dataset.cost) })));
      const best = bestLayout(sizes, GAP), { place, pad } = best;
      share = best.share;
      plan = new Map(all.map((s, i) => [s, place[i]]));
      all.forEach((s, i) => {
        const p = place[i];
        if (typeof p === "number") { s.style.width = `${cols * (p ? 1 - share : share)}px`; s.style.setProperty("--pad", `${pad[p]}px`); }
        else { s.classList.remove("half"); s.style.width = `${full}px`; }
      });
      position();
    };
    /** A card grew or shrank: the cards below it move, but no card changes its column. */
    const position = () => {
      if (!el.classList.contains("ready")) return;
      const c = getComputedStyle(el), left = parseFloat(c.paddingLeft), right = left + (inner() - GAP_X) * share + GAP_X;
      let y = parseFloat(c.paddingTop);
      const all = slots(), at = (s: HTMLElement) => plan.get(s) ?? "bottom";
      const put = (s: HTMLElement, x: number, top: number) => { s.style.left = `${x}px`; s.style.top = `${top}px`; return top + s.offsetHeight + GAP; };
      for (const s of all) if (at(s) === "top") y = put(s, left, y);
      const cols = [y, y];
      for (const s of all) { const p = at(s); if (typeof p === "number") cols[p] = put(s, p ? right : left, cols[p]); }
      y = Math.max(...cols);
      for (const s of all) if (at(s) === "bottom") y = put(s, left, y);
      el.style.height = `${y - GAP + parseFloat(c.paddingBottom)}px`;
    };

    decide();
    let touched = false; // fonts change the heights a little; after the reader's first tap no card may jump any more
    const touch = () => { touched = true; };
    el.addEventListener("pointerdown", touch, { once: true });
    void document.fonts?.ready.then(() => { if (!touched && el.isConnected) decide(); });
    const cards = new ResizeObserver(position);
    for (const s of el.children) cards.observe(s);
    const page = new ResizeObserver(() => { if (el.clientWidth !== width) decide(); });
    page.observe(el);
    return () => { cards.disconnect(); page.disconnect(); el.removeEventListener("pointerdown", touch); reset(); el.style.height = ""; };
  }, []);
  return <main className="paper board" ref={ref}>{children}</main>;
}
