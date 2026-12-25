// Shapes of the FastAPI JSON (backend/readout/reader.py, revision.py, categories/). Only what the page reads.

export type Mood = "happy" | "proud" | "worried" | "shocked" | "smug";
export type Who = "pixel" | "zara";

export interface MCQ { type: "mcq"; q: string; options: string[]; answer: number; why: string }
export interface FillBlank { type: "blank"; q: string; answer: string; accept: string[]; why: string }
export type Question = MCQ | FillBlank;

export interface SpotWrong { sentence: string; wrong: string; fix: string; why: string }
export interface GlossEntry { pos: string; meaning: string }

export interface Panel {
  scene: string;
  caption?: string;
  lines: { who: Who; text: string }[];
  mood: Partial<Record<Who, Mood>>;
  prop?: string;
  sfx?: string;
  action: string;
  actor?: Who;
}

export interface WordHelp { word: string; meaning: string }
export interface ReadAudio { src: string; sentences: [number, number][]; sentenceOf: number[]; weights: number[]; broken?: boolean }
export interface Media { clips: Record<string, string>; say: Record<string, string>; read: ReadAudio | null }

export interface Stored {
  score: number; result: "missed" | "close" | "correct" | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  answer: any; feedback: any; grader: string | null;
}

interface CardOf<K extends string, C, H> {
  key: K; name: string; scored: boolean; id: number; content: C; help: H | null;
  parts: Record<string, number>; media: Media; answers: Record<string, Stored>;
}
export type VocabularyCard = CardOf<"vocabulary", {
  word: string; part_of_speech: string; ipa: string; say_it: string; meaning: string; examples: string[];
  synonyms: string[]; opposites: string[]; sentence_prompt: string;
}, { meaning: string; hint: string; examples: string[] }>;
export type StoryCard = CardOf<"story", {
  title: string; text: string; tricky_words: string[]; glossary: Record<string, GlossEntry>;
}, { gist: string; tricky_words: WordHelp[] }>;
export type PuzzlesCard = CardOf<"puzzles", {
  word_search: { word: string; clue: string }[]; grid_size: number; quiz: Question[]; spot_the_wrong_word: SpotWrong[];
  grid: string[][]; words: string[];
}, { words: WordHelp[] }>;
export type ComicCard = CardOf<"comic", { title: string; word: string; panels: Panel[] }, { joke: string }>;
export type TechCard = CardOf<"tech_word", {
  term: string; topic: string; expansion: string; one_liner: string; analogy: string; in_a_sentence: string;
  animation: string; labels: string[]; steps: { label: string; caption: string }[]; quiz: MCQ[];
}, { meaning: string; analogy: string }>;
export type InterviewCard = CardOf<"interview", {
  topic: string; question: string; difficulty: "easy" | "medium" | "hard"; hint: string;
}, { question: string; hint: string }>;
export type PaperCard = CardOf<"research_paper", {
  no: number; paper: string; year: number; link: string; problem: string; idea: string; impact: string; fun_fact: string;
}, { gist: string }>;
export type IdiomCard = CardOf<"idiom", {
  idiom: string; meaning: string; sounds_like: string; when: string; examples: string[]; quiz: MCQ[];
}, { meaning: string; examples: string[] }>;
export type ConversationCard = CardOf<"conversation", {
  title: string; a: string; b: string; lines: { who: "a" | "b"; text: string }[]; phrases: { phrase: string; meaning: string }[]; quiz: MCQ[];
}, { gist: string; phrases: WordHelp[] }>;
export type MistakeCard = CardOf<"mistake", {
  wrong: string; right: string; rule: string; trick: string; examples: string[]; quiz: MCQ[];
}, { rule: string; trick: string }>;
export type FactCard = CardOf<"curious_fact", { title: string; text: string; try_this: string }, { gist: string }>;
export type Card = VocabularyCard | StoryCard | PuzzlesCard | TechCard | InterviewCard | PaperCard | ComicCard
  | IdiomCard | ConversationCard | MistakeCard | FactCard;
export interface NoCard { key: string; name: string; scored: boolean; id: null } // not made for that day

export type Lang = "none" | "hinglish" | "hindi" | "thai";
export interface User {
  id: number; email: string; name: string | null; username: string | null; avatar: string | null; is_owner: boolean; help_lang: Lang | null;
}
export interface Streak { current: number; today: boolean; best: number }
export interface Score { score: number; max: number; categories: Record<string, [number, number]> }
export interface DayItem { day: string; done: boolean; score: number | null; max: number | null }
export interface RevisionWord { id: number; meaning: string; sentence: string | null; help: string | null; first: string; letters: number }

export interface Inbox { waiting: { id: number; text: string }[]; left: number }
export interface Asked extends Inbox {
  answer: {
    question: string; content: { title: string; paragraphs: string[]; fun_fact: string | null } | null; help: { answer: string } | null;
  } | null; // content null: we could not answer it
}

export interface HomePayload {
  ok: true; user: User; today: string | null; local: string; day: string | null; streak: Streak; cards: (Card | NoCard)[]; days: DayItem[];
  score: Score | null; revision: { cards: RevisionWord[]; waiting: number; total: number };
  asked: Asked;
}
export interface AnswerReply extends Stored { ok: true; max: number; best: number; day_score: Score; streak: Streak }
export interface ReviseReply {
  ok: true; result: "missed" | "close" | "correct"; word: string; meaning: string; examples: string[]; days: number; streak: Streak;
}
export interface MePayload {
  ok: true; user: User; usage: Record<string, number>; caps: Record<string, number>;
  categories: { key: string; name: string; scored: boolean; on: boolean }[];
}
