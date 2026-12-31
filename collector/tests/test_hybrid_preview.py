import json
import unittest
from pathlib import Path

import hybrid_preview as h


class HybridTests(unittest.TestCase):
    def test_opml(self):
        data = Path(__file__).with_name("publishers.opml").read_bytes()
        self.assertEqual(len(h.subscriptions(data)), 2)
        data = b'<opml><body>' + (b'<outline xmlUrl="https://example.org/rss"/>' * 2)
        data += b'<outline xmlUrl="https://user:secret@example.org/"/></body></opml>'
        self.assertEqual(h.subscriptions(data), {"https://example.org/rss"})
        for bad in (b'<!DOCTYPE opml>' + data, data + b'\0', b'x' * 1048577):
            with self.assertRaises(ValueError):
                h.subscriptions(bad)

    def test_disabled(self):
        url = "https://example.org/rss"
        self.assertFalse(h.approved_sources([dict(url=url, enabled=False)], [url]))
        self.assertIn(url, h.approved_sources([], [url]))

    def test_towns(self):
        self.assertEqual(sum(map(len, h.PLACES.values())), 73)
        self.assertEqual(len(h.PLACES), 23)
        for slug, text in [('chengalpattu', 'தாம்பரத்தில்'), ('nilgiris', 'குன்னூரில்'),
                           ('tirunelveli', 'பாளையங்கோட்டை'), ('dindigul', 'கொடைக்கானலில்'),
                           ('coimbatore', 'பொள்ளாச்சியில்')]:
            self.assertTrue(h.locality(text, slug, []), text)
        self.assertFalse(h.locality("பழனிசாமி", "dindigul", [], True))
        self.assertFalse(h.locality("கார்த்தி சிதம்பரம்", "cuddalore", []))
        self.assertFalse(h.locality("சென்னை: செய்தி", "chennai", ["சென்னை"]))
        self.assertTrue(h.locality("பழனியில்", "dindigul", [], True))
        for d in h.DISTRICTS.values():
            self.assertTrue(h.locality(d["name"], d["slug"], [d["name"]]), d)

    def test_listing(self):
        obj = dict(headline="test", slug="a/b/story")
        obj["last-published-at"] = 123000
        html = 'self.__next_f.push([1,' + json.dumps(json.dumps({"_raw":obj}, separators=(',', ':'))) + '])'
        self.assertEqual(list(h.dinamani(html, "/a/b"))[0]["stamp"], 123)
        self.assertFalse(list(h.dinamani(html, "/a/c")))

    def test_candidate(self):
        row = dict(title="புதிய பேருந்து சேவை தொடக்கம்", stamp=1,
                   lead="<p>பொள்ளாச்சியில் இன்று முதல் புதிய பேருந்துகள் இயக்கப்படுகின்றன.</p>")
        self.assertTrue(h.candidate(row, 2)["summary"])
        self.assertFalse(h.candidate(row, 86401))
        self.assertFalse(h.candidate(dict(row, title="Only English"), 2))
        self.assertFalse(h.candidate(dict(row, lead=""), 2))
