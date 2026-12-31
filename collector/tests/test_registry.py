from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import feeds
import registry as reg


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.rows = reg.read_registry()
        self.editor = reg.configured(self.rows, editor=True)

    def test_compatibility(self):
        self.assertEqual(feeds.load_feeds(), json.loads(reg.EXPORT.read_text()))
        self.assertEqual(reg.apply_edits(self.rows, self.editor), self.rows)
        self.assertFalse(set(reg.samayam_urls(self.rows).values()) &
                         {r["url"] for r in feeds.load_feeds()})

    def test_disable_only_supplement(self):
        feed = next(f for f in self.editor if f["id"] == "SAM-01")
        feed["enabled"] = False
        updated = reg.apply_edits(self.rows, self.editor)
        self.assertNotIn("chennai", reg.samayam_urls(updated))
        self.assertEqual(reg.configured(updated), feeds.load_feeds())
        feed["livewire"] = True
        with self.assertRaises(ValueError):
            reg.apply_edits(self.rows, self.editor)

    def test_reject_accidental_activation(self):
        for route in ("review", "reference"):
            rows = deepcopy(self.rows)
            next(r for r in rows if r["route"] == route)["enabled"] = True
            with self.assertRaises(ValueError):
                reg.check(rows)
        with self.assertRaises(ValueError):
            reg.apply_edits(self.rows, [r for r in self.editor if r["id"] != "SAM-01"])

    def test_export_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(reg, "DIRECTORY", Path(folder)/"directory.json"), \
                patch.object(reg, "EXPORT", Path(folder)/"feeds.json"):
            feeds.write_json(reg.DIRECTORY, self.rows)
            self.editor[0]["name"] = "Test source"
            updated = reg.apply_edits(self.rows, self.editor)
            with patch.object(reg, "write_json", side_effect=lambda p, rows:
                              feeds.write_json(p, rows) if p != reg.EXPORT else self.fail_export()):
                with self.assertRaises(OSError):
                    reg.save_registry(updated)
            self.assertEqual(reg.read_registry(), self.rows)
            reg.save_registry(updated)
            self.assertEqual(feeds.load_feeds()[0]["name"], "Test source")
            self.assertEqual(json.loads(reg.EXPORT.read_text()), feeds.load_feeds())

    @staticmethod
    def fail_export():
        raise OSError("Export unavailable")
