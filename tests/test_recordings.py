from motion_codes.recordings import Tape, align
from tests.common import LocalBench


class TestRecordings(LocalBench):
    def sample(self, **extra):
        return dict(device="w7", sequence=1, ticks=[80, 85, 87], codes="140a14") | extra

    def test_tick_order_and_byte_alignment(self):
        for change, message in (({"ticks": [1, 1, 2]}, "increasing"), ({"codes": "14"}, "one hex")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                Tape.read(self.sample(**change))

    def test_cut_is_half_open_and_preserves_sparse_times(self):
        tape = Tape.read(self.sample())
        self.assertEqual(list(tape.slice(80, 87)), [(80, 20), (85, 10)])
        self.assertEqual(list(tape.slice(82, 85)), [])

    def test_save_validates_unknown_slot(self):
        with self.assertRaisesRegex(KeyError, "unknown gesture slot"):
            self.desk.library.save(self.sample(codes="ff0000"))
        self.assertFalse(self.desk.library.list_recordings("w7"))

    def test_capture_returns_actual_device_codes_and_sparse_timeline(self):
        package = self.package()["package"]
        samples = [{"tick": 1, "axes": [0, 0]}, {"tick": 5, "axes": [8, 0]}]
        result = self.desk.library.capture(package, "w7", 1, samples)
        self.assertEqual(result["recording"]["codes"], "140a")
        output = self.desk.library.timeline("w7", 1)
        self.assertEqual(output["summary"]["idle"], 3)
        self.assertEqual(output["summary"]["transitions"][0]["tick"], 5)
        self.assertEqual(output["samples"][0]["axes"], [0, 0])

    def test_recording_retry_rejects_conflicting_content(self):
        package = self.package()["package"]
        first = self.desk.library.save(self.sample(), package)
        self.assertEqual(first, self.desk.library.save(self.sample(codes="140A14"), package))
        with self.assertRaisesRegex(ValueError, "changed content or package"):
            self.desk.library.save(self.sample(codes="140a0a"), package)
        self.assertEqual(len(self.desk.library.list_recordings("w7")), 1)

    def test_alignment_compares_only_matchable_ticks(self):
        self.desk.library.save(self.sample())
        self.desk.library.save(self.sample(sequence=2, ticks=[80, 84, 85], codes="0a140a"))
        a = self.desk.library.timeline("w7", 1)
        b = self.desk.library.timeline("w7", 2)
        report = align(a, b)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["after_only"], [84])
        self.assertEqual(report["before_only"], [87])
        self.assertEqual(report["changes"], [dict(tick=80, before="tap", after="rotate")])
        self.assertAlmostEqual(report["rms_coordinate_delta"], 8 / 2**0.5)
