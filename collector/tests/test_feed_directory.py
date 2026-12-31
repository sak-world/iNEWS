import json
import socket
import unittest
from unittest.mock import patch
from email.utils import formatdate

import feed_directory as directory
import feed_health as health
from feeds import Busy, DISTRICTS, load_feeds


class DirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(directory.DIRECTORY.read_text())
        cls.by_id = {r["id"]: r for r in cls.rows}

    def test_inventory(self):
        self.assertGreaterEqual(len(self.rows), 302)
        self.assertEqual(len(self.by_id), len(self.rows))
        self.assertEqual(len({r["url"] for r in self.rows}), len(self.rows))
        self.assertEqual(sum(r["kind"] == "reference" for r in self.rows), 47)
        self.assertGreaterEqual(sum(r["kind"] == "rss" and r["language"] == "ta" for r in self.rows), 54)
        for key, district in DISTRICTS.items():
            self.assertEqual(self.by_id[key]["configured"], key)
            for prefix in ("GN-TA-", "GN-EN-", "GOV-DIST-", "PWR-DIST-"):
                self.assertEqual(self.by_id[prefix + key[-2:]]["district"], district["slug"])

    @unittest.skipUnless(directory.MASTER.exists(), "Local source document absent")
    def test_regenerate(self):
        text = directory.MASTER.read_text()
        built = directory.build(text, load_feeds())
        self.assertEqual(len(built), 302)
        self.assertEqual(len({directory.canonical(r["url"]) for r in built}), 302)
        with self.assertRaises(ValueError):
            directory.build(text.split("## 18.")[0], [])

    def test_repairs(self):
        for key, suffix in (("THIN-01", "/chennai"), ("LOCAL-02", "/tutynews"),
                            ("NDMA-01", "gov.in/")):
            self.assertTrue(self.by_id[key]["repaired"])
            self.assertTrue(self.by_id[key]["url"].endswith(suffix))
        self.assertTrue(self.by_id["LOCAL-01"]["url"].isascii())

    def test_query(self):
        self.assertEqual(directory.canonical("https://example.org/?q=சென்னை+x&hl=ta"),
                         directory.canonical("https://example.org/?hl=ta&q=சென்னை%20x"))

    def test_fresh_and_duplicates(self):
        now = 1700000000
        item = dict(title="பொள்ளாச்சியில் புதிய பேருந்து வசதி", published=formatdate(now),
                    summary="கோவை மாவட்டத்தில் புதிய வழித்தடம் இன்று முதல் பயன்பாட்டிற்கு வந்தது.")
        items = [item, item, dict(item, published=formatdate(now - 86400)),
                 dict(item, published=formatdate(now + 1))]
        feed = self.by_id["NEWS-TA-01"]
        existing = {"coimbatore": set()}
        names = {"coimbatore": ["கோவை"]}
        stats = health.evaluate(feed, items, now, names, existing)
        self.assertEqual((stats["fresh"], stats["summaries"], stats["duplicates"], stats["new"]),
                         (2, 2, 1, 1))
        existing["coimbatore"].add(health.title_key(item["title"]))
        self.assertEqual(health.evaluate(feed, items, now, names, existing)["new"], 0)

    @patch("builtins.print")
    def test_pause(self, output):
        for error in (Busy(429, "60"), socket.gaierror()):
            def fail(url):
                raise error
            results = health.sample([self.by_id[key] for key in ("SAM-01", "SAM-02", "SAM-03")], {}, {}, fail)
            self.assertEqual([v["status"] for v in results.values()], ["Failed","Deferred","Deferred"])

    @patch("feed_health.sample")
    def test_protected_sources(self, sample):
        for key in ("GN-EN-01", "GOV-DIST-01", "UNKNOWN"):
            with self.assertRaises(SystemExit):
                health.run([key])
        sample.assert_not_called()
