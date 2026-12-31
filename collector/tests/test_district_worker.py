import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from district_news import collect_districts
from district_queue import STATE, WEEK, read, remember
from district_worker import run
from feeds import Busy, load_feeds, write_json

TITLE = "சென்னையில் இன்று போக்குவரத்து மாற்றம்"
BODY = "மாலையில் வாகனங்கள் மாற்றுப் பாதையில் திருப்பி விடப்படும்."
ROW = {"title": TITLE, "published": 60}
ITEM = dict(title=TITLE+" - DinaMani", published="Thu, 01 Jan 1970 00:01:00 GMT",
            link="https://news.google.com/rss/articles/example")


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "tn-ta/district"
        self.folder.mkdir(parents=True)
        (self.root / "admin").mkdir()
        self.lookup = self.enterContext(patch("district_worker.publisher_descriptions",
                                              return_value={TITLE: BODY}))
        self.file = self.folder / "chennai.json"

    def seed(self, slug="chennai", item=ITEM, row=ROW):
        remember(self.root, slug, [item], [row])
        write_json(self.folder / (slug+".json"), [row])

    def test_collection_defers_and_keeps_links_private(self):
        with patch("district_news.time.time", return_value=100), patch("builtins.print"), \
                patch("district_news.Fetcher.fetch", return_value=([ITEM], {})), \
                patch("district_news.publisher_descriptions") as listing:
            collect_districts(load_feeds(), self.root, target="GN-TA-03")
            listing.assert_not_called()
        self.assertEqual(read(self.file, []), [ROW])
        self.assertEqual(read(self.root / STATE / "chennai.json", [])[0]["link"], ITEM["link"])
        self.assertEqual(run(self.root, now=100)["added"], 1)
        self.assertEqual(read(self.file, []), [dict(ROW, summary=BODY)])
        self.assertEqual(read(self.root / "admin/district-status.json", {})["GN-TA-03"]["visibleSummaries"], 1)

    def test_identical_article_reused_but_different_url_is_not(self):
        self.seed()
        self.seed("chengalpattu")
        self.assertEqual(run(self.root, now=100)["added"], 2)
        self.lookup.assert_called_once()
        self.seed("chengalpattu")
        self.assertEqual(run(self.root, now=102)["attempted"], 0)
        self.seed("chengalpattu", dict(ITEM, link=ITEM["link"]+"-different"))
        self.lookup.return_value = {}
        self.assertEqual(run(self.root, now=110)["added"], 0)
        self.assertNotIn("summary", read(self.folder/"chengalpattu.json", [])[0])

    def test_backoff_expiry_and_publisher_pause(self):
        self.seed()
        self.lookup.side_effect = Busy(429, "1800")
        self.assertEqual(run(self.root, now=100)["pending"], 1)
        self.lookup.side_effect = None
        self.assertEqual(run(self.root, now=1000)["attempted"], 0)
        self.assertEqual(run(self.root, now=1900)["added"], 1)
        run(self.root, now=WEEK+60)
        self.assertEqual(read(self.root / STATE / "jobs.json", {})["jobs"], {})

    def test_retry_and_late_merge(self):
        self.seed()
        self.lookup.return_value = {}
        run(self.root, now=100)
        self.assertEqual(run(self.root, now=999)["attempted"], 0)
        newer = dict(ROW, published=200)
        def replace(*args, **kwargs):
            write_json(self.file, [newer])
            return {TITLE: BODY}
        self.lookup.side_effect = replace
        self.assertEqual(run(self.root, now=1000)["added"], 0)
        self.assertEqual(read(self.file, []), [newer])

    def test_dinamalar_district_lookup(self):
        self.seed(item=dict(ITEM, title=TITLE+" - Dinamalar"))
        card = {"newstitle": TITLE, "newsdate": "1970-01-01 05:31:02",
                "slug": "/news/district/story", "newsdescription": BODY}
        page = {"props": {"pageProps": {"responseapidata": {"districtlisting": {"data": [card]}}}}}
        html = ('<script id="__NEXT_DATA__">'+json.dumps(page)+'</script>').encode()
        with patch("district_descriptions.publisher_rows", return_value=[]), \
                patch("district_descriptions.Descriptions.request", side_effect=[b"", html]) as get:
            self.assertEqual(run(self.root, now=100)["added"], 1)
            self.assertTrue(get.call_args.args[1].endswith("district-news-chennai"))

    def test_retry_uses_recorded_publisher_url(self):
        self.seed(item=dict(ITEM, title=TITLE+" - Thanthi TV"))
        url = "https://www.thanthitv.com/news/tamilnadu/example"
        card = {"headline": TITLE, "url": url, "published-at": 60000}
        listing = ('<script id="static-page">'+json.dumps(card)+'</script>').encode()
        with patch("district_descriptions.Descriptions.request",
                   side_effect=[listing, TimeoutError(), f'<meta name="description" content="{BODY}">'.encode()]) as get:
            self.assertEqual(run(self.root, now=100)["pending"], 1)
            self.assertEqual(run(self.root, now=1000)["added"], 1)
            get.assert_called_with("ThanthiTV", url)
