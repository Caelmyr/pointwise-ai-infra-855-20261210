import unittest

from motion_codes.diagnostics.sample import DEMO_GRID, reference_captures
from motion_codes.reducer import as_slots, drift, fit, station_sensitivity


class TestReducer(unittest.TestCase):
    def document(self, captures=None, **updates):
        return dict(grid=DEMO_GRID, captures=reference_captures() if captures is None else captures) | updates

    def test_tail_and_mass_are_reduced_before_quantizing(self):
        captures = reference_captures()
        captures[-1]["mass"] = 3
        result = fit(self.document(captures, chunk=3))
        rotate = result["centers"][0]
        self.assertEqual(rotate["raw"], [5.5, 0])
        self.assertEqual(rotate["cells"], [6, 0])
        self.assertEqual(rotate["station_mass"], {"A": 1, "B": 3})

    def test_masked_tail_does_not_move_prototype(self):
        rows = reference_captures()
        extra = rows[-1] | {"serial": "spike", "axes": [999, -999], "mass": 999, "active": False}
        reference = fit(self.document(rows, chunk=1))
        modified = fit(self.document(rows + [extra], chunk=3))
        self.assertTrue(drift(reference, modified)["stable"])
        self.assertEqual(modified["centers"][0]["dropped"], 1)
        self.assertEqual(modified["centers"][0]["mass"], 2)

    def test_missing_declared_class_is_reported(self):
        result = fit(self.document(labels=["absent", "rotate", "tap"]))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["empty_labels"], ["absent"])
        self.assertEqual(result["centers"][0]["cells"], None)
        self.assertIsNone(result["centers"][0]["residual_rms"])

    def test_idempotent_permutation_and_chunk(self):
        rows = reference_captures()
        a = fit(self.document(rows, chunk=3))
        b = fit(self.document(list(reversed(rows)) + [rows[0].copy()], chunk=1))
        self.assertEqual(a["centers"], b["centers"])
        self.assertEqual(b["input"]["repeated"], 1)

    def test_leave_station_out_reports_loss_and_shift(self):
        evidence = station_sensitivity(self.document())
        self.assertEqual([item["held_out"] for item in evidence["stations"]], ["A", "B"])
        for station in evidence["stations"]:
            for detail in station["differences"]:
                self.assertEqual(detail["lost_mass"], 1)
                self.assertEqual(detail["position_shift"], 1)
                self.assertTrue(detail["changed_bins"])
                self.assertFalse(detail["vanished"])

    def test_assignments_preserve_codes_and_report_unfitted(self):
        values = as_slots(fit(self.document()), {"rotate": 2, "tap": 10, "missing": 14})
        self.assertEqual(values["unfitted"], ["missing"])
        self.assertEqual(values["slots"][1], {"label": "tap", "code": 10, "cells": [3, 0]})
        with self.assertRaisesRegex(ValueError, "repeat"):
            as_slots(fit(self.document()), {"tap": 5, "rotate": 5})
