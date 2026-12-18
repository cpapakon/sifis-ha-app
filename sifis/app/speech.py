"""Make text easy for a text-to-speech voice to say.

The Greek voice Sifis uses reads digits in Greek ("1" comes out as "ένα"), and
voices stumble on emoji and markdown. So before speaking: numbers become
English words, emoji and markdown symbols are dropped. Text messages are not
touched; this is only for what gets spoken.
"""

import re

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
         "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
         "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = [(1_000_000_000, "billion"), (1_000_000, "million"), (1000, "thousand")]
_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth",
            "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U0001F1E6-\U0001F1FF\u2600-\u27BF\u2B00-\u2BFF"
    "\u2300-\u23FF\uFE0F\u200D\u20E3]+")


def number_words(n):
    """0 <= n < 10**12 as English words, e.g. 1205 -> 'one thousand two hundred five'."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else " " + number_words(rest))
    for size, name in _SCALES:
        if n >= size:
            rest = n % size
            return number_words(n // size) + " " + name + ("" if rest == 0 else " " + number_words(rest))
    return str(n)


def _ordinal(n):
    words = number_words(n).split(" ")
    last = words[-1]
    if last in _ORDINAL:
        words[-1] = _ORDINAL[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def _digits(s):
    return " ".join(_ONES[int(d)] for d in s)


def _time(m):
    h, mins = int(m.group(1)), m.group(2)
    if mins == "00":
        return number_words(h)
    if mins.startswith("0"):
        return f"{number_words(h)} oh {_ONES[int(mins[1])]}"
    return f"{number_words(h)} {number_words(int(mins))}"


def _number(m):
    return _number_parts(m.group(1), m.group(2), m.group(3))


def _number_parts(sign, whole, frac):
    if len(whole) > 12:
        return sign + _digits(whole)
    words = number_words(int(whole))
    if frac:
        words += " point " + _digits(frac)
    if sign:
        words = "minus " + words
    return words


def speakable(text, greek_voice=False):
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"[*_#`]+", "", text)                     # markdown
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)          # 1,200 -> 1200
    text = re.sub(r"\s*°\s*C\b", " degrees Celsius", text)
    text = re.sub(r"\s*°\s*(?:F\b)?", " degrees", text)
    text = re.sub(r"(?<=\d)\s*%", " percent", text)
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", _time, text)    # 7:30 -> seven thirty
    text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: _ordinal(int(m.group(1)))
                  if len(m.group(1)) <= 12 else m.group(1), text)
    text = re.sub(r"(?:(?<=\s)|^)(-)?(\d+)(?:\.(\d+))?", _number, text)
    text = re.sub(r"(\d+)(?:\.(\d+))?",                    # digits glued to other text
                  lambda m: " " + _number_parts("", m.group(1), m.group(2)) + " ", text)
    text = re.sub(r" +([.,;:!?])", r"\1", text)
    if greek_voice:
        text = _split_ands(text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _split_ands(text):
    """The Greek voice slurs "and" (heard as "at") and runs the words around it together.

    Measured with the speech check: one fact per sentence comes through clean, so a
    clause joined by ", and" or "and it/that/there" becomes a new sentence, and any
    other "and" is spelled "ahnd", which the voice says as a clear "and".
    """
    cap = lambda m: ". " + m.group(1).upper()
    pron = r"(?:it|it's|that|there|then|I|I'll|I've|I'm|you|we|they|he|she|this|these)\b"
    # ", and the ..." starts a clause; "A, B, and C" is a list and is left alone
    text = re.sub(r"\s*[,;]\s+and\s+(?=(?:the\b|" + pron + r"))(\w)", cap, text, flags=re.IGNORECASE)
    text = re.sub(r"\s+and\s+(?=" + pron + r")(\w)", cap, text, flags=re.IGNORECASE)
    # "It is seventy two" lost its "is"; "It's seventy two" came through clean
    text = re.sub(r"\b([Ii])t is\b", r"\1t's", text)
    text = re.sub(r"\band\b", "ahnd", text)
    return re.sub(r"\bAnd\b", "Ahnd", text)
