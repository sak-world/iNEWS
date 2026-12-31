import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from collect import collect
from district_news import collect_districts, coverage, district_news, mark_suppressed, merge_history, popup_rows
from feeds import DISTRICTS, ROOT, load_feeds, validate

PLACES = {"ariyalur": {"அரியலூர்"}, "chennai": {"சென்னை"}}
ITEM = dict(title="அரியலூரில் மின்தடை அறிவிப்பு - Publisher",
            published="Thu, 01 Jan 1970 00:01:00 GMT",
            summary="<a>அரியலூரில் மின்தடை அறிவிப்பு</a><font>Publisher</font>")


class DistrictNewsTests(unittest.TestCase):
    def test_catalog_and_picker(self):
        page = (ROOT / "tn-ta/district/index.html").read_text()
        sites = json.loads(page.split("var DISTRICT_SITES = ")[1].split(";")[0])
        names = [n for group in re.findall(r'districts:(\[.*?\])', page) for n in json.loads(group)]
        self.assertEqual(len(DISTRICTS), 38)
        self.assertEqual(set(names), {d["name"] for d in DISTRICTS.values()})
        for entry in DISTRICTS.values():
            self.assertEqual(urlsplit(sites[entry["name"]]).hostname.split(".")[0], entry["slug"])

    def test_independent_google_only(self):
        district = [f for f in load_feeds() if f["id"] in DISTRICTS]
        with patch("collect.fetch_feed") as fetch:
            collect(district)
            fetch.assert_not_called()
        for update in (dict(livewire=True), dict(url="https://example.org/feed"), dict(type="website")):
            with self.assertRaisesRegex(ValueError, "District"):
                validate([dict(district[0], **update)])

    def test_window_language_and_place(self):
        other = dict(ITEM, title="சென்னை மாநகராட்சியில் மின்தடை அறிவிப்பு - News")
        rows = district_news([ITEM, other, dict(ITEM, title="English only")], 100, "ariyalur", PLACES)
        self.assertEqual(rows, [{"title": "அரியலூரில் மின்தடை அறிவிப்பு", "published": 60}])
        for now in (86460, 10):
            self.assertEqual(district_news([ITEM], now, "ariyalur", PLACES), [])

    def test_summary_filter(self):
        hidden = ["சென்னையில் பெட்ரோல், டீசல் விலை- இன்றைய நிலவரம்",
                  "மழை பெய்யுமா? சென்னை வானிலை நிலவரம்!",
                  "புத்தாண்டு கொண்டாட்டம் : சென்னை மாநகர காவல்துறையின் கட்டுப்பாடுகள் என்ன?",
                  "இரவு 7 மணிமுதல் இந்த ரூட் மாறுது.. சென்னை மக்களே கண்டிப்பா இத தெரிஞ்சிகோங்க",
                  "இரவு 7 மணிமுதல் இந்த வழித்தடத்தில் மாற்றம்",
                  "சென்னை மக்களே இதை தெரிந்து கொள்ளுங்கள்",
                  "அவிநாசியில் நாளை மின்தடை", "நாளை காலை 9 மணி முதல் மின்தடை",
                  "சென்னையில் கட்டுப்பாடுகள் விதிப்பு", "சென்னை வானிலை நிலவரம்"]
        visible = ["இரவு 7 மணிமுதல் அண்ணா சாலையில் போக்குவரத்து தடை", "சென்னையில் பெட்ரோல் விலை ரூ.101", "சென்னையில் கனமழை",
                   "அவிநாசியில் காலை 9 மணி முதல் மின்தடை", "சென்னையில் இரவு வாகனங்களுக்கு தடை"]
        rows = [dict(title=t, published=60) for t in hidden + visible]
        self.assertEqual(mark_suppressed(rows), len(hidden))
        self.assertEqual([r["title"] for r in rows if not r.get("suppressed")], visible)
        updated = merge_history(rows, [dict(rows[0], summary="பெட்ரோல் விலை ரூ.101 ஆக உள்ளது.")], 100)
        self.assertEqual(mark_suppressed(updated), len(hidden) - 1)
        self.assertNotIn("suppressed", updated[0])

    def test_kumari_requires_local_evidence(self):
        rows = [{"title": "இந்திய அணி வெற்றி", "summary": "மெல்போர்னில் நடந்த போட்டி."},
                {"title": "புதிய திரைப்படம் வெளியீடு"},
                {"title": "குமரி மாவட்ட அணைகளில் நீர் இருப்பு"},
                {"title": "மாணவர்களுக்கு பரிசு", "summary": "நாகா்கோவிலில் விழா நடைபெற்றது."},
                {"title": "நாகர்கோவில் – கோவை ரயிலில் புதிய பெட்டி"},
                {"title": "தென்காசி, நெல்லை, கன்னியாகுமரியில் இன்று மழைக்கு வாய்ப்பு!"}]
        self.assertEqual(mark_suppressed(rows, "kanniyakumari"), 2)
        self.assertEqual([r for r in rows if r.get("suppressed")], rows[:2])
        self.assertEqual(mark_suppressed(rows, "chennai"), 0)

    def test_summary_first_and_recent_candidates(self):
        fresh = [dict(title=f"மாவட்டச் செய்தி {i}", published=1000-i) for i in range(50)]
        old = [dict(title=f"மாவட்டச் செய்தி {i}", published=1000-i, summary="முழு விவரம்.")
               for i in range(50, 105)]
        rows = merge_history(old, fresh, 1000)
        self.assertEqual(len(rows), 100)
        self.assertEqual(rows[:50], fresh)
        self.assertEqual(popup_rows(rows), old[:50])
        rows[0]["summary"] = "புதிய விவரம்."
        self.assertEqual(popup_rows(rows), [rows[0]] + old[:49])
        stats = coverage(rows, "chennai")
        self.assertEqual((stats["visibleCount"], stats["visibleSummaries"]), (50, 50))

    def test_fills_gaps_after_suppression(self):
        rows = [dict(title=f"மாவட்டச் செய்தி {i}", published=1000-i) for i in range(55)]
        rows[0]["title"] += "?"
        rows[-1]["summary"] = "முழு விவரம்."
        stored = merge_history([], rows, 1000)
        self.assertEqual(popup_rows(stored), [rows[-1]] + rows[1:50])

    def test_retention_sort_limit_and_summary_fill(self):
        now = 1000000
        old = [{"title":f"மாவட்டச் செய்தி {i}", "published":now-i} for i in range(1, 60)]
        newest = {"title":"புதிய அறிவிப்பு", "published":now}
        rows = merge_history(old, [newest, dict(old[0],summary="விவரம்")], now)
        self.assertEqual(len(rows), 50)
        self.assertEqual(rows[0], newest)
        self.assertEqual(rows[1]["summary"], "விவரம்")
        self.assertEqual(rows[-1], old[48])
        self.assertEqual(merge_history(rows, [], now+7*86400), [])

    @patch("district_news.download")
    def test_exact_publisher_match(self, download):
        detail = "காலை ஒன்பது மணி முதல் பராமரிப்புப் பணிகள் நடைபெறும்."
        download.return_value = f"<article><h3>அரியலூரில் மின்தடை அறிவிப்பு</h3><p>{detail}</p></article>".encode()
        item = dict(ITEM, title="அரியலூரில் மின்தடை அறிவிப்பு - DinaMani")
        self.assertEqual(district_news([item], 100, "ariyalur", PLACES)[0]["summary"], detail)
        for entry in DISTRICTS.values():
            slug = entry["slug"]
            with self.subTest(slug=slug):
                local_title = entry["name"] + " மின்தடை அறிவிப்பு"
                download.return_value = f"<article><h3>{local_title}</h3><p>{detail}</p></article>".encode()
                rows = district_news([dict(item, title=local_title + " - DinaMani")], 100, slug, {slug: {entry["name"]}})
                self.assertEqual(rows[0]["summary"], detail)
                download.assert_called_with("https://www.dinamani.com" + entry["listing"])
        download.return_value = f"<article><h3>அரியலூரில் மின்தடை அறிவிப்பு</h3><p>{detail}</p></article>".encode()
        other = dict(item, title="வேறொரு மின்தடை அறிவிப்பு - DinaMani")
        self.assertNotIn("summary", district_news([other], 100, "ariyalur", PLACES)[0])
        download.side_effect = TimeoutError()
        self.assertNotIn("summary", district_news([item], 100, "ariyalur", PLACES)[0])

    @patch("district_news.time.time", return_value=100)
    @patch("district_news.Fetcher.fetch")
    def test_all_feeds_offline_and_failure_preserves_files(self, fetch, clock):
        feeds = load_feeds()
        def sample(feed):
            return [dict(ITEM, title=DISTRICTS[feed["id"]]["name"]+" மாவட்டத்தில் மின்தடை அறிவிப்பு - News")], {}
        fetch.side_effect = sample
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"):
            root = Path(tmp)
            folder = root / "tn-ta/district"
            folder.mkdir(parents=True)
            (root / "admin").mkdir()
            results = collect_districts(feeds,root,target="all")
            self.assertEqual(len(results),38)
            before = {p:p.read_bytes() for p in folder.glob("*.json")}
            self.assertEqual(len(before),38)
            for entry in DISTRICTS.values():
                rows = json.loads(before[folder / (entry["slug"]+".json")])
                self.assertTrue(rows[0]["title"].startswith(entry["name"]))
            clock.return_value += 310
            fetch.side_effect = ValueError("Offline")
            collect_districts(feeds,root,target="all")
            self.assertEqual(before,{p:p.read_bytes() for p in before})


