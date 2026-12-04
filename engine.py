"""Deterministic template copy engine.

Same inputs -> same six variants. The RNG is seeded from a SHA-256 hash of
the normalised inputs. `fixes` is a list of rubric signal keys; each one
applies a deterministic repair pass so that signal passes ("Rewrite stricter").
"""

import hashlib
import json
import random
import re

import rubric

TONES = ("direct", "warm", "blunt")
FIELDS = ("offer", "proof", "persona", "trigger")
REQUIRED = ("offer", "persona", "trigger")
MAX_FIELD = 300

_COPY_FIXES = [
    (re.compile(r"\s*—\s*"), ", "),
    (re.compile("–"), "-"),
    (re.compile(r"i hope this finds you well[.,!]?", re.I), ""),
    (re.compile(r"circle back", re.I), "follow up"),
    (re.compile(r"touch base", re.I), "talk"),
    (re.compile(r"synergy", re.I), "fit"),
    (re.compile(r"best-in-class", re.I), "proven"),
    (re.compile(r"cutting-edge", re.I), "modern"),
]

_AI_FIXES = [
    (re.compile(r"\bdelv\w*", re.I), "dig"),
    (re.compile(r"\bleverag\w*", re.I), "use"),
    (re.compile(r"\bseamless\w*", re.I), "smooth"),
    (re.compile(r"\belevat\w*", re.I), "raise"),
    (re.compile(r"\bunlock\w*", re.I), "open"),
    (re.compile(r"\bin today['’]s\b", re.I), "in the current"),
    (re.compile(r"\bfurthermore\b,?", re.I), "also"),
    (re.compile(r"\s*—\s*"), ", "),
]

BANK = {
    "direct": {
        "open": ["Saw the news: {trigger}.", "Noticed this on your side: {trigger}."],
        "bridge": ["That stage usually exposes one gap fast.", "That is usually when the cracks show."],
        "offer": ["What we do: {offer}.", "Short version: {offer}."],
        "proof": ["Recent result: {proof}.", "Proof: {proof}."],
        "cta": ["Worth a 15 minute call this week?", "Open to a short call this week?"],
        "soft": "Quick question about the change on your side.",
        "second_cta": "Or reply and I will send you a one-pager.",
    },
    "warm": {
        "open": ["Congrats on the news: {trigger}.", "Really glad to see this: {trigger}."],
        "bridge": ["Big step, and it usually brings new work with it.", "Exciting stage, and usually a busy one."],
        "offer": ["What we do, in one line: {offer}.", "A little about us: {offer}."],
        "proof": ["One recent result: {proof}.", "For context: {proof}."],
        "cta": ["Would a short call next week help?", "Happy to send you a 2 minute walkthrough if useful."],
        "soft": "Hope you are having a good week.",
        "second_cta": "Or I can send you a short write-up instead.",
    },
    "blunt": {
        "open": ["Saw it: {trigger}.", "Re: {trigger}."],
        "bridge": ["That stage breaks things.", "Most teams stall right after."],
        "offer": ["We fix that: {offer}.", "What we sell: {offer}."],
        "proof": ["Result: {proof}.", "Track record: {proof}."],
        "cta": ["Reply yes if you want the details.", "Open to a 10 minute call?"],
        "soft": "I came across your team this week.",
        "second_cta": "Or book a slot on my calendar.",
    },
}

ANGLES = ["trigger-first", "proof-first", "soft-open", "long-form", "double-ask", "persona-note"]

# Order in which repair passes run. Specificity runs before reading ease and
# length so the passes that trim text can respect what it added.
FIX_ORDER = ["banned_openers", "ai_tells", "one_idea", "specificity",
             "reading_ease", "length", "subject_length"]


class InputError(ValueError):
    pass


def clean(text):
    for rx, rep in _COPY_FIXES:
        text = rx.sub(rep, text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    return " ".join(text.split()).strip()


def normalize_inputs(raw):
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for f in FIELDS:
        v = raw.get(f, "")
        v = "" if v is None else str(v)
        v = " ".join(v.split())[:MAX_FIELD]
        out[f] = clean(v).rstrip(".!?;:, ").strip()
    tone = str(raw.get("tone") or "direct").lower().strip()
    out["tone"] = tone if tone in TONES else "direct"
    return out


def validate(inp):
    missing = [f for f in REQUIRED if not inp[f]]
    if missing:
        raise InputError("missing required field(s): " + ", ".join(missing))


def seed_for(inp):
    key = json.dumps([inp[f] for f in FIELDS] + [inp["tone"]], ensure_ascii=False)
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], 16)


def _sentence(text):
    text = text.strip()
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    if text[-1] not in ".!?":
        text += "."
    return text


# Subjects that say nothing about the prospect. No generated subject may be one.
PLACEHOLDER_SUBJECTS = ("one idea", "quick question", "intro", "hope you are well")

