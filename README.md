# Cold Email Lab

A local tool that writes six cold email variants and scores each one against a written rubric. It uses only the Python standard library, makes no network calls, and needs no API keys.

```
python3 app.py            # serves http://127.0.0.1:8772
python3 -m unittest -v    # runs test_rubric.py
```

## Why scoring beats taste debates

"I like B better" can't be checked, so the argument just goes in circles. A rubric turns that preference into rules anyone can read and argue with: subject length, one ask, a concrete detail, no stock openers. When two people disagree, they change a weight and the table re-sorts. Then the debate is about one number in one row, not about the whole email. Every rule is mechanical, so the same email gets the same score every time.

## Rubric

| Signal | Rule | Weight |
|---|---|---|
| Subject length | 2 to 4 words scores 10, 5 to 6 scores 6, else 2 | 20 |
| One idea | exactly one CTA phrase | 15 |
| Specificity | mentions the trigger and one number or named detail | 20 |
| Banned openers | none of: "I hope this", "Hope you", "My name is", "I came across", "Quick question" | 15 |
| AI tells | none of: "delve", "leverage", "seamless", "elevate", "unlock", "in today's", em dash, "furthermore" | 10 |
| Reading ease | average sentence under 18 words | 10 |
| Length discipline | body under 90 words | 10 |

How each signal is scored:

- Each signal gives a raw score from 0 to 10. Subject length can score 10, 6 or 2. Every other signal is pass (10) or fail (0).
- `total = sum(weight * raw / 10) * 100 / sum(weights)`, rounded to one decimal. With the default weights this is just the sum of points earned.
- **CTA phrase:** a sentence counts as one CTA if it contains any of `a call`, `minute call`, `short call`, `quick call`, `reply`, `send you`, `walkthrough`, `open to`, `book a`, `grab time`, `a chat`, `calendar`.
- **Specificity:** the trigger must appear verbatim (case-insensitive). The number or named detail must appear outside the trigger text. A named detail is a capitalised word that isn't the first word of its sentence and isn't "I".
- **Banned openers and AI tells** are checked anywhere in the subject and body, case-insensitive. Curly apostrophes are treated as straight ones.
- Words are counted by splitting on whitespace. Sentences are split after `.`, `!` or `?`.

The copy engine never outputs em dashes, "I hope this finds you well", "circle back", "touch base", "synergy", "best-in-class" or "cutting-edge". If any of these appear in your inputs, they are rewritten before the copy is built.

## UI

- Fill in offer, persona and trigger (required), plus proof (optional), and pick a tone: direct, warm or blunt. Click **Generate** (or press Ctrl+Enter).
- The table is sorted by total, and the top variant is marked **TOP**. Each signal cell shows the points earned out of its weight, with a small bar.
- **Weights** can be edited in the rubric table. Totals, sort order and the weakest signal are recalculated instantly in the browser.
- **Rewrite stricter** finds the weakest signal: the one losing the most weighted points across all six variants, skipping signals already fixed. It adds that signal to the fix list and regenerates. Every variant then gets a deterministic repair pass for that signal. Fixes stack, so pressing it repeatedly converges on 100.
- **Export CSV** downloads one row per variant.

## API contract

All bodies are JSON. Requests are limited to 64 KB, and each input field is capped at 300 characters.

`GET /api/rubric` returns `{"signals": [{"key", "label", "rule", "weight"}, ...]}`

`POST /api/generate` takes:

```json
{
  "offer": "we write post-purchase email flows for new Shopify stores",
  "proof": "lifted repeat orders 22% for Northwind Coffee",
  "persona": "Shopify founders",
  "trigger": "just launched a Shopify store",
  "tone": "direct",
  "fixes": [],
  "weights": {"subject_length": 20, "one_idea": 15, "specificity": 20,
              "banned_openers": 15, "ai_tells": 10, "reading_ease": 10, "length": 10}
}
```

`fixes` and `weights` are optional. The response looks like this:

```json
{
  "inputs": {...normalised...}, "weights": {...}, "fixes": ["..."],
  "fixed": null, "weakest": "subject_length",
  "variants": [
    {"rank": 1, "top": true, "id": "V2", "angle": "proof-first",
     "subject": "...", "body": "...", "cta": "...",
     "word_count": 34, "cta_count": 1,
     "scores": {"subject_length": 10, "one_idea": 10, "...": 10},
     "total": 100.0}
  ]
}
```

`POST /api/rewrite` takes the same body. It scores the current set, appends the weakest signal that isn't fixed yet to `fixes`, then regenerates. `fixed` in the response names the signal it just fixed, or `null` if nothing was left to fix.

`POST /api/export` takes the same body and returns `text/csv` with these columns: `rank, id, angle, subject, body, word_count, cta_count, subject_length, one_idea, specificity, banned_openers, ai_tells, reading_ease, length, total`. Signal columns hold the raw 0 to 10 score.

Errors come back as `{"error": "..."}` with status 400 (missing `offer`, `persona` or `trigger`, or bad JSON), 404 or 413.

## Determinism, and where an LLM fits

The copy engine (`engine.py`) is made of **deterministic templates**. It has six angles (trigger-first, proof-first, soft-open, long-form, double-ask, persona-note) and phrase banks for each tone. Phrase choices come from `random.Random` seeded with a SHA-256 hash of the normalised inputs and tone, so the same inputs always produce the same six variants. Some angles are deliberately flawed (a stock opener, two asks, a long subject) so the rubric has something to catch, and so Rewrite stricter has something to fix.

The rubric (`rubric.py`) doesn't depend on how the copy was written. An LLM version would replace `engine.generate()` with a model call that returns `{subject, body, cta}` six times. Scoring, ranking, weights, the weakest-signal search and CSV export would all stay the same. Rewrite stricter would then pass the name and rule of the weakest signal into the prompt instead of running a template repair pass.

## Files

- `app.py`: HTTP server (`http.server`), bound to 127.0.0.1:8772
- `engine.py`: input normalisation, seeded template generator, repair passes, scoring pipeline
- `rubric.py`: signals, weights, totals, weakest signal, CSV
- `static/index.html`: single-page UI with inline CSS and vanilla JS, works offline
- `test_rubric.py`: unittest suite covering rule boundaries, banned phrases, determinism, rewrite, CSV shape and HTTP
