"""Spoken scripts for text-to-speech.

The page shows `text`; the voice reads `speak`. Phonon reads digits, symbols and
acronyms poorly ("23", "2017", "10%", "GPUs"), so a spoken script must have every
number written out in words ("twenty three", "twenty seventeen") and acronyms
spelled the way they should sound ("G P Us", "K V cache").

`spoken(text)` builds such a script; `check_spoken(s)` rejects one that still
contains digits or symbols; `sentences()` splits text the same way on both sides,
so display sentence i and spoken sentence i line up (used to highlight words
while the audio plays).
"""

from __future__ import annotations

import re

ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")]
ORD = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
       "nine": "ninth", "twelve": "twelfth"}

# Acronyms said as a word; every other ALL-CAPS token of 2-6 letters is spelled out.
SAY_AS_WORD = {"NASA", "RAG", "JSON", "SQL", "LASER", "RADAR", "SCUBA", "UNESCO", "UNICEF", "NATO",
               "COVID", "OK", "ISRO", "PIN", "GIF", "WIFI", "LOL"}
PRONOUNCE = {"JSON": "jason", "SQL": "sequel", "GIF": "gif", "WIFI": "wifi", "OK": "okay",
             "AI": "A I", "I/O": "I O"}
YEAR_CUES = {"in", "since", "by", "from", "until", "till", "year", "around", "circa", "before", "after",
             "of", "during", "early", "late", "mid", "summer", "winter", "spring", "autumn"}
UNITS = {"km": "kilometre", "kg": "kilogram", "cm": "centimetre", "mm": "millimetre", "ml": "millilitre",
         "m": "metre", "g": "gram", "l": "litre", "KB": "kilobyte", "MB": "megabyte", "GB": "gigabyte",
         "TB": "terabyte", "GHz": "gigahertz", "MHz": "megahertz", "mph": "mile per hour", "kmph": "kilometre per hour",
         "ms": "millisecond", "s": "second", "h": "hour", "min": "minute", "°C": "degree Celsius", "°F": "degree Fahrenheit"}
SENT_END = re.compile(r"[.!?][\"”’')\]]*$")
FORBIDDEN = re.compile(r"[0-9%$₹€£#*_/\\<>{}\[\]|~^=+@&]")