_STOP = {"a", "an", "the", "for", "to", "of", "on", "in", "at", "by", "and", "with", "from"}
_FILLER = {"just", "recently", "finally", "officially"}
_UNITS = {"%", "x", "days", "day", "weeks", "week", "hours", "hour", "minutes", "min",
          "months", "month", "years", "year", "k", "m", "pts", "points"}


def _tokens(text):
    words = [re.sub(r"[^\w&'%$.-]", "", w).strip(".") for w in text.split()]
    return [w for w in words if w]


def _trim_stops(words):
    while words and words[0].lower() in _STOP:
        words = words[1:]
    while words and words[-1].lower() in _STOP:
        words = words[:-1]
    return words


def _cap(words):
    text = " ".join(words)
    return text[0].upper() + text[1:] if text else text


def _phrase(text, max_words):
    """First `max_words` meaningful words of `text`, in order."""
    words = _tokens(text)
    while words and words[0].lower() in _FILLER:
        words = words[1:]
    if len(words) > max_words:
        words = [w for w in words if w.lower() not in ("a", "an", "the")]
    return _trim_stops(words[:max_words])


def short_subject(inp):
    """2-4 words lifted from the trigger (4 keeps subject_length at full score)."""
    words = _phrase(inp["trigger"], 4)
    if len(words) < 2:
        words = _tokens(inp["trigger"])[:4]
    if len(words) < 2:
        words = (words + _phrase(inp["offer"], 3))[:4]
    return _cap(words)


def proof_subject(inp):
    """2-4 words built around the most concrete metric in the proof, or None."""
    text = inp["proof"] or ""
    metric = None
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(seconds?|minutes?|hours?|days?|weeks?|%)", text, re.I):
        metric = (m.group(1), m.group(2).lower())
    if metric:
        num, unit = metric
        unit = {"second": "seconds", "seconds": "seconds", "minute": "minutes",
                "minutes": "minutes", "hour": "hours", "hours": "hours",
                "day": "days", "days": "days", "week": "weeks", "weeks": "weeks"}.get(unit, unit)
        return _cap([num, unit])
    words = _tokens(text)
    digit_idx = [i for i, w in enumerate(words) if re.search(r"\d", w)]
    if not digit_idx:
        return None
    idx = digit_idx[-1]
    end = idx + 1
    if end < len(words) and words[end].lower() in _UNITS:
        end += 1
    window = _trim_stops(words[idx:end])
    if len(window) < 2:
        window = _trim_stops(words[idx:idx + 3])
    if len(window) < 2:
        return None
    return _cap(window[:4])


def persona_phrase(inp, max_words):
    return " ".join(_phrase(inp["persona"], max_words)) or "your team"


def _base_variant(idx, angle, inp, rng):
    b = BANK[inp["tone"]]
    t, o, p, persona = inp["trigger"], inp["offer"], inp["proof"], inp["persona"]
    open_line = rng.choice(b["open"]).format(trigger=t)
    bridge = rng.choice(b["bridge"])
    offer = rng.choice(b["offer"]).format(offer=o)
    proof = rng.choice(b["proof"]).format(proof=p) if p else None
    cta = rng.choice(b["cta"])
    short = short_subject(inp)

    if angle == "trigger-first":
        subject = short
        sents = [open_line, bridge, offer, proof, cta]
    elif angle == "proof-first":
        subject = proof_subject(inp) or short
        sents = [proof, open_line, offer, cta] if proof else [offer, open_line, cta]
    elif angle == "soft-open":
        # Still the weak variant: the body opens with a banned phrase.
        subject = "About your team this week"
        sents = [b["soft"], bridge, offer, cta]
    elif angle == "long-form":
        subject = f"Thoughts on {t} and what comes next"
        sents = [
            f"Given the news ({t}), there is a real chance to leverage what you already have "
            "and turn it into steady pipeline without adding headcount or slowing the team down.",
            f"Here is what we do: {o}, and it fits around how your team already works "
            "so nothing has to change before you see the first results.",
            proof,
            cta,
        ]
    elif angle == "double-ask":
        subject = f"Two ideas for {persona_phrase(inp, 2)}"
        sents = [open_line, offer, proof, cta, b["second_cta"]]
    else:  # persona-note
        subject = f"For {persona_phrase(inp, 4)}"
        sents = [f"A note for {persona}, prompted by this: {t}.", bridge, offer, proof, cta]

    sents = [_sentence(s) for s in sents if s]
    return {"id": f"V{idx + 1}", "angle": angle, "subject": subject,
            "sentences": sents, "cta": cta, "open_line": open_line, "proof_line": proof}


# ---- repair passes ----

def _body(sents):
    return " ".join(sents)


