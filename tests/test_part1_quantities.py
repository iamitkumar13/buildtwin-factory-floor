"""Quantities, net-area conventions, R8 rounding vs R9 traceability, R10."""
import unittest

from src.part1.fabrication import fabrication_view, round5
from src.part1.ingest import ingest, load_raw
from src.part1.quantities import compute_panel_quantities, net_area_m2

from .helpers import DATASET, make_panel


class TestQuantities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.panels, _ = ingest(load_raw(DATASET))
        cls.by_uid = {p.uid: p for p in cls.panels}

    def test_wp101_known_values(self):
        rec = compute_panel_quantities(self.by_uid["WP-101"], 2500)
        self.assertAlmostEqual(rec["gross_area_m2"], 8.96)
        self.assertAlmostEqual(rec["net_area_m2"], 7.76)
        self.assertAlmostEqual(rec["volume_m3"], 1.552)
        self.assertAlmostEqual(rec["weight_kg"], 3880.0)
        self.assertTrue(rec["transport"]["transportable"])

    def test_union_vs_sum_on_overlapping_openings(self):
        p = self.by_uid["WP-103"]  # two overlapping windows
        self.assertAlmostEqual(net_area_m2(p, "union"), 7.86)
        self.assertAlmostEqual(net_area_m2(p, "sum"), 7.65)

    def test_out_of_bounds_opening_is_clipped_not_fully_deducted(self):
        p = self.by_uid["WP-102"]  # opening sticks 200 mm past the edge
        # clipped void: 600 x 900 instead of 800 x 900
        self.assertAlmostEqual(net_area_m2(p, "union"), 7.8 - 0.54)

    def test_missing_thickness_yields_no_quantities(self):
        self.assertIsNone(
            compute_panel_quantities(self.by_uid["WP-106"], 2500))

    def test_wp109_fails_transport_weight_and_needs_study(self):
        rec = compute_panel_quantities(self.by_uid["WP-109"], 2500)
        self.assertAlmostEqual(rec["weight_kg"], 24193.75)
        self.assertFalse(rec["transport"]["transportable"])
        self.assertIn("weight", rec["transport"]["reasons"][0])
        self.assertTrue(
            rec["transport"]["requires_transport_study_gt_9000mm_width"])

    def test_height_boundary_3600_is_transportable(self):
        p = make_panel(width=2000, height=3600, thickness=100)
        rec = compute_panel_quantities(p, 2500)
        self.assertTrue(rec["transport"]["transportable"])


class TestFabricationRounding(unittest.TestCase):
    def test_round5(self):
        self.assertEqual(round5(3201), 3200)
        self.assertEqual(round5(997), 995)
        self.assertEqual(round5(993), 995)
        self.assertEqual(round5(2795), 2795)
        self.assertEqual(round5(2.5), 5)  # ties round up, deterministically

    def test_r8_rounding_recorded_as_r9_deviation_model_untouched(self):
        p = make_panel(width=3201, height=2795,
                       openings=[{"x": 997, "y": 901, "w": 1207, "h": 993}])
        view, defects = fabrication_view(p)
        self.assertEqual(view["width"], 3200)
        self.assertEqual(view["openings"][0]["x"], 995)
        self.assertEqual(p.width, 3201, "model dimension must stay exact (R9)")
        r9 = [d for d in defects if d.rule == "R9"]
        # width, o.x, o.y, o.w, o.h deviate; height 2795 does not
        self.assertEqual(len(r9), 5)
        self.assertTrue(all(d.severity == "info" for d in r9))


if __name__ == "__main__":
    unittest.main()
