"use client";
import type { Card, HomePayload, NoCard } from "@/lib/types";
import { AskBox, YouAsked } from "./Asked";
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

function OneCard({ card, wide }: { card: Card | NoCard; wide: boolean }) {
  if (card.id === null) {
    return <section className="card span-12"><span className="label">{card.name}</span><p>This one comes with the next edition.</p></section>;
  }
  const c = card as Card;
  switch (c.key) {
    case "vocabulary": return <Vocabulary card={c} span={wide ? 12 : 7} />;
    case "story": return <ReadAloud card={c} span={wide ? 12 : 5} />;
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
  const there = new Set(H.cards.filter((c) => c.id !== null).map((c) => c.key));
  const pair = there.has("vocabulary") && there.has("story"); // these two share a row on a wide screen
  return (
    <>
      <Masthead />
      <Days />
      {problem ? <div className="load-warn" role="alert">⚠️ {problem}</div> : null}
      <main className="paper">
        <Welcome />
        {H.day === H.today ? <Revise /> : null}
        <YouAsked />
        {H.cards.map((c) => <OneCard key={`${c.key}${c.id}`} card={c} wide={!pair} />)}
        {H.day === H.today ? <AskBox /> : null}
        {H.day ? null : <p className="card span-12">The first edition arrives tonight. Come back tomorrow!</p>}
      </main>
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
