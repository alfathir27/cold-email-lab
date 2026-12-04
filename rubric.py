"""Taste rubric for cold emails.

Every signal returns a raw score from 0 to 10. The total is the weighted
average of the raw scores, scaled to 0..100. With the default weights
(which sum to 100) the total is simply sum(weight * raw / 10).
"""

import csv
import io
import re

# key, label, rule, default weight
SIGNALS = [
    ("subject_length", "Subject length", "2 to 4 words scores 10, 5 to 6 scores 6, else 2", 20),
    ("one_idea", "One idea", "exactly one CTA phrase", 15),
    ("specificity", "Specificity", "mentions the trigger and one number or named detail", 20),
    ("banned_openers", "Banned openers", 'none of: "I hope this", "Hope you", "My name is", "I came across", "Quick question"', 15),
    ("ai_tells", "AI tells", 'none of: "delve", "leverage", "seamless", "elevate", "unlock", "in today\'s", em dash, "furthermore"', 10),
    ("reading_ease", "Reading ease", "average sentence under 18 words", 10),
    ("length", "Length discipline", "body under 90 words", 10),
]
SIGNAL_KEYS = [s[0] for s in SIGNALS]
DEFAULT_WEIGHTS = {s[0]: s[3] for s in SIGNALS}

EM_DASH = "—"
BANNED_OPENERS = ["i hope this", "hope you", "my name is", "i came across", "quick question"]
AI_TELLS = ["delve", "leverage", "seamless", "elevate", "unlock", "in today's", EM_DASH, "furthermore"]
# A sentence containing any of these counts as one call to action.
CTA_PHRASES = [
    "a call", "minute call", "short call", "quick call", "reply", "send you",
    "walkthrough", "open to", "book a", "grab time", "a chat", "calendar",
]
# Phrases the copy engine must never emit.
BANNED_COPY = [EM_DASH, "i hope this finds you well", "circle back", "touch base",
               "synergy", "best-in-class", "cutting-edge"]

_I_FORMS = {"I", "I'm", "I'll", "I've", "I'd"}


def _norm(text):
    return (text or "").lower().replace("’", "'")


def word_count(text):
    return len((text or "").split())


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p for p in parts if p.strip()]


def find_phrases(text, phrases):
    """Return the phrases (from `phrases`) present in text, case-insensitive."""
    t = _norm(text)
    return [p for p in phrases if p in t]


def is_cta_sentence(sentence):
    s = _norm(sentence)
    return any(p in s for p in CTA_PHRASES)


def count_ctas(body):
    return sum(1 for s in split_sentences(body) if is_cta_sentence(s))


def _clean_trigger(trigger):
    return " ".join((trigger or "").split()).strip().rstrip(".!?;:, ")


def mentions_trigger(text, trigger):
    t = _norm(_clean_trigger(trigger))
    return bool(t) and t in _norm(" ".join((text or "").split()))


def has_detail(text):
    """A digit, or a capitalised word that is not the first word of its sentence."""
    if re.search(r"\d", text or ""):
        return True
    for sentence in split_sentences(text):
        tokens = re.findall(r"[A-Za-z][\w&'’.-]*", sentence)
        for tok in tokens[1:]:
            tok = tok.rstrip(".")
            if tok[:1].isupper() and tok.replace("’", "'") not in _I_FORMS:
                return True
    return False


def detail_outside_trigger(body, trigger):
    t = _clean_trigger(trigger)
    rest = " ".join((body or "").split())
    if t:
        rest = re.sub(re.escape(t), " ", rest, flags=re.IGNORECASE)
    return has_detail(rest)


# ---- individual signals (each returns 0..10) ----

def score_subject_length(subject):
    n = word_count(subject)
    if 2 <= n <= 4:
        return 10
    if 5 <= n <= 6:
        return 6
    return 2


def score_one_idea(body):
    return 10 if count_ctas(body) == 1 else 0


def score_specificity(body, trigger):
    return 10 if mentions_trigger(body, trigger) and detail_outside_trigger(body, trigger) else 0


def score_banned_openers(subject, body):
    return 0 if find_phrases(f"{subject}\n{body}", BANNED_OPENERS) else 10


def score_ai_tells(subject, body):
    return 0 if find_phrases(f"{subject}\n{body}", AI_TELLS) else 10


def average_sentence_words(body):
    sentences = split_sentences(body)
    if not sentences:
        return 0.0
    return word_count(body) / len(sentences)


def score_reading_ease(body):
    if not split_sentences(body):
        return 0
    return 10 if average_sentence_words(body) < 18 else 0


def score_length(body):
    return 10 if word_count(body) < 90 else 0


def score_email(subject, body, trigger):
    return {
        "subject_length": score_subject_length(subject),
        "one_idea": score_one_idea(body),
        "specificity": score_specificity(body, trigger),
        "banned_openers": score_banned_openers(subject, body),
        "ai_tells": score_ai_tells(subject, body),
        "reading_ease": score_reading_ease(body),
        "length": score_length(body),
    }


def parse_weights(raw):
    weights = dict(DEFAULT_WEIGHTS)
    if isinstance(raw, dict):
        for k in SIGNAL_KEYS:
            if k in raw:
                try:
                    v = float(raw[k])
                except (TypeError, ValueError):
                    continue
                if v == v:  # not NaN
                    weights[k] = min(max(v, 0.0), 1000.0)
    return weights


def total(scores, weights=None):
    weights = weights or DEFAULT_WEIGHTS
    wsum = sum(weights[k] for k in SIGNAL_KEYS)
    if wsum <= 0:
        return 0.0
    points = sum(weights[k] * scores[k] / 10 for k in SIGNAL_KEYS)
    return round(points * 100 / wsum, 1)


def weakest_signal(score_list, weights=None, exclude=()):
    """Signal losing the most weighted points across all variants, or None."""
    weights = weights or DEFAULT_WEIGHTS
    best, best_loss = None, 0.0
    for k in SIGNAL_KEYS:
        if k in exclude:
            continue
        loss = sum(weights[k] * (10 - s[k]) / 10 for s in score_list)
        if loss > best_loss + 1e-9:
            best, best_loss = k, loss
    return best


CSV_COLUMNS = ["rank", "id", "angle", "subject", "body", "word_count", "cta_count",
               *SIGNAL_KEYS, "total"]


def to_csv(variants):
    """One row per scored variant; signal columns hold the raw 0..10 score."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for v in variants:
        w.writerow([v["rank"], v["id"], v["angle"], v["subject"], v["body"],
                    v["word_count"], v["cta_count"],
                    *[v["scores"][k] for k in SIGNAL_KEYS], v["total"]])
    return buf.getvalue()
