import csv
import io
import json
import threading
import unittest
import urllib.error
import urllib.request

import engine
import rubric

PAYLOAD = {
    "offer": "we write post-purchase email flows for new Shopify stores",
    "proof": "lifted repeat orders 22% for Northwind Coffee",
    "persona": "Shopify founders",
    "trigger": "just launched a Shopify store",
    "tone": "direct",
}


def words(n, word="word"):
    return " ".join([word] * n)


class SubjectLength(unittest.TestCase):
    def test_boundaries(self):
        expected = {0: 2, 1: 2, 2: 10, 3: 10, 4: 10, 5: 6, 6: 6, 7: 2, 12: 2}
        for n, score in expected.items():
            with self.subTest(words=n):
                self.assertEqual(rubric.score_subject_length(words(n)), score)


class OneIdea(unittest.TestCase):
    def test_zero_one_two_ctas(self):
        self.assertEqual(rubric.score_one_idea("We fix onboarding. It works."), 0)
        self.assertEqual(rubric.score_one_idea("We fix onboarding. Open to a short call?"), 10)
        self.assertEqual(rubric.score_one_idea("Open to a short call? Or reply for a one-pager."), 0)

    def test_count(self):
        self.assertEqual(rubric.count_ctas("Worth a 15 minute call this week?"), 1)


class Specificity(unittest.TestCase):
    trigger = "hiring a second backend dev"

    def test_trigger_and_number_passes(self):
        body = "Saw this: hiring a second backend dev. We cut onboarding to 3 days."
        self.assertEqual(rubric.score_specificity(body, self.trigger), 10)

    def test_trigger_and_named_detail_passes(self):
        body = "Saw this: hiring a second backend dev. We did the same for Acme."
        self.assertEqual(rubric.score_specificity(body, self.trigger), 10)

    def test_trigger_only_fails(self):
        body = "Saw this: hiring a second backend dev. We can help with that."
        self.assertEqual(rubric.score_specificity(body, self.trigger), 0)

    def test_detail_without_trigger_fails(self):
        body = "Saw your news. We cut onboarding to 3 days for Acme."
        self.assertEqual(rubric.score_specificity(body, self.trigger), 0)

    def test_detail_inside_trigger_does_not_count(self):
        body = "Saw this: just launched a Shopify store. We can help."
        self.assertEqual(rubric.score_specificity(body, "just launched a Shopify store"), 0)

    def test_sentence_initial_capital_is_not_a_detail(self):
        self.assertFalse(rubric.has_detail("We help. It works. I think so."))


class BannedPhrases(unittest.TestCase):
    def test_each_banned_opener_detected(self):
        for phrase in ["I hope this", "Hope you", "My name is", "I came across", "Quick question"]:
            with self.subTest(phrase=phrase):
                self.assertEqual(rubric.score_banned_openers("Hi", phrase + " all is well."), 0)
        self.assertEqual(rubric.score_banned_openers("Quick question", "Clean body."), 0)
        self.assertEqual(rubric.score_banned_openers("Your store", "Saw your launch."), 10)

    def test_each_ai_tell_detected(self):
        for phrase in ["delve", "leverage", "seamless", "elevate", "unlock",
                       "in today's", "—", "furthermore", "In Today’s"]:
            with self.subTest(phrase=phrase):
                self.assertEqual(rubric.score_ai_tells("Hi", f"We {phrase} things."), 0)
        self.assertEqual(rubric.score_ai_tells("Hi", "We fix onboarding - fast."), 10)

    def test_generated_copy_never_contains_banned_copy(self):
        dirty = dict(PAYLOAD, offer="cutting-edge synergy — best-in-class, we circle back and touch base")
        for tone in engine.TONES:
            for fixes in ([], rubric.SIGNAL_KEYS):
                res = engine.run(dict(dirty, tone=tone, fixes=list(fixes)))
                for v in res["variants"]:
                    text = v["subject"] + " " + v["body"]
                    with self.subTest(tone=tone, id=v["id"], fixes=bool(fixes)):
                        self.assertEqual(rubric.find_phrases(text, rubric.BANNED_COPY), [])
                        self.assertNotIn("I hope this finds you well", text)


class ReadingAndLength(unittest.TestCase):
    def test_reading_ease_boundary(self):
        self.assertEqual(rubric.score_reading_ease(words(17) + "."), 10)
        self.assertEqual(rubric.score_reading_ease(words(18) + "."), 0)
        # two sentences averaging 17.5 -> pass, averaging 18 -> fail
        self.assertEqual(rubric.score_reading_ease(words(17) + ". " + words(18) + "."), 10)
        self.assertEqual(rubric.score_reading_ease(words(17) + ". " + words(19) + "."), 0)

    def test_length_boundary(self):
        self.assertEqual(rubric.score_length(words(89)), 10)
        self.assertEqual(rubric.score_length(words(90)), 0)


