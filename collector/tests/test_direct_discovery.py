from email.utils import formatdate
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from district_descriptions import Descriptions
from district_news import usable_summary
from district_places import district_names
from district_rss import discover, locations
from district_worker import run
from feeds import Busy, load_feeds

NOW = 1700000000
TITLE = "பொள்ளாச்சியில் புதிய பேருந்து வசதி"
BODY = "பொள்ளாச்சியில் இன்று முதல் தினமும் ஐந்து பேருந்துகள் இயக்கப்படுகின்றன."
RSS = f"""<rss><channel><item><title>{TITLE}</title>
<link>https://www.hindutamil.in/article</link><pubDate>{formatdate(NOW)}</pubDate>
<description>{BODY}</description></item></channel></rss>""".encode()


class DirectDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.feeds = load_feeds()
        for feed in self.feeds:
            if feed["id"] in ("DailyThanthiTN", "HinduTamilTN", "GN-TA-03", "GN-TA-04"):
                feed["enabled"] = True
        self.enterContext(patch("district_worker.load_feeds", return_value=self.feeds))
        self.urls = {f["id"]: f["url"] for f in self.feeds}
        self.download = self.enterContext(patch("district_descriptions.download"))
        self.download.side_effect = lambda url, **kwargs: (RSS, url)

    def discover(self, selection, pauses=None):
        self.reader = Descriptions(self.feeds, usable_summary)
        return discover(self.reader, self.feeds, selection, pauses if pauses is not None else {}, NOW)

    def test_batch_reuses_publisher_downloads(self):
        found, stats = self.discover(["GN-TA-03", "GN-TA-04"])
        self.assertFalse(found["chennai"])
        self.assertEqual(found["coimbatore"][0]["summary"], BODY)
        self.assertEqual(stats["HinduTamilTN"]["selected"], 1)
        self.reader.load("HinduTamilTN", self.urls["HinduTamilTN"])
        self.assertEqual(self.download.call_count, 2)

    def test_empty_or_disabled_selection(self):
        self.discover([])
        for f in self.feeds:
            if f["id"] == "GN-TA-04":
                f["enabled"] = False
        self.assertEqual(self.discover(["GN-TA-04"]), ({}, {}))
        self.download.assert_not_called()

    def test_disabled_publisher(self):
        for f in self.feeds:
            if f["id"] == "DailyThanthiTN":
                f["enabled"] = False
        _, stats = self.discover(["GN-TA-03"])
        self.assertEqual(list(stats), ["HinduTamilTN"])
        self.assertEqual(self.download.call_count, 1)

    def test_backoff_does_not_block_other_publisher(self):
        pauses = {}
        self.download.side_effect = [Busy(429, "1200"), (RSS, self.urls["HinduTamilTN"])]
        found, stats = self.discover(["GN-TA-04"], pauses)
        self.assertEqual(pauses, {"DailyThanthiTN": NOW+1200})
        self.assertEqual(stats["DailyThanthiTN"]["error"], "HTTP 429")
        self.assertEqual(len(found["coimbatore"]), 1)
        self.download.reset_mock()
        self.download.side_effect = None
        self.download.return_value = (RSS, self.urls["HinduTamilTN"])
        self.discover(["GN-TA-04"], pauses)
        self.download.assert_called_once_with(self.urls["HinduTamilTN"], with_url=True)

    def test_headline_precedence_and_dateline(self):
        names = district_names(self.feeds)
        story = dict(title="பாளையங்கோட்டை சிறையில் மோதல்", summary="மதுரை சிறையிலும் பதற்றம் நிலவியது.")
        self.assertEqual(locations(story, names), {"tirunelveli"})
        self.assertEqual(locations(dict(story, title="சென்னை: புதிய பேருந்துகள் இயக்கம்"), names), {"chennai"})
        self.assertFalse(locations(dict(title="புதிய பேருந்துகள்", summary="சென்னை: இன்று தொடக்கம்."), names))
        self.assertFalse(locations(dict(title="பழனிசாமி அறிவிப்பு", summary="தமிழகம் முழுவதும் புதிய திட்டம்."), names))

    def test_worker_can_publish_without_google_match_and_is_idempotent(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"tn-ta/district"
            folder.mkdir(parents=True)
            target = folder/"coimbatore.json"
            (root/"admin").mkdir()
            status = root/"admin/district-status.json"
            status.write_text('{"GN-TA-04":{"checked":99}}')
            for _ in range(2):
                run(root, now=NOW, selection=["GN-TA-04"])
                self.assertEqual(json.loads(target.read_text()), [
                    {"title": TITLE, "summary": BODY, "published": NOW}])
            entry = json.loads(status.read_text())["GN-TA-04"]
            self.assertEqual((entry["visibleSummaries"], entry["checked"]), (1, 99))