@patch("builtins.print")
class BatchTests(unittest.TestCase):
    def setUp(self):
        from feeds import Busy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "admin").mkdir()
        (self.root / "tn-ta/district").mkdir(parents=True)
        self.feeds = load_feeds()
        self.clock = self.enterContext(patch("district_news.time.time", return_value=1000))
        self.fetch = self.enterContext(patch("district_news.Fetcher.fetch", return_value=([], {})))
        self.limit = Busy(429, "900")

    def batch(self, target):
        return collect_districts(self.feeds, self.root, target=target)

    def test_groups_and_preserved_history(self, _):
        for group, count in zip(("north","south","west","east","central"), (9,9,8,5,7)):
            self.assertEqual(len(self.batch(group)), count)
        self.assertEqual(self.fetch.call_count, 38)
        self.assertTrue(all(r["skipped"] == "recent" for r in self.batch("all").values()))
        self.assertEqual(self.fetch.call_count, 38)
        self.clock.return_value += 300
        self.assertEqual(list(self.batch("GN-TA-01")), ["GN-TA-01"])
        self.assertEqual(self.fetch.call_count, 39)

    def test_overdue_catches_up_only_stale_districts(self, _):
        self.batch("north")
        self.clock.return_value += 600
        self.assertEqual(len(self.batch("overdue")), 29)
        self.clock.return_value += 299
        self.assertEqual(self.batch("overdue"), {})
        self.clock.return_value += 1
        result = self.batch("overdue")
        self.assertEqual(len(result), 9)
        self.assertTrue(all(DISTRICTS[k]["direction"] == "north" for k in result))
        self.assertEqual(self.fetch.call_count, 47)

    def test_overdue_obeys_rate_limit(self, _):
        self.fetch.side_effect = self.limit
        self.batch("north")
        self.clock.return_value += 600
        result = self.batch("overdue")
        self.assertTrue(all(r.get("skipped") == "rate_limit" for r in result.values()))
        self.assertEqual(self.fetch.call_count, 1)

    def test_failed_and_invalid(self, _):
        self.fetch.side_effect = ValueError("Offline")
        self.batch("GN-TA-02")
        self.fetch.side_effect = None
        self.assertEqual(list(self.batch("failed")), ["GN-TA-02"])
        self.assertEqual(self.batch("failed"), {})
        for bad in (None, "", "unknown"):
            with self.assertRaises(ValueError):
                self.batch(bad)
        self.assertEqual(self.fetch.call_count, 2)

    def test_rate_limit_shared_across_groups(self, _):
        self.fetch.side_effect = self.limit
        self.batch("north")
        self.clock.return_value += 600
        self.assertTrue(all(r["skipped"] == "rate_limit" for r in self.batch("east").values()))
        self.assertEqual(self.fetch.call_count, 1)
        self.clock.return_value += 301
        self.fetch.side_effect = None
        self.assertEqual(len(self.batch("failed")), 1)
        self.assertEqual(self.fetch.call_count, 2)
