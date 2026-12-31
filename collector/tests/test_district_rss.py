from email.utils import formatdate
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from registry import read_registry, samayam_urls
from district_rss import match, samayam, supplement
from feeds import Busy, DISTRICTS, load_feeds


SAMAYAM = {r["district"]: r["url"] for r in read_registry() if r["route"] == "samayam"}


class PublisherTests(unittest.TestCase):
    def test_directory(self):
        self.assertEqual(len(set(SAMAYAM.values())), 28)
        self.assertLessEqual(set(SAMAYAM), {d["slug"] for d in DISTRICTS.values()})
        for url in SAMAYAM.values():
            self.assertRegex(url, r"^https://tamil\.samayam\.com/tamil-nadu/[a-z-]+/rssfeed/\d+\.xml$")

    def test_local_and_recent(self):
        now = 1700000000
        item = dict(title="பொள்ளாச்சியில் புதிய பேருந்து வசதி", published=formatdate(now),
                    summary="பொள்ளாச்சியில் இன்று முதல் தினமும் ஐந்து பேருந்துகள் இயக்கப்படுகின்றன.")
        rows, metrics = match([item, dict(item, published=formatdate(now-86400))],
                              {"coimbatore": ["கோவை"], "chennai": ["சென்னை"]}, now, True)
        self.assertEqual(metrics["matched"], 1)
        self.assertFalse(rows["chennai"])
        self.assertEqual(rows["coimbatore"][0]["summary"], item["summary"])

    @patch("district_rss.samayam_urls", return_value=SAMAYAM)
    def test_rate_limit_and_disabled(self, urls):
        fetch = Mock(side_effect=Busy(429, "60"))
        self.assertEqual(list(samayam(["chennai", "madurai", "salem"],
                                      {"madurai": [], "salem": []}, fetch)), [])
        fetch.assert_called_once_with(SAMAYAM["madurai"])

    @patch("district_rss.samayam")
    def test_merge_and_dry_run(self, source):
        now = int(time.time())
        old = dict(title="சென்னை கடற்கரையில் பாதுகாப்பு", published=now-300)
        new = dict(title="புதிய பேருந்து நிலையம் திறப்பு", published=now-60,
                   summary="சென்னையில் இன்று புதிய பேருந்து நிலையம் திறக்கப்பட்டது.")
        source.return_value = [("chennai", [new])]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "tn-ta/district/chennai.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps([old]))
            status = root / "admin/district-status.json"
            status.parent.mkdir()
            status.write_text('{"GN-TA-03":{"checked":123,"error":"HTTP 429"}}')
            args = (["GN-TA-03"], load_feeds(), root)
            self.assertEqual(supplement(*args, dry_run=True), (1, 1))
            self.assertEqual(json.loads(path.read_text()), [old])
            supplement(*args)
            self.assertEqual(json.loads(path.read_text()), [new, old])
            self.assertEqual(supplement(*args), (1, 0))
            entry = json.loads(status.read_text())["GN-TA-03"]
            self.assertEqual((entry["checked"], entry["error"], entry["visibleSummaries"]),
                             (123, "HTTP 429", 1))