def cardinal(n: int) -> str:
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return ONES[n // 100] + " hundred" + ("" if rest == 0 else " " + cardinal(rest))
    for size, name in SCALES:
        if n >= size:
            rest = n % size
            return cardinal(n // size) + " " + name + ("" if rest == 0 else " " + cardinal(rest))
    raise ValueError(n)


def ordinal(n: int) -> str:
    words = cardinal(n).split(" ")
    last = words[-1]
    if last in ORD:
        words[-1] = ORD[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def year(n: int) -> str:
    """2017 -> twenty seventeen, 2005 -> two thousand five, 1900 -> nineteen hundred."""
    if 2000 <= n <= 2009:
        return cardinal(n)
    hi, lo = divmod(n, 100)
    if lo == 0:
        return cardinal(hi) + " hundred"
    return cardinal(hi) + " " + (("oh " + ONES[lo]) if lo < 10 else cardinal(lo))


def _int(s: str) -> int:
    return int(s.replace(",", ""))


def _decimal(s: str) -> str:
    whole, _, frac = s.partition(".")
    return cardinal(_int(whole)) + " point " + " ".join(ONES[int(d)] for d in frac)


def _money(sym: str, amount: str) -> str:
    unit, sub = {"$": ("dollar", "cent"), "₹": ("rupee", "paisa"), "€": ("euro", "cent"),
                 "£": ("pound", "penny")}[sym]
    whole, _, frac = amount.partition(".")
    w = _int(whole)
    out = f"{cardinal(w)} {unit}{'' if w == 1 else 's'}"
    if frac and int(frac):
        c = int(frac.ljust(2, "0")[:2])
        plural = {"cent": "cents", "paisa": "paise", "penny": "pence"}[sub]
        out += f" and {cardinal(c)} {sub if c == 1 else plural}"
    return out


def _acronym(m: re.Match) -> str:
    word, plural = m.group(1), m.group(2) or ""
    if word in PRONOUNCE:
        return PRONOUNCE[word] + plural
    if word in SAY_AS_WORD:
        return word.lower() + plural
    return " ".join(word) + plural


def spoken(text: str) -> str:
    """Turn display text into a script Phonon reads naturally."""
    s = text
    s = re.sub(r"\be\.g\.", "for example", s)
    s = re.sub(r"\bi\.e\.", "that is", s)
    s = re.sub(r"\bvs\.?(?=\s)", "versus", s)
    s = re.sub(r"\betc\.", "and so on.", s)
    s = s.replace("&", " and ").replace("—", ", ").replace("–", " to ").replace("…", "...")
    s = re.sub(r"[*_#`]", "", s)
    def unit(m: re.Match) -> str:
        name = UNITS[m.group(2)]
        if m.group(1) != "1":
            head, _, tail = name.partition(" ")
            name = head + "s" + (" " + tail if tail else "")
        return f"{m.group(1)} {name}"

    s = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s?(" + "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)) + r")(?![\w°])", unit, s)
    s = re.sub(r"([$₹€£])\s?(\d[\d,]*(?:\.\d+)?)", lambda m: _money(m.group(1), m.group(2)), s)
    s = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s?%", lambda m: (_decimal(m.group(1)) if "." in m.group(1)
                                                         else cardinal(_int(m.group(1)))) + " percent", s)
    s = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: cardinal(int(m.group(1))) + " " + (
        "o'clock" if m.group(2) == "00" else ("oh " + ONES[int(m.group(2))]) if m.group(2)[0] == "0"
        else cardinal(int(m.group(2)))), s)
    s = re.sub(r"\b(\d[\d,]*)(st|nd|rd|th)\b", lambda m: ordinal(_int(m.group(1))), s)
    s = re.sub(r"\b(\d+)\s?-\s?(\d+)\b", lambda m: f"{m.group(1)} to {m.group(2)}", s)
    s = re.sub(r"\b\d[\d,]*\.\d+\b", lambda m: _decimal(m.group(0)), s)

    def num(m: re.Match) -> str:
        raw = m.group(0)
        n = _int(raw)
        before = s[: m.start()].split()
        prev = before[-1].lower().strip("(\"'“") if before else ""
        if "," not in raw and 1100 <= n <= 2099 and (prev in YEAR_CUES or re.match(r"^\s*[,.;:)]|$", s[m.end():])):
            return year(n)
        return cardinal(n)

    s = re.sub(r"\b\d[\d,]*\b", num, s)
    s = re.sub(r"\b([A-Z]{2,6}|I/O)(s?)\b", _acronym, s)
    s = re.sub(r"[ \t]+", " ", s).replace(" ,", ",").strip()
    return s


def check_spoken(s: str) -> None:
    bad = sorted(set(FORBIDDEN.findall(s)))
    if bad:
        raise ValueError(f"spoken text must spell out numbers and symbols, found {' '.join(bad)!r}")
    if len(s) > 4000:
        raise ValueError("spoken text is too long for one request (max 4000 characters)")


def sentence_ids(words: list[str]) -> list[int]:
    """Sentence index for every whitespace-separated word."""
    ids, cur = [], 0
    for i, w in enumerate(words):
        ids.append(cur)
        if SENT_END.search(w) and i < len(words) - 1:
            cur += 1
    return ids


def sentences(text: str) -> list[str]:
    words = text.split()
    ids = sentence_ids(words)
    out: list[list[str]] = [[] for _ in range(ids[-1] + 1)] if ids else []
    for w, i in zip(words, ids):
        out[i].append(w)
    return [" ".join(x) for x in out]


_EDGE = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)


def strip_word(word: str) -> str:
    """A display word without the punctuation around it ('“Hello,' -> 'Hello'; keeps it's / state-of-the-art)."""
    return _EDGE.sub("", word)


def bare(word: str) -> str:
    """Lookup key for a story word: no edge punctuation, lower case (same key in Python and the page)."""
    return strip_word(word).lower()


def story_words(text: str) -> dict[str, str]:
    """Unique story words in order: key -> the first way it appears ('AI' stays upper case for the voice).
    Tokens without a letter (numbers, dashes) are left out."""
    out: dict[str, str] = {}
    for w in text.split():
        s = strip_word(w)
        if s and any(c.isalpha() for c in s):
            out.setdefault(s.lower(), s)
    return out
