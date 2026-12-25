import type { Lang } from "./types";

/** Help languages. `help` is the line on the button, in the reader's own language; `code` tells the browser what it is. */
export const LANGS: Record<Exclude<Lang, "none">, { name: string; own: string; help: string; code: string }> = {
  hinglish: { name: "Hinglish", own: "Hindi in English letters", help: "Hinglish mein samjho", code: "hi-Latn" },
  hindi: { name: "Hindi", own: "हिन्दी", help: "हिन्दी में समझें", code: "hi" },
  thai: { name: "Thai", own: "ไทย", help: "ดูคำอธิบายภาษาไทย", code: "th" },
};
export const LANG_CHOICES: { key: Lang; name: string; own: string }[] = [
  { key: "none", name: "English only", own: "No help in another language" },
  ...(Object.keys(LANGS) as (keyof typeof LANGS)[]).map((key) => ({ key, name: LANGS[key].name, own: LANGS[key].own })),
];
