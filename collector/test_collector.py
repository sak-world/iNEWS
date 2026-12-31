import json
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import collect
import feeds
import livewire


def source(name, **options):
    return {"id": name, "name": name, "url": f"https://example.org/{name}",
            "enabled": True, "livewire": True, **options}


def rss(title="சென்னை மாநகராட்சியின் புதிய திட்டம்", link="https://example.org/story"):
    return f"""<rss><channel><item><title>{title}</title><link>{link}</link>
        <pubDate>Wed, 30 Dec 2026 22:21:44 GMT</pubDate>
        <description>Article body</description></item></channel></rss>""".encode()


class FeedTests(unittest.TestCase):
    def test_edit_guards(self):
        valid = source("Local")
        feeds.validate([valid])
        for invalid in ([], [valid, source("local")], [valid, source("Two", url=valid["url"])],
                        [source("A", livewire=False)], [source("B", enabled=False)],
                        [source("B", enabled="false")], [source("invalid id")]):
            with self.subTest(feeds=invalid), self.assertRaises(ValueError):
                feeds.validate(invalid)

    def test_only_public_https(self):
        for url in ("file:///feed", "http://example.org", "https://localhost/",
                    "https://a:b@example.org", "https://127.0.0.1/", "https://example.org:8000"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                feeds.feed_url(url)
        with patch("feeds.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 443))]), \
                self.assertRaisesRegex(ValueError, "public address"):
            feeds.download("https://example.org/rss")

    def test_skip_invalid_items(self):
        for data in (rss(link="javascript:alert(1)"), rss(title=""), b"<html/>",
                     rss().replace(b"Wed, 30 Dec 2026 22:21:44 GMT", b"invalid")):
            with self.assertRaises(ValueError):
                feeds.parse_rss(data, "Example")

    @patch("collect.PAUSE", 0)
    @patch("feeds.download", side_effect=[rss(), rss(), b"<broken"])
    def test_disabled_feeds_errors_and_duplicate_preference(self, download):
        pool = collect.collect([source("General", livewire=False), source("Off", enabled=False),
                                source("Chosen"), source("Broken")])
        self.assertEqual(download.call_count, 3)
        self.assertEqual(pool["count"], 1)
        self.assertEqual(pool["items"][0]["source"], "Chosen")
        self.assertEqual(pool["feeds"][-1]["error"], "Invalid XML.")
        self.assertNotIn("url", pool["feeds"][0])

    @patch("collect.write_json")
    @patch("collect.load_feeds", return_value=[source("Broken")])
    @patch("feeds.download", side_effect=TimeoutError)
    def test_total_failure_preserves_files(self, download, load, write):
        with self.assertRaisesRegex(ValueError, "No feeds delivered"):
            collect.collect_pool()
        write.assert_not_called()


@patch("collect.time.sleep")
class BusySiteTests(unittest.TestCase):
    def test_retry_once_then_succeed(self, sleep):
        with patch("feeds.download", side_effect=[feeds.Busy(429, "5"), rss()]):
            pool = collect.collect([source("Google")])
        self.assertEqual(pool["feeds"][0]["count"], 1)
        self.assertIn(5, [call.args[0] for call in sleep.call_args_list])

    def test_no_retry_when_asked_to_wait_too_long(self, sleep):
        with patch("feeds.download", side_effect=[feeds.Busy(429, "3600")]) as download, \
                patch("collect.recent_stories", return_value=[]):
            collect.collect([source("Google")])
        self.assertEqual(download.call_count, 1)

    def test_stop_retrying_a_site_that_keeps_refusing(self, sleep):
        with patch("feeds.download", side_effect=feeds.Busy(429, None)) as download, \
                patch("collect.recent_stories", return_value=[]):
            collect.collect([source("One"), source("Two")])
        self.assertEqual(download.call_count, 3)

    def test_reuse_only_recent_stories_from_the_same_feed(self, sleep):
        now = int(time.time())
        rows = [["Google", now - 3600, "சென்னை செய்தி", "https://example.org/1"],
                ["Google", now - 7 * 3600, "பழைய செய்தி", "https://example.org/2"],
                ["Other", now - 60, "வேறு செய்தி", "https://example.org/3"]]
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "snapshot.json"
            snapshot.write_text(json.dumps({"rows": rows}))
            with patch("collect.SNAPSHOT", snapshot), \
                    patch("feeds.download", side_effect=feeds.Busy(429, "3600")):
                pool = collect.collect([source("Google")])
                self.assertEqual([x["title"] for x in pool["items"]], ["சென்னை செய்தி"])
                self.assertEqual(feeds.published(pool["items"][0]), now - 3600)
                self.assertEqual(pool["feeds"][0]["error"], "HTTP 429")
                self.assertEqual(pool["feeds"][0]["reused"], 1)
                # Every feed failed, so the old snapshot must stay in place.
                with patch("collect.load_feeds", return_value=[source("Google")]), \
                        patch("collect.write_json") as write, self.assertRaises(ValueError):
                    collect.collect_pool()
                write.assert_not_called()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.item = feeds.parse_rss(rss(), "TN")[0]
        self.pool = {"collected_at": "2026-12-30T22:23:29+00:00",
                     "feeds": [{"id": "TN", "livewire": True}, {"id": "Other", "livewire": False}],
                     "items": [self.item]}

    def test_livewire_tamil_relevance_dates_and_limit(self):
        for changed in ({"source": "Other"}, {"title": "Chennai headline"},
                        {"title": "சென்னை ராசி பலன்"}, {"published": "not a date"},
                        {"published": "Thu, 31 Dec 2026 00:30:00 GMT"}):
            self.pool["items"].append({**self.item, **changed})
        self.assertEqual(livewire.select(self.pool), [self.item])
        self.pool["items"] += [{**self.item, "id": str(i), "title": f"சென்னை செய்தி {i}", "published": "Wed, 30 Dec 2026 20:01:00 GMT"}
                                for i in range(22)]
        self.assertEqual(len(livewire.select(self.pool)), 20)
        self.assertEqual(livewire.select(self.pool)[0], self.item)

    def test_both_state_search_terms_qualify(self):
        for title in ("தமிழகத்தில் புதிய அறிவிப்பு", "தமிழ்நாடு புதிய அறிவிப்பு"):
            self.pool["items"] = [{**self.item, "title": title}]
            self.assertEqual(livewire.select(self.pool), self.pool["items"])

    def test_publisher_is_not_a_tamil_nadu_signal(self):
        google = "https://news.google.com/rss/articles/x"
        for title, link, expected in (
                ("மும்பை புல்லட் ரயில் - News18 Tamil", google, False),
                ("சென்னையில் கனமழை - News18 Tamil", google, True),
                ("மும்பை - சென்னை ரயில்", "https://example.org/a", True)):
            with self.subTest(title=title):
                self.assertEqual(livewire.relevant(livewire.headline({"title": title, "link": link})), expected)

    def test_tamil_nadu_feeds_need_no_place_but_still_block_topics(self):
        title = "பள்ளி கட்டுமானப் பணி: தொழிலாளி உயிரிழப்பு"
        self.assertTrue(livewire.relevant(title, "DailyThanthiTN"))
        self.assertFalse(livewire.relevant(title, "GoogleNewsTN"))
        self.assertFalse(livewire.relevant("இன்றைய ராசிபலன்", "HinduTamilTN"))
        self.assertLessEqual(livewire.TN_ONLY, {f["id"] for f in feeds.load_feeds()})

    def test_prefer_the_publisher_copy(self):
        google = {**self.item, "id": "g", "title": self.item["title"] + " - Daily Thanthi",
                  "link": "https://news.google.com/rss/articles/x"}
        for items in ([google, self.item], [self.item, google]):
            self.pool["items"] = items
            self.assertEqual(livewire.select(self.pool), [self.item])

    def test_topics(self):
        for title in ("சென்னை இன்றைய ராசிபலன்", "சென்னை ராசி பலன்", "தமிழக மேஷம் ராசியினருக்கான வார பலன்கள்",
                      "சென்னை திரைப்படத்தால் பிரபலமான பாறை", "சென்னையின் வரலாறு"):
            with self.subTest(blocked=title):
                self.assertFalse(livewire.relevant(title))
        for title in ("தமிழக பயிர்க்கடன் தள்ளுபடி", "கோவை சாக்கடை கால்வாய் பணிகள்",
                      "தமிழகத்தில் வரலாறு காணாத வறட்சி", "ராசிபுரம் அருகே விபத்து"):
            with self.subTest(kept=title):
                self.assertTrue(livewire.relevant(title))

    def test_places_with_case_endings(self):
        for title in ("சேலத்தில் விபத்து", "பெரம்பூரில் புதிய மருத்துவமனை", "கடலூரில் கனமழை",
                      "செங்கல்பட்டில் விபத்து", "ஊட்டியில் உறைபனி"):
            with self.subTest(title=title):
                self.assertTrue(livewire.relevant(title))
        self.assertFalse(livewire.relevant("குழந்தைக்கு உணவு ஊட்டிய பெண்"))

    def test_edition_places_are_covered(self):
        page = (feeds.ROOT / "tn-ta/index.html").read_text(encoding="utf-8")
        for name in ("WIRE_DISTRICTS_TA", "WIRE_STRONG_TA"):
            block = page.split("var " + name, 1)[1].split(";\n", 1)[0]
            for place in re.findall('"([^"]+)"', block):
                with self.subTest(place=place):
                    self.assertTrue(livewire.TN.search(place))

    def test_snapshot_indexes_and_published_files_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for directory in ("collector", "admin", "tn-ta"):
                (root / directory).mkdir()
            other = {**self.item, "id": "two", "source": "Other",
                     "title": "English headline", "published": "Wed, 30 Dec 2026 22:22:22 GMT"}
            self.pool["items"].append(other)
            wire = root / "tn-ta/livewire.json"
            wire.write_text("published elsewhere")
            livewire.publish(self.pool, root)
            snapshot = root / "admin/snapshot.json"
            data = json.loads(snapshot.read_text())
            self.assertEqual(data["wire"], [1])
            self.assertEqual(data["rows"][1][2], self.item["title"])
            self.assertNotIn("Article body", snapshot.read_text())
            self.assertNotIn("writing", data)
            self.pool["items"] = [other]
            livewire.publish(self.pool, root)
            self.assertEqual(json.loads(snapshot.read_text())["wire"], [])
            self.assertEqual(wire.read_text(), "published elsewhere")
            self.assertFalse((root / "tn-ta/district-livewire.json").exists())
