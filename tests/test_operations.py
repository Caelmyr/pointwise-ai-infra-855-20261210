from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import json
import os
import subprocess
import sys
import unittest

from motion_codes.application import Workstation
from motion_codes.devices import decode
from motion_codes.diagnostics.sample import DEMO_GRID, DEMO_PROBES, codebook, reference_captures


class TestOperations(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bench.sqlite3"
        with closing(Workstation(self.path)) as desk:
            desk.call("/books/save", codebook("old"))
            desk.call("/books/switch", dict(name="old", epoch=0))

    def request(self, path, data):
        with closing(Workstation(self.path)) as desk:
            return desk.call(path, json.loads(json.dumps(data)))

    def test_candidate_centers_package_and_offline_tape_survive_reopen(self):
        input_data = dict(grid=DEMO_GRID, captures=reference_captures(), chunk=3,
                          assignments={"tap": 20, "rotate": 10})
        candidate = self.request("/fit/slots", input_data)
        self.assertEqual(candidate["unfitted"], [])
        book = self.request("/books/save", dict(name="new", slots=candidate["slots"], grid=candidate["grid"]))
        self.assertEqual(self.request("/books/switch", dict(name="new", epoch=1))["epoch"], 2)
        generated = self.request("/packages/issue", dict(device="w8", name="new", probes=DEMO_PROBES,
                                                        safety=["tap", "rotate"], minimum=1))
        package = generated["package"]["package"]
        self.assertEqual(generated["package"]["digest"], book["digest"])
        packet = self.request("/packages/export", {"package": package})
        self.assertEqual(decode(base64.b64decode(packet["binary_base64"])), generated["package"])
        rows = [dict(tick=1, axes=[3, 0]), dict(tick=7, axes=[6, 0])]
        saved = self.request("/recordings/capture", dict(device="w8", sequence=8, readings=rows, package=package))
        self.assertEqual(saved["recording"]["codes"], "140a")
        output = self.request("/recordings/read", dict(device="w8", sequence=8, start=1, stop=7))
        self.assertEqual(output["package"], package)
        self.assertEqual(output["samples"][0]["axes"], [3, 0])
        self.assertEqual(output["summary"]["count"], 1)

    def test_download_retains_integer_codes_and_large_clock_values(self):
        packet = self.request("/packages/issue", dict(device="large", name="old", probes=DEMO_PROBES))
        package = packet["package"]["package"]
        input_data = dict(recording=dict(device="large", sequence=2**53+5, ticks=[2**60, 2**60+19], codes="0a14"),
                          package=package)
        first = self.request("/recordings/import", input_data)
        second = self.request("/recordings/import", input_data)
        self.assertEqual(first, second)
        exported = self.request("/recordings/download", dict(device="large", sequence=2**53+5))
        self.assertEqual(exported["ticks"], input_data["recording"]["ticks"])
        self.assertEqual(base64.b64decode(exported["binary_base64"]), bytes((10, 20)))
        report = self.request("/recordings/list", dict(device="large"))
        self.assertEqual(report[0]["start"], 2**60)
        self.assertEqual(report[0]["stop"], 2**60 + 20)

    def test_foreign_device_recording_does_not_reserve_sequence(self):
        response = self.request("/packages/issue", dict(device="a", name="old", probes=DEMO_PROBES))
        package = response["package"]["package"]
        wrong = dict(device="b", sequence=3, ticks=[1], codes="14")
        with self.assertRaisesRegex(ValueError, "wrong wristband"):
            self.request("/recordings/import", dict(recording=wrong, package=package))
        self.assertEqual(self.request("/recordings/list", {"device": "b"}), [])
        right = dict(device="a", sequence=3, ticks=[1], codes="14")
        self.request("/recordings/import", dict(recording=right, package=package))
        self.assertEqual(self.request("/recordings/list", {"device": "a"})[0]["sequence"], 3)

    def test_invalid_probe_cannot_issue_package_even_when_book_exists(self):
        probe = [{"clip": "safety", "axes": [0, 0], "label": "rotate"}]
        denied = self.request("/packages/issue", dict(device="w", name="old", probes=probe, safety=["rotate"]))
        self.assertEqual(denied["status"], "rejected")
        self.assertEqual(denied["report"]["safety_failures"], ["safety"])
        self.assertEqual(self.request("/packages/list", {"device": "w"}), [])
        current = self.request("/books/current", {})
        self.assertEqual(current["epoch"], 1)
        self.assertEqual(current["active"]["name"], "old")

    def test_grid_pack_wire_is_decodable_and_reports_mask(self):
        spec = {"step": [0.25, 1], "bits": 3}
        data = self.request("/grid/pack", dict(grid=spec, vectors=[[0, 0], [9, 1], [0, -4]]))
        self.assertEqual(data["vectors"], 3)
        self.assertEqual(data["trailing_pad"], 6)
        self.assertEqual(data["clipping"], [{"index": 1, "axes": [0]}])
        from motion_codes.axes import Grid, unpack_vectors
        restored = unpack_vectors(Grid.read(spec), bytes.fromhex(data["packed"]), data["vectors"])
        self.assertEqual(restored, [(0, 0), (0.75, 1), (0, -4)])

    def test_cli_reads_csv_with_file_declared_grid(self):
        location = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-m", "motion_codes", "fit-csv", "sample_data/grid.json",
                                 "sample_data/training.csv", "--chunk", "3"],
                                cwd=location, env=dict(os.environ, PYTHONPATH="src"), text=True,
                                check=True, capture_output=True)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "ready")
        self.assertEqual([row["cells"] for row in data["centers"]], [[5, 0], [3, 0]])
        self.assertFalse(data["input"]["rejected"])

    def test_station_comparison_reports_signed_shift_and_missing_labels(self):
        rows = reference_captures()
        rows[-1]["active"] = False
        report = self.request("/fit/compare-stations", dict(grid=DEMO_GRID, captures=rows, pair=["A", "B"]))
        self.assertEqual(report["unavailable"], ["rotate"])
        self.assertEqual(report["comparisons"][0]["signed_shift"], [2, 0])
        self.assertFalse(report["comparisons"][0]["same_integer_center"])

    def test_margin_probe_reports_near_tie_separately_from_wrong_gesture(self):
        probe = [{"clip": "tie", "label": "rotate", "axes": [4, 0]}]
        report = self.request("/packages/margins", dict(name="old", probes=probe, minimum_margin=0))
        self.assertEqual(report["labels"]["rotate"]["misclassified"], 0)
        self.assertTrue(report["risky"][0]["near"])
        self.assertEqual(report["risky"][0]["margin"], 0)

    def test_segment_read_uses_tick_continuity_as_well_as_code(self):
        doc = dict(device="demo", sequence=14, codes="14141414", ticks=[1, 2, 6, 7])
        self.request("/recordings/import", {"recording": doc})
        result = self.request("/recordings/segments", dict(device="demo", sequence=14, minimum=2))
        self.assertEqual([(entry["first_tick"], entry["last_tick"]) for entry in result["segments"]], [(1, 2), (6, 7)])
        self.assertEqual(result["rejected_samples"], 0)
