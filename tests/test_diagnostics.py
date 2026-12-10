import random
import unittest

from motion_codes.diagnostics.performance import batch_profile, permute_fits, time_fits
from motion_codes.diagnostics.resolution import profile, select_minimum
from motion_codes.diagnostics.sample import DEMO_PROBES, recording, reference_captures, tour
from motion_codes.application import Workstation


class TestDiagnostics(unittest.TestCase):
    def test_recordings_use_local_seed_and_station_cycle(self):
        state = random.getstate()
        emitted = list(recording(10, 13, 2, 0.5))
        self.assertEqual(emitted, list(recording(10, 13, 2, 0.5)))
        self.assertNotEqual(emitted, list(recording(10, 14, 2, 0.5)))
        self.assertEqual(len({item["station"] for item in emitted}), 3)
        self.assertEqual(random.getstate(), state)

    def test_shuffle_repeat_and_tail_agree(self):
        result = permute_fits(31, 103, 2, 7, 8)
        self.assertTrue(result["matched"])
        self.assertEqual(result["failures"], [])
        self.assertLessEqual(result["worst_center_error"], 1e-12)

    def test_bench_observes_memory_throughput_and_prototypes(self):
        data = time_fits(11, 15, 2, 1, 13)
        self.assertGreater(data["peak_bytes"], 0)
        self.assertGreater(data["observations_per_second"], 0)
        self.assertGreater(data["p95_ms"], 0)
        self.assertEqual(data["labels"], 3)

    def test_profile_compares_adjacent_chunk_outputs(self):
        result = batch_profile(13, 91, 2, [3, 2, 3, 13])
        self.assertEqual([row["chunk"] for row in result["profile"]], [2, 3, 13])
        self.assertIsNone(result["profile"][0]["comparison"])
        self.assertTrue(result["profile"][-1]["comparison"]["stable"])

    def test_resolution_reports_collapsed_center_at_two_bits(self):
        rows = reference_captures()
        rows.append(rows[-1] | {"serial": "far", "axes": [100, 0], "mass": 0.01})
        result = profile(rows, DEMO_PROBES, 2, [2, 8])
        self.assertEqual(result[0]["collapsed"], [["rotate", "tap"]])
        selected = select_minimum(result, 1)
        self.assertEqual(selected["selected"], 8)
        self.assertEqual(selected["usable"], 1)

    def test_demo_issues_package_and_returns_live_timeline(self):
        bench = Workstation(":memory:")
        self.addCleanup(bench.close)
        result = tour(bench.call)
        self.assertNotEqual(result["base_package"], result["active_package"])
        self.assertEqual(result["codes"], "140a")
        self.assertEqual(result["timeline"]["decoded_book"], "full-fit")
        self.assertEqual(result["timeline"]["summary"]["count"], 2)
