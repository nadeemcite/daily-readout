"use client";
import type { EditionPayload, MePayload } from "@/lib/types";
import { EditionProvider } from "./context";
import { Comic, Done, LoadWarn } from "./Finish";
import { Interview } from "./Interview";
import { Puzzles, Sunday } from "./Puzzles";
import { ReadAloud } from "./ReadAloud";
import { Asked, Flashback, Wish, WordWall } from "./Sections";
import { Tech } from "./Tech";
import { Masthead, SecNav } from "./Top";

export default function Edition({ payload, me }: { payload: EditionPayload; me: MePayload | null }) {
  const e = payload.edition;
  return (
    <EditionProvider P={payload} me={me}>
      <LoadWarn />
      <a className="skip" href="#word">Skip to today&apos;s word</a>
      <Masthead />
      <SecNav />
      <main className="paper">
        <Sunday />
        <WordWall />
        <Asked />
        <Tech />
        <Interview />
        <ReadAloud />
        <Puzzles />
        <Comic />
        <Flashback />
        <Done />
        <Wish />
      </main>
      <footer className="foot">
        <p>Roz ka Akhbaar · edition No. {e.masthead.edition_no} · made with code, crayons &amp; a little AI</p>
        <p><a href="/">All editions</a> · <a href="/profile">Your profile</a> · <a href="#top">Back to top ↑</a></p>
      </footer>
      <canvas id="confetti" aria-hidden="true" />
    </EditionProvider>
  );
}