def _split_long(s, limit=17):
    ws = s.split()
    if len(ws) <= limit:
        return [s]
    mid = len(ws) // 2
    cands = [i for i in range(3, len(ws) - 2)
             if ws[i - 1].endswith(",") or ws[i].lower() in ("and", "so", "but")]
    cut = min(cands, key=lambda i: (abs(i - mid), i)) if cands else mid
    a, b = ws[:cut], ws[cut:]
    if b[0].lower() in ("and", "so", "but"):
        b = b[1:]
    a_text = " ".join(a).rstrip(",;:") + "."
    b_text = " ".join(b)
    b_text = b_text[0].upper() + b_text[1:]
    return _split_long(a_text, limit) + _split_long(b_text, limit)


def _fix(v, key, inp, fixes):
    s = v["sentences"]
    trigger = inp["trigger"]
    if key == "banned_openers":
        s[:] = [x for x in s if not rubric.find_phrases(x, rubric.BANNED_OPENERS)]
    elif key == "ai_tells":
        for rx, rep in _AI_FIXES:
            s[:] = [rx.sub(rep, x) for x in s]
            v["subject"] = rx.sub(rep, v["subject"])
    elif key == "one_idea":
        s[:] = [x for x in s if not rubric.is_cta_sentence(x)] + [v["cta"]]
    elif key == "specificity":
        if not rubric.mentions_trigger(_body(s), trigger):
            s.insert(0, _sentence(v["open_line"]))
        if not rubric.detail_outside_trigger(_body(s), trigger):
            extra = v["proof_line"] if v["proof_line"] and rubric.has_detail(inp["proof"]) \
                else "Takes 15 minutes to see if it fits."
            pos = next((i for i, x in enumerate(s) if rubric.is_cta_sentence(x)), len(s))
            s.insert(pos, _sentence(extra))
    elif key == "reading_ease":
        s[:] = [part for x in s for part in _split_long(x)]
    elif key == "length":
        protect_detail = "specificity" in fixes
        i = len(s) - 1
        while rubric.word_count(_body(s)) >= 90 and i >= 0:
            x = s[i]
            keep = (rubric.is_cta_sentence(x) or rubric.mentions_trigger(x, trigger)
                    or (protect_detail and rubric.has_detail(x)))
            if not keep:
                s.pop(i)
            i -= 1
    elif key == "subject_length":
        if rubric.score_subject_length(v["subject"]) < 10:
            v["subject"] = short_subject(inp)
    # A banned opener or AI tell in the subject is a subject problem too.
    if key in ("banned_openers",) and rubric.find_phrases(v["subject"], rubric.BANNED_OPENERS):
        v["subject"] = short_subject(inp)


def generate(inp, fixes=()):
    """Return six unscored variants for normalised inputs."""
    rng = random.Random(seed_for(inp))
    fixes = [f for f in FIX_ORDER if f in fixes]
    out = []
    for idx, angle in enumerate(ANGLES):
        v = _base_variant(idx, angle, inp, rng)
        for key in fixes:
            _fix(v, key, inp, fixes)
        subject = clean(v["subject"])
        body = clean(_body(v["sentences"]))
        out.append({"id": v["id"], "angle": v["angle"], "subject": subject,
                    "body": body, "cta": clean(v["cta"])})
    return out


def score_variants(variants, inp, weights):
    scored = []
    for v in variants:
        scores = rubric.score_email(v["subject"], v["body"], inp["trigger"])
        scored.append({**v, "scores": scores, "total": rubric.total(scores, weights),
                       "word_count": rubric.word_count(v["body"]),
                       "cta_count": rubric.count_ctas(v["body"])})
    scored.sort(key=lambda x: (-x["total"], x["id"]))
    for rank, v in enumerate(scored, 1):
        v["rank"] = rank
        v["top"] = rank == 1
    return scored


def run(payload, rewrite=False):
    """Full pipeline used by the HTTP API. Raises InputError on bad input."""
    payload = payload if isinstance(payload, dict) else {}
    inp = normalize_inputs(payload)
    validate(inp)
    weights = rubric.parse_weights(payload.get("weights"))
    raw_fixes = payload.get("fixes")
    fixes = []
    if isinstance(raw_fixes, list):
        for f in raw_fixes:
            if f in rubric.SIGNAL_KEYS and f not in fixes:
                fixes.append(f)
    fixed = None
    if rewrite:
        current = score_variants(generate(inp, fixes), inp, weights)
        fixed = rubric.weakest_signal([v["scores"] for v in current], weights, exclude=fixes)
        if fixed:
            fixes.append(fixed)
    variants = score_variants(generate(inp, fixes), inp, weights)
    weakest = rubric.weakest_signal([v["scores"] for v in variants], weights, exclude=fixes)
    return {"inputs": inp, "weights": weights, "fixes": fixes, "fixed": fixed,
            "weakest": weakest, "variants": variants}
