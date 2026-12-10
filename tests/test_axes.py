import unittest

from motion_codes.axes import Grid, compare_resolution, edge_report, measure, pack_vectors, unpack_vectors


class TestAxes(unittest.TestCase):
    def test_even_tie_and_signed_saturation(self):
        grid = Grid.read({"step": [0.2, 0.2, 1], "bits": 4})
        self.assertEqual(grid.quantize([0.1, -0.3, 42]), ((0, -2, 7), (2,)))
        self.assertEqual(grid.bounds, (-8, 7))

    def test_constant_axis_scale_stays_defined(self):
        grid = Grid.scale_from([(0, 3), (0, -1)], 2, 4)
        self.assertGreater(grid.steps[0], 0)
        self.assertEqual(grid.quantize([0, 3]), ((0, 7), ()))
        self.assertEqual(grid.dequantize([0, 0]), (0, 0))

    def test_cross_byte_signed_packing(self):
        grid = Grid.read({"step": [1, 1, 1], "bits": 3})
        raw = [[-4, 1, -2], [2, -1, 3]]
        packet, facts = pack_vectors(grid, raw)
        self.assertEqual(len(packet), 3)
        self.assertEqual(facts["trailing_pad"], 6)
        self.assertEqual(unpack_vectors(grid, packet, 2), list(map(tuple, raw)))

    def test_packing_rejects_dirty_padding(self):
        grid = Grid.read({"step": [1], "bits": 2})
        with self.assertRaisesRegex(ValueError, "nonzero padding"):
            unpack_vectors(grid, b"\x80", 1)
        with self.assertRaisesRegex(ValueError, "length"):
            unpack_vectors(grid, b"", 1)

    def test_distortion_distinguishes_empty_and_saturation(self):
        grid = Grid.read({"step": [1, 1], "bits": 3})
        self.assertEqual(measure(grid, [])["rms"], [None, None])
        error = measure(grid, [[9, 0], [3, 0]])
        self.assertEqual(error["peak"], [6, 0])
        self.assertEqual(error["saturations"], [1, 0])
        self.assertAlmostEqual(error["rms"][0], 6 / (2 ** 0.5))

    def test_compare_measures_resolution_and_grid_headroom(self):
        rows = [[-3.5, 0], [0.1, 0], [4.0, 0]]
        results = compare_resolution(rows, 2, [8, 3])
        self.assertEqual([entry["bits"] for entry in results], [3, 8])
        self.assertLess(results[1]["worst_error"], results[0]["worst_error"])
        report = edge_report(Grid.read(results[0]["grid"]), [4, 0])
        self.assertEqual(report["axes"][0]["upper_headroom"], 0)
