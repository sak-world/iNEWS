"""Offline tests for the PARKED api-automation branch. No real API calls."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_providers
import edition_ai
import livewire_ai as lw

NOW = 1_800_000_000


def row(source, hours_ago, title, link="https://example.com/x"):
    return [source, NOW - int(hours_ago * 3600), title, link]


def fake_generate(job, prompt):
    n = prompt.count("\n")  # stories are numbered lines after header
    items = []
    for line in prompt.splitlines():
        if line[:2].rstrip(".").isdigit() and ". " in line:
            num = int(line.split(".")[0])
            items.append({"n": num, "title": f"சென்னை செய்தி {num}",
                          "summary": f"விவரம் {num} தெரிவிக்கப்பட்டுள்ளது. மேலதிக தகவல் விரைவில் வெளியாகும் என எதிர்பார்க்கப்படுகிறது."})
    return "fake", json.dumps({"items": items}, ensure_ascii=False)


SNAPSHOT = {"collected": NOW - 600, "wire": [], "rows": [
    row("HinduTamilTN", 0.5, "சென்னையில் புதிய மெட்ரோ ரயில் சேவை தொடக்கம்"),
    row("HinduTamilTN", 1, "மதுரையில் மழை வெள்ள எச்சரிக்கை"),
    row("GoogleNewsTN", 1.2, "சென்னையில் தங்கம் விலை உயர்வு"),          # price: reject
    row("GoogleNewsTN", 1.3, "சென்னை ராசி பலன் இன்று"),                 # astrology: reject
    row("GoogleNewsTN", 1.4, "மதுரை திரைப்படம் trailer வெளியீடு"),       # cinema: reject
    row("GoogleNewsTN", 1.5, "Chennai metro new service starts"),        # English: reject
    row("GoogleNewsTN", 1.6, "டெல்லியில் புதிய திட்டம் அறிவிப்பு"),       # no TN signal: reject
    row("HinduTamilTN", 2, "சென்னையில் புதிய மெட்ரோ ரயில் சேவை தொடக்கம்"),  # duplicate
    row("HinduTamilTN", 7, "சேலத்தில் பழைய செய்தி"),                      # >6h: reject
] + [row("HinduTamilTN", 4 + i * 0.1, f"திருச்சி செய்தி எண் {i}") for i in range(12)]}


class LiveWireRules(unittest.TestCase):
    def test_filtering_and_freshness(self):
        main, district = lw.build(now=NOW, snapshot=SNAPSHOT, generate=fake_generate)
        titles = " ".join(x["title"] for x in main + district)
        self.assertEqual(len(main), 10)          # 2 fresh + 8 fill from 3-6h
        self.assertLessEqual(len(district), 10)
        for banned in ("தங்கம்", "ராசி பலன்", "trailer", "Chennai metro", "டெல்லி", "பழைய"):
            self.assertNotIn(banned, titles + json.dumps(main, ensure_ascii=False)
                             .replace("சென்னை செய்தி", ""))
        # newest first, original times preserved (<= now, >= now-6h)
        from email.utils import parsedate_to_datetime
        stamps = [parsedate_to_datetime(x["published"]).timestamp() for x in main]
        self.assertEqual(stamps, sorted(stamps, reverse=True))
        self.assertTrue(all(NOW - 6 * 3600 <= s <= NOW for s in stamps))
        # district dedup: zero overlap by link+id, district field present
        self.assertFalse({x["id"] for x in main} & {x["id"] for x in district})
        self.assertTrue(all("district" in x for x in district))

    def test_fewer_than_ten_allowed(self):
        snap = {"collected": NOW, "wire": [], "rows": SNAPSHOT["rows"][:2]}
        main, _ = lw.build(now=NOW, snapshot=snap, generate=fake_generate)
        self.assertEqual(len(main), 2)

    def test_summary_must_not_repeat_title(self):
        def bad(job, prompt):
            return "fake", json.dumps({"items": [
                {"n": 1, "title": "சென்னை செய்தி", "summary": "சென்னை செய்தி"}]},
                ensure_ascii=False)
        with self.assertRaises(ValueError):
            lw.summarise([{"title": "சென்னையில் செய்தி"}], bad)

    def test_stale_snapshot_uses_pool(self):
        snap = {"collected": NOW - 3600, "wire": [], "rows": []}
        pool = {"items": [{"source": "HinduTamilTN", "title": "சேலத்தில் புதிய திட்டம்",
                           "link": "https://example.com/y",
                           "published": "Fri, 01 Jan 2027 22:00:00 GMT"}]}
        cands = lw.load_candidates(NOW, snapshot=snap, pool=pool)
        self.assertEqual(len(cands), 1)


class ProviderChain(unittest.TestCase):
    def setUp(self):
        for k in ai_providers.KEY_ENV.values():
            os.environ.pop(k, None)

    def test_no_key_keeps_previous(self):
        with self.assertRaises(ai_providers.ProviderError):
            ai_providers.generate("livewire", "x", log=lambda *a: None)

    def test_fallback_order(self):
        os.environ["GEMINI_API_KEY"] = os.environ["GROQ_API_KEY"] = "test-only"
        calls = []
        def transport(provider, model, prompt):
            calls.append(provider)
            if provider == "gemini":
                raise RuntimeError("429")
            return "ok"
        provider, text = ai_providers.generate("livewire", "x",
                                               transport=transport, log=lambda *a: None)
        self.assertEqual((provider, calls), ("groq", ["gemini", "groq"]))

    def test_edition_uses_different_gemini_model(self):
        self.assertNotEqual(ai_providers.MODELS[("livewire", "gemini")],
                            ai_providers.MODELS[("edition", "gemini")])


class EditionRules(unittest.TestCase):
    def test_validation(self):
        good = {"top5": ["அ"] * 5, "watch": ["ஆ"], "stories": [
            {"category": "தமிழ்நாடு", "headline": f"சென்னை செய்தி {i}",
             "bullets": ["காலை 6:00 AM தொடக்கம்"]} for i in range(60)]}
        self.assertEqual(edition_ai.validate_edition(good), [])
        bad = json.loads(json.dumps(good))
        bad["stories"] = bad["stories"][:59]
        bad["stories"][0]["bullets"] = ["https://example.com 6:00"]
        errors = edition_ai.validate_edition(bad)
        self.assertTrue(any("60" in e for e in errors))
        self.assertTrue(any("link" in e for e in errors))
        self.assertTrue(any("AM/PM" in e for e in errors))

    def test_archive_rewrites(self):
        html = '<a href="district/?direction=north">x</a><a href="panchangam/">y</a>'
        out = edition_ai.archive_rewrites(html, "2027-01-02")
        self.assertIn("district/2027-01-02.html?direction=north", out)
        self.assertIn("../../tn-ta/panchangam/", out)


if __name__ == "__main__":
    unittest.main()