class Totals(unittest.TestCase):
    def test_default_weights_sum_to_100(self):
        self.assertEqual(sum(rubric.DEFAULT_WEIGHTS.values()), 100)

    def test_perfect_and_weighted(self):
        perfect = {k: 10 for k in rubric.SIGNAL_KEYS}
        self.assertEqual(rubric.total(perfect), 100.0)
        partial = dict(perfect, subject_length=6, one_idea=0)
        self.assertEqual(rubric.total(partial), 100 - 8 - 15)
        only = {k: 0 for k in rubric.SIGNAL_KEYS}
        self.assertEqual(rubric.total(partial, dict(only, one_idea=5)), 0.0)

    def test_weakest_signal(self):
        a = {k: 10 for k in rubric.SIGNAL_KEYS}
        b = dict(a, length=0, specificity=0)
        self.assertEqual(rubric.weakest_signal([a, b]), "specificity")
        self.assertEqual(rubric.weakest_signal([a, b], exclude=["specificity"]), "length")
        self.assertIsNone(rubric.weakest_signal([a, a]))


class Engine(unittest.TestCase):
    def test_six_variants_sorted_with_one_top(self):
        res = engine.run(PAYLOAD)
        vs = res["variants"]
        self.assertEqual(len(vs), 6)
        totals = [v["total"] for v in vs]
        self.assertEqual(totals, sorted(totals, reverse=True))
        self.assertEqual([v["top"] for v in vs], [True] + [False] * 5)

    def test_deterministic_regeneration(self):
        a = engine.run(PAYLOAD)
        b = engine.run(json.loads(json.dumps(PAYLOAD)))
        self.assertEqual(a, b)
        self.assertEqual(engine.seed_for(engine.normalize_inputs(PAYLOAD)),
                         engine.seed_for(engine.normalize_inputs(dict(PAYLOAD, offer=PAYLOAD["offer"] + "  "))))
        c = engine.run(dict(PAYLOAD, tone="blunt"))
        self.assertNotEqual([v["body"] for v in a["variants"]], [v["body"] for v in c["variants"]])

    def test_rewrite_fixes_weakest_signal(self):
        before = engine.run(PAYLOAD)
        weakest = before["weakest"]
        after = engine.run(dict(PAYLOAD, fixes=[]), rewrite=True)
        self.assertEqual(after["fixed"], weakest)
        self.assertIn(weakest, after["fixes"])
        self.assertTrue(all(v["scores"][weakest] == 10 for v in after["variants"]))
        self.assertGreaterEqual(sum(v["total"] for v in after["variants"]),
                                sum(v["total"] for v in before["variants"]))

    def test_repeated_rewrite_reaches_all_fixes(self):
        fixes = []
        for _ in range(len(rubric.SIGNAL_KEYS) + 1):
            res = engine.run(dict(PAYLOAD, fixes=fixes), rewrite=True)
            fixes = res["fixes"]
        for v in res["variants"]:
            self.assertEqual(v["total"], 100.0, v)
            self.assertEqual(v["cta_count"], 1)
            self.assertLess(v["word_count"], 90)

    def test_no_variant_subject_is_a_placeholder(self):
        for tone in engine.TONES:
            for fixes in ([], rubric.SIGNAL_KEYS):
                for v in engine.run(dict(PAYLOAD, tone=tone, fixes=list(fixes)))["variants"]:
                    with self.subTest(tone=tone, angle=v["angle"], fixes=bool(fixes)):
                        self.assertNotIn(v["subject"].lower().strip(" .!?"),
                                         engine.PLACEHOLDER_SUBJECTS)

    def test_proof_first_subject_contains_digit(self):
        for tone in engine.TONES:
            for fixes in ([], rubric.SIGNAL_KEYS):
                res = engine.run(dict(PAYLOAD, tone=tone, fixes=list(fixes)))
                v = next(v for v in res["variants"] if v["angle"] == "proof-first")
                with self.subTest(tone=tone, fixes=bool(fixes)):
                    self.assertRegex(v["subject"], r"\d")
                    self.assertTrue(2 <= len(v["subject"].split()) <= 4, v["subject"])

    def test_missing_required_field(self):
        with self.assertRaises(engine.InputError):
            engine.run(dict(PAYLOAD, trigger="  "))


class Csv(unittest.TestCase):
    def test_csv_shape(self):
        res = engine.run(PAYLOAD)
        rows = list(csv.reader(io.StringIO(rubric.to_csv(res["variants"]))))
        self.assertEqual(len(rows), 7)  # header + 6 variants
        self.assertEqual(rows[0], rubric.CSV_COLUMNS)
        for k in rubric.SIGNAL_KEYS:
            self.assertIn(k, rows[0])
        self.assertTrue(all(len(r) == len(rubric.CSV_COLUMNS) for r in rows))
        self.assertEqual([r[0] for r in rows[1:]], [str(i) for i in range(1, 7)])
        self.assertEqual(float(rows[1][-1]), res["variants"][0]["total"])


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        import app
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, obj):
        req = urllib.request.Request(self.base + path, data=json.dumps(obj).encode(),
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=5)

    def test_index_and_api(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as r:
            self.assertIn(b"Cold Email Lab", r.read())
        with self.post("/api/generate", PAYLOAD) as r:
            self.assertEqual(len(json.loads(r.read())["variants"]), 6)
        with self.post("/api/export", PAYLOAD) as r:
            self.assertTrue(r.headers["Content-Type"].startswith("text/csv"))
            self.assertEqual(len(r.read().decode().strip().splitlines()), 7)

    def test_bad_input_is_400(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/generate", {"offer": "x"})
        self.assertEqual(cm.exception.code, 400)
        cm.exception.close()


if __name__ == "__main__":
    unittest.main()
