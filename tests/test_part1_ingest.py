"""Units (R1), coercion (R1), duplicate ids (R2) — against the real export."""
import unittest

from src.part1.ingest import ingest, load_raw

from .helpers import DATASET


class TestIngest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project, cls.panels, cls.defects = ingest(load_raw(DATASET))
        cls.by_uid = {p.uid: p for p in cls.panels}

    def test_metre_export_is_converted_with_provenance(self):
        p = self.by_uid["WP-104"]
        self.assertEqual(p.width, 3600.0)
        self.assertEqual(p.height, 2850.0)
        self.assertEqual(p.thickness, 200.0)
        self.assertEqual(p.openings[0].w, 1200.0)
        self.assertEqual(p.embeds[0].y, 2700.0)
        reasons = [pr.reason for pr in p.provenance]
        self.assertTrue(any("metres" in r for r in reasons))
        self.assertTrue(any(d.panel_id == "WP-104" and d.rule == "R1"
                            for d in self.defects), "conversion must be reported")

    def test_string_height_is_coerced_and_reported(self):
        p = self.by_uid["WP-107"]
        self.assertEqual(p.height, 2600.0)
        self.assertIsInstance(p.height, float)
        self.assertTrue(any(d.panel_id == "WP-107" and d.rule == "R1"
                            and d.severity == "warning" for d in self.defects))

    def test_plausible_mm_panels_are_not_converted(self):
        p = self.by_uid["WP-101"]
        self.assertEqual(p.width, 3200.0)
        self.assertEqual(p.provenance, [])

    def test_duplicate_ids_both_kept_and_reported(self):
        dups = [p for p in self.panels if p.source_id == "WP-102"]
        self.assertEqual(len(dups), 2)
        self.assertEqual({p.uid for p in dups}, {"WP-102", "WP-102__dup2"})
        r2 = [d for d in self.defects if d.rule == "R2"]
        self.assertEqual(len(r2), 2, "one R2 defect per occurrence")
        self.assertTrue(all(d.severity == "error" for d in r2))

    def test_no_panel_aborts_the_run(self):
        self.assertEqual(len(self.panels), 10)


if __name__ == "__main__":
    unittest.main()
