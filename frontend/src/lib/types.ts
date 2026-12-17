// Shapes of the FastAPI JSON (backend/readout/schema.py + api.py). Only what the page reads.

export type Mood = "happy" | "proud" | "worried" | "shocked" | "smug";
export type Who = "pixel" | "zara";

export interface MCQ { type: "mcq"; q: string; options: string[]; answer: number; why: string }
export interface FillBlank { type: "blank"; q: string; answer: string; accept: string[]; why: string }
export type Question = MCQ | FillBlank;

export interface SpotWrong { sentence: string; wrong: string; fix: string; why: string }
export interface TechStep { label: string; caption: string }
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

export interface Edition {
  date: string;
  kind: "regular" | "lite" | "sunday";
  masthead: { edition_no: number; tagline: string; forecast: string; headline: string };
  word_wall: {
    word: string; part_of_speech: string; ipa: string; say_it: string; meaning: string; hinglish_hint: string;
    examples: string[]; synonyms: string[]; opposites: string[]; illustration: string;
    source: "lafzi" | "new"; overdue_days: number; sentence_prompt: string;
  };
  tech_word?: {
    term: string; expansion: string; one_liner: string; analogy: string; interview_line: string;
    animation: string; tokens: string[]; steps: TechStep[]; facts: string[];
  };
  interview?: { topic: string; difficulty: "easy" | "medium" | "hard"; question: string; hint: string; model_answer_count: number };
  read_aloud?: { title: string; kind: "story" | "news"; text: string; tricky_words: string[]; glossary: Record<string, GlossEntry> };
  puzzle: { word_search: { word: string; clue: string }[]; grid_size: number; quiz: Question[]; spot_the_wrong_word: SpotWrong[] };
  comic?: { title: string; panels: Panel[] };
  flashback: { series_no: number; paper: string; authors: string; year: number; paragraph: string; link: string; fun_fact: string };
  asked?: { wish: string; placement: "feature" | "tech_word" | "story"; title?: string; paragraphs: string[]; fun_fact?: string };
  curiosity: { queued: number };
  sunday?: { cover_title: string; cover_blurb: string; mega_quiz: MCQ[]; teacher_note: string; cover_image?: string };
}

export interface ReadAudio { src: string; sentences: [number, number][]; sentenceOf: number[]; weights: number[]; broken?: boolean }

export interface EditionPayload {
  ok: true;
  edition: Edition;
  stored: boolean;
  max: Record<string, number>;
  grid: string[][];
  words: string[];
  media: { read: ReadAudio | null; clips: Record<string, string>; cover: string | null };
  say: Record<string, string>;
  gloss: Record<string, GlossEntry>;
}

export interface StoredResponse {
  score: number | null; max: number | null; result: "missed" | "close" | "correct" | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  feedback: any; answer: any; graded_by: string | null; model_answer?: string[];
}

export interface Streak { current: number | null; best: number | null; yesterday: { score: number; max: number } | null }
export interface WeekDay { day: string; word: string; score: number; max: number; done: boolean }

export interface StatePayload {
  ok: true; date: string; stored: boolean; max: Record<string, number>;
  responses: Record<string, StoredResponse>;
  submitted: Summary | null;
  streak: Streak;
  week: WeekDay[] | null;
}

export interface Summary {
  date?: string; score: number; max: number; pct: number; badges: string[];
  streak: number | null; best_streak?: number | null; stored: boolean;
  words?: { correct: number; close: number; missed: number };
}

export interface User { id: number; email: string; name: string | null; username: string | null; avatar: string | null; is_owner: boolean }
export interface MePayload {
  ok: true; user: User; usage: Record<string, number>; caps: Record<string, number>;
  features: { wishes: boolean; word_bank: boolean };
}

export interface EditionListItem { date: string; kind: string; no: number; headline: string; word: string; term: string; sunday: boolean; stored: boolean }
