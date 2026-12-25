"use client";
import type { Card, HomePayload, NoCard } from "@/lib/types";
import { AskBox, YouAsked } from "./Asked";
import { Board, Slot } from "./Board";
import { Clock } from "./Clock";
import { Comic } from "./Comic";
import { DayProvider, useDay } from "./context";
import { Interview } from "./Interview";
import { Conversation, Fact, Idiom, Mistake } from "./Lessons";
import { Paper } from "./Paper";
import { Puzzles } from "./Puzzles";
import { ReadAloud } from "./ReadAloud";
import { Revise } from "./Revise";
import { Tech } from "./Tech";
import { Days, Masthead, Welcome } from "./Top";
import { Vocabulary } from "./Vocabulary";

// Strips and boards that need the full width; and how much we mind giving it to a card that doesn't.
const WIDE = new Set(["puzzles", "tech_word", "comic"]);
const COST: Record<string, number> = { research_paper: 90, interview: 120, curious_fact: 130 };

function OneCard({ card }: { card: Card | NoCard }) {
  if (card.id === null) {
    return <section className="card"><span className="label">{card.name}</span><p>This one comes with the next edition.</p></section>;
  }
  const c = card as Card;
  switch (c.key) {
    case "vocabulary": return <Vocabulary card={c} />;
    case "story": return <ReadAloud card={c} />;
    case "puzzles": return <Puzzles card={c} />;
    case "idiom": return <Idiom card={c} />;
    case "conversation": return <Conversation card={c} />;
    case "mistake": return <Mistake card={c} />;
    case "curious_fact": return <Fact card={c} />;
    case "tech_word": return <Tech card={c} />;
    case "interview": return <Interview card={c} />;
    case "research_paper": return <Paper card={c} />;
    case "comic": return <Comic card={c} />;
  }
}

function Body() {
  const { H, problem } = useDay();
  return (
    <>
      <Masthead />
      <Clock />
      <Days />
      {problem ? <div className="load-warn" role="alert">⚠️ {problem}</div> : null}
      <Board key={H.cards.map((c) => c.key).join()}>
        <Slot wide><Welcome /></Slot>
        {H.day === H.today ? <Slot cost={60}><Revise /></Slot> : null}
        <Slot cost={80}><YouAsked /></Slot>
        {H.cards.map((c) => <Slot key={`${c.key}${c.id}`} wide={c.id !== null && WIDE.has(c.key)} cost={COST[c.key]}><OneCard card={c} /></Slot>)}
        {H.day === H.today ? <Slot cost={50}><AskBox /></Slot> : null}
        {H.day ? null : <Slot wide><p className="card">The first cards arrive soon. Come back tomorrow!</p></Slot>}
      </Board>
      <footer className="foot">
        <p>Each day stays open for 14 days. Your streak, scores and word list are kept.</p>
        <p><a href="/profile">Your profile</a> · <a href="#top">Back to top ↑</a></p>
      </footer>
    </>
  );
}

export default function Day({ initial }: { initial: HomePayload }) {
  return <DayProvider initial={initial}><Body /></DayProvider>;
}
