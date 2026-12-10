import io
import unittest

from motion_codes.captures import Capture, CaptureSet, balance, clip_series
from motion_codes.diagnostics.sample import reference_captures


class TestCaptures(unittest.TestCase):
    def test_capture_preserves_local_identifiers(self):
        original = dict(serial="0001", station="000X", label="tap", axes=[1.5, 0], active=False)
        parsed = Capture.read(original, 2)
        self.assertEqual(parsed.wire(), original | {"mass": 1.0})
        self.assertFalse(parsed.effective)

    def test_repeat_distinct_from_conflict(self):
        row = reference_captures()[0]
        report = CaptureSet.from_rows([row, row.copy(), row | {"axes": [9, 0]}], 2).report()
        self.assertEqual(report["captures"], 1)
        self.assertEqual(report["repeated"], 1)
        self.assertEqual(report["rejected"], [{"position": 3, "problem": "conflicting serial a1"}])

    def test_csv_reports_wrong_width_and_still_loads_later_row(self):
        stream = io.StringIO("serial,station,label,mass,active,axis0,axis1\r\n00,A,tap,1,on,1,0\n"
                             "01,A,tap,1,off,9\n02,B,rotate,1,on,2,0\n")
        parsed = CaptureSet.from_csv(stream, 2)
        self.assertEqual(parsed.report()["rejected"][0]["position"], 3)
        self.assertEqual([row.serial for row in parsed.rows()], ["00", "02"])
        self.assertEqual(parsed.capture_summary("rotate")["stations"], {"B": 1})

    def test_station_filter_only_visits_selected_stations(self):
        data = reference_captures()
        parsed = CaptureSet.from_rows(data, 2, ["A"])
        self.assertEqual(parsed.report()["station_filtered"], 2)
        self.assertEqual(parsed.report()["stations"], {"A": {"total": 2, "valid": 2, "mass": 2}})

    def test_coverage_excludes_masked_clip(self):
        data = reference_captures()
        data[-1]["active"] = False
        report = balance(data, 2, ["B", "A"], 1)
        self.assertFalse(report["passed"])
        self.assertEqual(report["missing"], [{"label": "rotate", "station": "B", "additional": 1}])
        self.assertEqual(sum(row["masked"] for row in report["rows"]), 1)

    def test_page_keeps_offset_and_end(self):
        rows = reference_captures()
        rows.append(rows[0] | {"serial": "a-extra", "mass": 3})
        batch = CaptureSet.from_rows(rows, 2)
        first = clip_series(batch, "tap", "A", 0, 1)
        second = clip_series(batch, "tap", "A", first["next_offset"], 1)
        self.assertEqual(second["windows"][0]["serial"], "a-extra")
        self.assertIsNone(second["next_offset"])
