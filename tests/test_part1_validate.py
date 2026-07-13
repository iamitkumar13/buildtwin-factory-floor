"""Bounds and overlap (R3), clearance incl. the exact-100 boundary (R4),
missing fields (R5), embeds in openings (R6), grades (R7)."""
import unittest

from src.part1 import validate
from src.part1.geometry import union_area

from .helpers import make_panel

ALLOWED = ["C30/37", "C35/45", "C40/50"]


class TestBoundsAndOverlap(unittest.TestCase):
    def test_opening_inside_panel_is_clean(self):
        p = make_panel(openings=[{"x": 500, "y": 500, "w": 1000, "h": 1000}])
        self.assertEqual(validate.check_openings_bounds(p), [])

    def test_opening_past_right_edge_is_r3(self):
        p = make_panel(width=3000,
                       openings=[{"x": 2400, "y": 800, "w": 800, "h": 900}])
        defects = validate.check_openings_bounds(p)
        self.assertEqual([d.rule for d in defects], ["R3"])

    def test_negative_y_opening_is_r3(self):
        p = make_panel(openings=[{"x": 1100, "y": -50, "w": 900, "h": 900}])
        self.assertEqual([d.rule for d in validate.check_openings_bounds(p)],
                         ["R3"])

    def test_overlapping_openings_are_r3(self):
        p = make_panel(openings=[{"x": 600, "y": 800, "w": 900, "h": 800},
                                 {"x": 1200, "y": 900, "w": 900, "h": 900}])
        defects = validate.check_openings_overlap(p)
        self.assertEqual(len(defects), 1)
        self.assertEqual(defects[0].details["overlap_area_mm2"], 300 * 700)

    def test_touching_openings_do_not_overlap(self):
        p = make_panel(openings=[{"x": 500, "y": 500, "w": 500, "h": 500},
                                 {"x": 1000, "y": 500, "w": 500, "h": 500}])
        self.assertEqual(validate.check_openings_overlap(p), [])

    def test_union_area_deduplicates_overlap(self):
        rects = [(600, 800, 900, 800), (1200, 900, 900, 900)]
        self.assertEqual(union_area(rects),
                         900 * 800 + 900 * 900 - 300 * 700)


class TestClearanceBoundary(unittest.TestCase):
    def test_exactly_100mm_is_compliant(self):
        p = make_panel(width=3200, height=2800,
                       openings=[{"x": 100, "y": 1000, "w": 800, "h": 1000}])
        self.assertEqual(validate.check_clearance(p), [])

    def test_just_under_100mm_violates(self):
        p = make_panel(width=3200, height=2800,
                       openings=[{"x": 99.9, "y": 1000, "w": 800, "h": 1000}])
        defects = validate.check_clearance(p)
        self.assertEqual([d.rule for d in defects], ["R4"])
        self.assertAlmostEqual(defects[0].details["clearances_mm"]["left"],
                               99.9)

    def test_out_of_bounds_opening_is_not_evaluable_not_a_number(self):
        p = make_panel(openings=[{"x": 1100, "y": -50, "w": 900, "h": 900}])
        defects = validate.check_clearance(p)
        self.assertEqual(len(defects), 1)
        self.assertFalse(defects[0].details["evaluable"])

    def test_configurable_minimum(self):
        p = make_panel(width=3000, height=3000,
                       openings=[{"x": 120, "y": 500, "w": 500, "h": 500}])
        self.assertEqual(validate.check_clearance(p, 100.0), [])
        self.assertEqual([d.rule for d in validate.check_clearance(p, 150.0)],
                         ["R4"])


class TestOtherRules(unittest.TestCase):
    def test_missing_thickness_is_r5(self):
        p = make_panel(thickness=None)
        defects = validate.check_missing_fields(p)
        self.assertEqual([d.rule for d in defects], ["R5"])
        self.assertEqual(defects[0].details["missing"], ["thickness"])

    def test_embed_inside_opening_is_r6(self):
        p = make_panel(openings=[{"x": 600, "y": 800, "w": 900, "h": 800}],
                       embeds=[{"type": "electrical_box", "x": 1300, "y": 1200}])
        self.assertEqual([d.rule for d in validate.check_embeds(p)], ["R6"])

    def test_embed_on_opening_boundary_counts_as_inside(self):
        p = make_panel(openings=[{"x": 600, "y": 800, "w": 900, "h": 800}],
                       embeds=[{"x": 600, "y": 800}])
        self.assertEqual(len(validate.check_embeds(p)), 1)

    def test_b45_grade_is_r7_never_mapped(self):
        p = make_panel(grade="B45")
        defects = validate.check_grade(p, ALLOWED)
        self.assertEqual([d.rule for d in defects], ["R7"])
        self.assertIn("engineering lead", defects[0].message)


if __name__ == "__main__":
    unittest.main()
