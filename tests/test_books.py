from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from motion_codes.codebooks import Codebook, Vault, confusion_grid
from motion_codes.diagnostics.sample import codebook
from tests.common import LocalBench


class TestBooks(LocalBench):
    def test_tie_prefers_stable_slot_code(self):
        report = self.desk.vault.get("old").classify([4, 0])
        self.assertEqual(report["code"], 10)
        self.assertEqual(report["label"], "rotate")
        self.assertEqual(report["margin"], 0)

    def test_definition_is_immutable(self):
        retry = self.desk.save(codebook("old"))
        self.assertEqual(retry["digest"], self.desk.vault.get("old").digest)
        with self.assertRaisesRegex(ValueError, "different coordinates"):
            self.desk.save(codebook("old", tap=[3, 0]))
        self.assertEqual(self.desk.vault.get("old").decode(20)["axes"], [0, 0])

    def test_activation_requires_current_epoch(self):
        self.desk.save(codebook("new", tap=[3, 0]))
        with self.assertRaisesRegex(ValueError, "changed to 1"):
            self.desk.switch(dict(name="new", epoch=0))
        self.assertEqual(self.desk.switch(dict(name="new", epoch=1))["epoch"], 2)
        self.assertEqual([item["book"] for item in self.desk.vault.catalog()], ["new", "old"])

    def test_delta_preserves_physical_coordinate_movement(self):
        before = Codebook(codebook("old"))
        after = Codebook(codebook("new", tap=[3, -1]))
        result = before.delta(after)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["code"], 20)
        self.assertEqual(result[0]["motion"], [3, -1])

    def test_boundary_counts_tie_points_and_visual_cells(self):
        report = confusion_grid(Codebook(codebook("old")), [3, 6, 0, 2], 1)
        self.assertEqual(report["x_coordinates"], [3, 4, 5])
        self.assertEqual(report["rows"][0]["codes"], [20, 10, 10])
        self.assertEqual(report["tied_points"], 2)

    def test_reopen_keeps_saved_grid_and_activation(self):
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / "books.db"
            first = Vault(path)
            old = Codebook(codebook("old"))
            first.register(old)
            first.switch("old", 0)
            first.db.close()
            another = Vault(path)
            try:
                current, epoch = another.latest()
                self.assertEqual(current.digest, old.digest)
                self.assertEqual(epoch, 1)
            finally:
                another.db.close()
