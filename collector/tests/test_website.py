import unittest
from unittest.mock import patch

import feeds
from website_reader import parse_website

URL = "https://example.org/news/"
CARD = """<article><a href="photo"></a><h2><a href="story#top">சென்னை <em>செய்தி</em></a></h2>
<time datetime="2026-12-31T12:30:00+05:30"></time><p>தமிழ் &amp; English</p></article>"""
META = """<script type="application/ld+json">{"@graph":[{"@type":"ItemList","itemListElement":[
{"item":{"@type":"NewsArticle","headline":"மதுரை","url":"/news/story",
"datePublished":"2026-12-31T07:00:00Z","description":"விவரம்"}}]}]}</script>"""


class WebsiteTests(unittest.TestCase):
    def test_cards(self):
        rows = parse_website((CARD + CARD).encode(), "Example", URL)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "சென்னை செய்தி")
        self.assertEqual(rows[0]["link"], URL + "story")
        self.assertEqual(rows[0]["published"], "Thu, 31 Dec 2026 07:00:00 GMT")
        self.assertEqual(rows[0]["summary"], "தமிழ் & English")

    @patch("feeds.download", return_value=((META + CARD).encode(), URL))
    def test_dispatch_and_deduplication(self, download):
        rows, stats = feeds.fetch_feed({"type": "website", "url": URL, "id": "TN"})
        self.assertEqual(stats["count"], 1)
        self.assertEqual(rows[0]["summary"], "விவரம்")
        self.assertEqual(rows[0]["source"], "TN")
        download.assert_called_once_with(URL, with_url=True)

    def test_skip_invalid_entries(self):
        for html in (CARD.replace("+05:30", ""), META.replace("datePublished", "dateModified"),
                     META.replace("/news/story", "javascript:alert(1)"), "<html></html>"):
            with self.assertRaisesRegex(ValueError, "No dated"):
                parse_website(html.encode(), "TN", URL)

    def test_compatible_configuration(self):
        f = dict(id="Test", name="Test", url=URL, enabled=True, livewire=True)
        self.assertEqual(feeds.source_type(feeds.validate([f])[0]), "rss")
        feeds.validate([{**f, "type": "website"}])
        with self.assertRaises(ValueError):
            feeds.validate([{**f, "type": "invalid"}])
