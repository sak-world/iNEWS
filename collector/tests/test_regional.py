import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time

from regional_collect import collect

from feeds import Busy
from regional import classify, compare, fetch_group, selected_sources
from registry import check, read_registry

NOW = 1700000000
STORY = dict(title="பொள்ளாச்சியில் புதிய பேருந்து வசதி", published=NOW,
             summary="பொள்ளாச்சியில் இன்று முதல் தினமும் ஐந்து பேருந்துகள் இயக்கப்படுகின்றன.")


class RegionalTests(unittest.TestCase):
    def setUp(self):
        self.rows = [r for r in read_registry() if r["route"] == "regional"]

    def test_scope_and_pause(self):
        self.assertTrue(self.rows)
        self.assertFalse(selected_sources(self.rows, {}, {}, NOW))
        rows = selected_sources(self.rows, {"madurai"}, {"Dinamani": NOW+1}, NOW)
        self.assertTrue(rows)
        self.assertTrue(all(r["district"] in ("madurai", None) and r["publisher"] != "Dinamani"
                            for r in rows))
        self.assertFalse(selected_sources([dict(r, enabled=False) for r in rows], {"madurai"}, {}, NOW))

    def test_isolation(self):
        rows = read_registry()
        next(r for r in rows if r["route"] == "regional")["livewire"] = True
        with self.assertRaises(ValueError):
            check(rows)

    def test_busy(self):
        rows = [r for r in self.rows if r["publisher"] == "Dinamalar"][:2]
        fetch = Mock(side_effect=Busy(429, "900"))
        result = fetch_group(rows, float("inf"), fetch)
        self.assertEqual([v["status"] for v in result.values()], ["Failed", "Deferred"])
        fetch.assert_called_once()

    def test_duplicate_attribution(self):
        baseline = {"coimbatore": []}
        for names, expected in [(["A"], 1), (["A", "B"], 0)]:
            groups = {"coimbatore": {k: [STORY] for k in names}}
            changes, districts, stats = compare(baseline, groups, NOW)
            self.assertEqual(len(changes["coimbatore"]), 1)
            self.assertEqual(districts["coimbatore"]["after"], 1)
            self.assertEqual(stats["A"]["unique"], expected)
            self.assertFalse(compare(changes, groups, NOW)[0])

    def test_cross_district_filter_and_expiry(self):
        rows = [dict(id="edition", publisher="Dinakaran", district="madurai")]
        source = dict(STORY, stamp=NOW)
        data = {"edition": dict(status="Parsed", stories=[source, dict(source, stamp=NOW-86400)])}
        names = {"madurai": ["மதுரை"], "coimbatore": ["கோவை"]}
        groups, report = classify(rows, data, names, names, NOW)
        self.assertFalse(groups)
        self.assertEqual(report["edition"]["fresh"], 1)
        self.assertNotIn("stories", report["edition"])
        rows[0]["district"] = "coimbatore"
        self.assertEqual(classify(rows, data, names, names, NOW)[0]["coimbatore"]["Dinakaran"], [STORY])

    @patch("builtins.print")
    def test_batch_publication_and_replay(self, log):
        def sampler(rows, seconds):
            return {row["id"]: dict(status="Parsed", stories=[
                dict(STORY, stamp=int(time.time()) - 60)]) for row in rows}

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "admin").mkdir()
            folder = root / "tn-ta/district"
            folder.mkdir(parents=True)
            path = folder / "coimbatore.json"
            untouched = folder / "chennai.json"
            untouched.write_text("[]")
            changes, report = collect(["GN-TA-04"], root=root, sampler=sampler)
            self.assertEqual(set(changes), {"coimbatore"})
            self.assertEqual(untouched.read_text(), "[]")
            self.assertEqual(len(json.loads(path.read_text())), 1)
            self.assertEqual(report["districts"]["coimbatore"]["after"], 1)
            self.assertTrue(all("stories" not in r for r in report["results"].values()))
            self.assertTrue(all(not p["unique"] for p in report["publishers"].values()))
            self.assertFalse((root / "tn-ta/livewire.json").exists())
            self.assertEqual(collect([], root=root, sampler=sampler), ({}, {}))
