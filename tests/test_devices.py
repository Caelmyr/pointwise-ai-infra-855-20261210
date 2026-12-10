from motion_codes.codebooks import Codebook
from motion_codes.devices import compare_approvals, decode, encode, evaluate
from motion_codes.diagnostics.sample import DEMO_PROBES, codebook
from tests.common import LocalBench


class TestDevices(LocalBench):
    def test_empty_probes_decline_install(self):
        result = self.desk.issue(dict(name="old", device="slow", probes=[]))
        self.assertEqual(result["status"], "rejected")
        self.assertIsNone(result["report"]["accuracy"])
        self.assertEqual(self.desk.installer.installs("slow"), [])

    def test_missing_safety_label_blocks_perfect_probe_subset(self):
        report = evaluate(Codebook(codebook("trial")), DEMO_PROBES[:1], ["rotate"])
        self.assertEqual(report["accuracy"], 1)
        self.assertFalse(report["accepted"])
        self.assertEqual(report["safety_missing"], ["rotate"])

    def test_issue_and_classify_uses_package_book(self):
        package = self.package()
        self.desk.save(codebook("new", tap=[3, 0]))
        self.desk.switch(dict(name="new", epoch=1))
        old = self.desk.installer.classify(package["package"], "w7", [4, 0])
        self.assertEqual(old["book"], "old")
        self.assertEqual(old["label"], "rotate")

    def test_cross_device_ticket_is_rejected(self):
        package = self.package("a")
        with self.assertRaisesRegex(ValueError, "different wristband"):
            self.desk.installer.classify(package["package"], "b", [0, 0])
        self.assertEqual(self.desk.installer.installs("a"), [package])

    def test_transport_detects_corruption_and_truncation(self):
        package = self.package()
        packet = encode(package)
        self.assertEqual(decode(packet), package)
        with self.assertRaisesRegex(ValueError, "checksum"):
            decode(packet[:-1] + bytes((packet[-1] ^ 1,)))
        with self.assertRaisesRegex(ValueError, "length"):
            decode(packet[:-1])

    def test_comparison_names_the_changed_probe(self):
        probe = [dict(clip="edge", label="tap", axes=[4, 0])]
        before = evaluate(Codebook(codebook("old")), probe)
        after = evaluate(Codebook(codebook("new", tap=[3, 0])), probe)
        result = compare_approvals(before, after)
        self.assertEqual(result["changes"], [dict(clip="edge", before="rotate", after="tap", improved=True, expected="tap")])
