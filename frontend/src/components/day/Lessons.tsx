"use client";
// The small lessons a reader can add from the profile: idiom, everyday conversation, common mistake, curious fact.
import type { ConversationCard, FactCard, IdiomCard, MistakeCard } from "@/lib/types";
import { Help, SpeakButton } from "./common";
import { Quiz } from "./Puzzles";

export function Idiom({ card }: { card: IdiomCard }) {
  const t = card.content;
  return (
    <section className="card c-idiom span-12" id="idiom">
      <span className="label">🧩 Idiom</span>
      <h2 className="term">{t.idiom}</h2>
      <div className="speak-row"><SpeakButton clip="idiom" className="btn btn-speak">🔊 Say it</SpeakButton></div>
      <p className="one-liner">{t.meaning}</p>
      <p className="analogy">😄 {t.sounds_like}</p>
      <ul className="say-list">
        {t.examples.map((e, i) => (
          <li key={i}><SpeakButton clip={`idiomEx${i}`} className="btn btn-small btn-ghost btn-speak" label={`Hear example ${i + 1}`}>🔊</SpeakButton><span>{e}</span></li>
        ))}
      </ul>
      <p><b>When to say it:</b> {t.when}</p>
      <Help card={card}>{card.help ? <><p>{card.help.meaning}</p><ul>{card.help.examples.map((e, i) => <li key={i}>{e}</li>)}</ul></> : null}</Help>
      <div className="quiz-box"><h3>Quick check</h3><Quiz card={card} qs={t.quiz} /></div>
    </section>
  );
}

export function Conversation({ card }: { card: ConversationCard }) {
  const t = card.content;
  return (
    <section className="card c-talk span-12" id="conversation">
      <span className="label">💬 Everyday conversation</span>
      <h2>{t.title}</h2>
      <div className="speak-row"><SpeakButton clip="talk" className="btn btn-speak">🔊 Listen to it all</SpeakButton></div>
      <ol className="talk">
        {t.lines.map((l, i) => (
          <li key={i} className={`talk-${l.who}`}>
            <b>{l.who === "a" ? t.a : t.b}</b>
            <span>{l.text}</span>
            <SpeakButton clip={`talk${i}`} className="btn btn-small btn-ghost btn-speak" label={`Hear line ${i + 1}`}>🔊</SpeakButton>
          </li>
        ))}
      </ol>
      <h3>Phrases to keep</h3>
      <dl className="phrases">{t.phrases.map((p) => <div key={p.phrase}><dt>{p.phrase}</dt><dd>{p.meaning}</dd></div>)}</dl>
      <Help card={card}>{card.help ? <><p>{card.help.gist}</p>
        <ul className="help-words">{card.help.phrases.map((p) => <li key={p.word}><b lang="en">{p.word}</b>: {p.meaning}</li>)}</ul></> : null}</Help>
      <div className="quiz-box"><h3>What would you say?</h3><Quiz card={card} qs={t.quiz} /></div>
    </section>
  );
}

export function Mistake({ card }: { card: MistakeCard }) {
  const t = card.content;
  return (
    <section className="card c-mistake span-12" id="mistake">
      <span className="label">🔧 Common mistake</span>
      <div className="fix">
        <p className="fix-wrong"><span aria-hidden="true">✗</span><span className="sr">Wrong: </span><s>{t.wrong}</s></p>
        <p className="fix-right"><span aria-hidden="true">✓</span><span className="sr">Right: </span><b>{t.right}</b>
          <SpeakButton clip="mistakeRight" className="btn btn-small btn-ghost btn-speak" label="Hear the right sentence">🔊</SpeakButton></p>
      </div>
      <p className="one-liner">{t.rule}</p>
      <p className="analogy">💡 {t.trick}</p>
      <ul className="say-list">
        {t.examples.map((e, i) => (
          <li key={i}><SpeakButton clip={`mistakeEx${i}`} className="btn btn-small btn-ghost btn-speak" label={`Hear example ${i + 1}`}>🔊</SpeakButton><span>{e}</span></li>
        ))}
      </ul>
      <Help card={card}>{card.help ? <><p>{card.help.rule}</p><p>💡 {card.help.trick}</p></> : null}</Help>
      <div className="quiz-box"><h3>Your turn</h3><Quiz card={card} qs={t.quiz} /></div>
    </section>
  );
}

export function Fact({ card }: { card: FactCard }) {
  const t = card.content;
  return (
    <section className="card c-fact span-12" id="curious_fact">
      <span className="label">🔭 Curious fact</span>
      <h2>{t.title}</h2>
      <div className="speak-row"><SpeakButton clip="fact" className="btn btn-small btn-ghost btn-speak">🔊 Listen</SpeakButton></div>
      <p>{t.text}</p>
      <Help card={card}><p>{card.help?.gist}</p></Help>
      <p className="funfact"><b>Try this!</b> {t.try_this}</p>
    </section>
  );
}
