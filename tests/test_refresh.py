"""Tests for sharded refresh rounds, the one-slot write ledger and bound readback."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import unittest

from motion_codes.application import Workstation
from motion_codes.diagnostics.sample import codebook, reference_captures
from motion_codes.refresh import RoundSpec, choose, merge_raw_rows  # noqa: F401


GRID = {"step": [1, 1], "bits": 8}
SAFETY_PROBES = [
    {"clip": "safety-tap-at-zero", "label": "tap", "axes": [0, 0]},
    {"clip": "safety-rotate-at-eight", "label": "rotate", "axes": [8, 0]},
]
SAFETY_LABELS = ["tap", "rotate"]
DEVICE = "wrist-855"
CYCLE = "field-cycle-855"


def sample_windows():
    """The training.csv A/B vectors with station-local serial reuse (take-7 on both stations)."""
    return [
        dict(serial="take-7", station="A", label="tap", axes=[2, 0], mass=1, active=True),
        dict(serial="take-7", station="B", label="tap", axes=[4, 0], mass=1, active=True),
        dict(serial="spin-4", station="A", label="rotate", axes=[4, 0], mass=1, active=True),
        dict(serial="spin-4", station="B", label="rotate", axes=[6, 0], mass=1, active=True),
    ]


def round_document(cycle=CYCLE, book="old", **over):
    doc = dict(cycle=cycle, book=book, grid=dict(GRID), stations=["A", "B"], device=DEVICE,
               gestures=[{"label": "tap", "stations": ["A", "B"]},
                          {"label": "rotate", "stations": ["A", "B"]}])
    doc.update(over)
    return doc


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.desk = Workstation(":memory:")
        self.addCleanup(self.desk.close)
        self.desk.save(codebook("old"))
        self.desk.switch(dict(name="old", epoch=0))

    def register(self, doc=None):
        return self.desk.call("/refresh/register", doc or round_document())

    def ingest(self, rows, cycle=CYCLE, chunk=None):
        return self.desk.call("/refresh/ingest",
                             dict(cycle=cycle, captures=rows, **({"chunk": chunk} if chunk else {})))

    def evaluate(self, cycle=CYCLE, chunk=64):
        return self.desk.call("/refresh/evaluate", dict(cycle=cycle, chunk=chunk))

    def test_composite_identity_distinguishes_reused_local_serials(self):
        merged = merge_raw_rows([
            dict(serial="take-7", station="A", label="tap", axes=[2, 0]),
            dict(serial="take-7", station="B", label="tap", axes=[4, 0]),
        ], 2, ["A", "B"])
        self.assertEqual([(c.station, c.serial) for c in merged.included],
                         [("A", "take-7"), ("B", "take-7")])
        self.assertEqual(merged.repeated, 0)

        self.register()
        receipt = self.ingest(sample_windows())
        self.assertEqual(receipt["added"], 4)
        view = self.evaluate()
        self.assertEqual(view["windows"]["unique"], 4)
        self.assertEqual(view["missing"], [])
        cells = {c["label"]: c["cells"] for c in view["candidates"]}
        self.assertEqual(cells, {"tap": [3, 0], "rotate": [5, 0]})
        self.assertTrue(all(c["eligible"] for c in view["candidates"]))

    def test_consistent_resend_is_deduplicated_once(self):
        self.register()
        rows = sample_windows()
        for row in rows:  # one row per shard, in arbitrary order
            self.ingest([row], chunk=f"shard-{row['station']}-{row['label']}")
        receipt = self.ingest(rows, chunk="full-resend")
        self.assertEqual(receipt["added"], 0)
        self.assertEqual(receipt["repeated"], 4)
        view = self.evaluate()
        self.assertEqual(view["windows"]["repeated"], 4)
        self.assertEqual({c["label"]: c["cells"] for c in view["candidates"]},
                         {"tap": [3, 0], "rotate": [5, 0]})

    def test_batching_order_tail_padding_and_chunk_size_are_invariant(self):
        self.register()
        rows = sample_windows()
        partitions = [
            ("one-chunk", [rows]),
            ("singletons-reversed", [[row] for row in reversed(rows)]),
            ("chunks-of-three-tail", [rows[0:3], rows[3:], []]),
            ("padded", [rows[:2] + [rows[0]], rows[2:] + [rows[3], rows[3]]]),
        ]
        expected = None
        for name, chunks in partitions:
            cycle = f"inv-{name.replace('-', '')}"[:32]
            self.desk.call("/refresh/register", round_document(cycle=cycle))
            for index, chunk_rows in enumerate(chunks):
                self.desk.call("/refresh/ingest",
                               dict(cycle=cycle, chunk=index, captures=chunk_rows))
            for chunk_size in (1, 2, 64):
                view = self.desk.call("/refresh/evaluate", dict(cycle=cycle, chunk=chunk_size))
                cells = {c["label"]: (c["raw"], c["cells"], c["used"], c["mass"])
                         for c in view["candidates"]}
                if expected is None:
                    expected = cells
                self.assertEqual(cells, expected, msg=f"{name} chunk={chunk_size}")
        # The padded partition duplicates two windows inside chunks; dedupe still yields one fit.
        padded_view = self.desk.call("/refresh/evaluate", dict(cycle="inv-padded"))
        self.assertEqual(padded_view["windows"]["unique"], 4)
        self.assertEqual({c["label"]: c["used"] for c in padded_view["candidates"]},
                         {"tap": 2, "rotate": 2})

    def test_stateless_plan_matches_stored_cycle_and_legacy_fit(self):
        doc = {key: value for key, value in round_document().items() if key != "cycle"}
        doc.update(captures=list(reversed(sample_windows())), chunk=1)
        plan = self.desk.call("/refresh/plan", doc)
        self.assertEqual({c["label"]: c["cells"] for c in plan["candidates"]},
                         {"tap": [3, 0], "rotate": [5, 0]})
        # The preserved whole-batch path still fits the same vectors when serials are unique
        # across the batch (as in sample_data/training.csv with a1..b2).
        legacy = self.desk.call("/fit", dict(grid=GRID, captures=reference_captures(), chunk=3))
        legacy_cells = {c["label"]: c["cells"] for c in legacy["centers"]}
        self.assertEqual(legacy["status"], "ready")
        self.assertEqual(legacy_cells, {"tap": [3, 0], "rotate": [5, 0]})
        # And the legacy serial-keyed path explicitly flags the cross-station serial reuse
        # that the new composite (station, serial) window identity is built to accept.
        reused = self.desk.call("/fit", dict(grid=GRID, captures=sample_windows()))
        self.assertEqual(reused["status"], "rejected")
        self.assertTrue(any("conflicting serial take-7" in r["problem"]
                            for r in reused["input"]["rejected"]))

    def test_mirror_replay_fails_rotate_coverage(self):
        self.register(round_document(cycle="mirror-check"))
        rows = sample_windows()
        mirror_rows = [dict(row) for row in rows]
        mirror_rows[3] = dict(mirror_rows[3], label="mirror")  # B rotate vector/weight unchanged
        self.ingest(mirror_rows, cycle="mirror-check")
        view = self.evaluate("mirror-check")
        self.assertEqual(view["missing"],
                         [dict(label="rotate", station="B", additional=1)])
        self.assertEqual(view["unregistered_labels"], ["mirror"])
        by_label = {c["label"]: c for c in view["candidates"]}
        self.assertTrue(by_label["tap"]["eligible"])
        self.assertFalse(by_label["rotate"]["eligible"])
        self.assertIn("missing-station-coverage", by_label["rotate"]["block_reasons"])
        self.assertEqual(view["selection"]["chosen_label"], "tap")

    def test_conflict_blocks_only_the_conflicting_candidate(self):
        self.register()
        self.ingest(sample_windows())
        conflict = self.ingest([dict(serial="take-7", station="A", label="tap", axes=[9, 0])])
        self.assertEqual(conflict["conflicts"][0]["station"], "A")
        view = self.evaluate()
        by_label = {c["label"]: c for c in view["candidates"]}
        self.assertFalse(by_label["tap"]["eligible"])
        self.assertIn("window-conflict", by_label["tap"]["block_reasons"])
        self.assertTrue(by_label["rotate"]["eligible"])
        # Tap is blocked, so the rule's tie-break now lands on the clean rotate candidate.
        self.assertEqual(view["selection"]["chosen_label"], "rotate")

        # A tap-only round whose only candidate is conflicted cannot flash at all.
        tap_only = round_document(cycle="conflict-only",
                                  gestures=[{"label": "tap", "stations": ["A", "B"]}])
        self.register(tap_only)
        self.ingest([dict(serial="take-7", station="A", label="tap", axes=[2, 0]),
                     dict(serial="take-7", station="B", label="tap", axes=[4, 0])],
                    cycle="conflict-only")
        self.ingest([dict(serial="take-7", station="A", label="tap", axes=[9, 0])],
                    cycle="conflict-only")
        with self.assertRaisesRegex(ValueError, "no eligible refresh candidate"):
            self.desk.call("/refresh/flash", dict(cycle="conflict-only", probes=[]))
        self.assertEqual(self.desk.refresh.write_count("conflict-only"), 0)

    def test_registration_validates_manifest_and_grid(self):
        with self.assertRaisesRegex(ValueError, "identical to the registered codebook"):
            self.register(round_document(grid={"step": [2, 1], "bits": 8}))
        with self.assertRaisesRegex(ValueError, "not registered in 'stations'"):
            self.register(round_document(gestures=[{"label": "tap", "stations": ["A", "C"]},
                                                   {"label": "rotate", "stations": ["A", "B"]}]))
        with self.assertRaises(KeyError):
            self.register(round_document(book="missing-book"))
        with self.assertRaisesRegex(ValueError, "not a slot"):
            self.register(round_document(gestures=[{"label": "double", "stations": ["A", "B"]}]))
        with self.assertRaisesRegex(ValueError, "unknown selection rule"):
            self.register(round_document(rule="coin-flip"))
        # Re-registering the identical round is idempotent.
        self.register()
        again = self.register()
        self.assertEqual(again["cycle"]["status"], "registered")

    def test_rule_tie_breaks_deterministically(self):
        candidates = [
            dict(label="tap", code=20, manifest_order=0, eligible=True, motion_l1=3),
            dict(label="rotate", code=10, manifest_order=1, eligible=True, motion_l1=3),
        ]
        self.assertEqual(choose(candidates, "motion-then-manifest")["chosen_label"], "tap")
        self.assertEqual(choose(candidates, "motion-then-code")["chosen_label"], "rotate")
        self.assertEqual(choose(list(reversed(candidates)), "manifest-first")["chosen_label"], "tap")
        self.assertIsNone(choose([dict(c, eligible=False) for c in candidates],
                                 "motion-then-manifest")["chosen_label"])

    def test_flash_changes_one_slot_and_keeps_safety_classification(self):
        self.register()
        self.ingest(sample_windows())
        result = self.desk.call("/refresh/flash", dict(
            cycle=CYCLE, probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1))
        self.assertEqual(result["status"], "issued")
        self.assertFalse(result["replayed"])
        self.assertEqual(result["chosen"], dict(label="tap", code=20, before_cells=[0, 0],
                                                cells=[3, 0], motion=[3, 0], motion_l1=3))
        book = result["book"]
        self.assertEqual(book["name"], f"refresh-{CYCLE}")
        self.assertEqual(book["grid"]["step"], [1.0, 1.0])
        self.assertEqual(book["grid"]["zero"], [0.0, 0.0])
        self.assertEqual(book["grid"]["bits"], 8)
        self.assertEqual(book["weights"], [1.0, 1.0])
        slots = {s["code"]: s for s in book["slots"]}
        self.assertEqual(sorted(slots), [10, 20])
        self.assertEqual(slots[20]["label"], "tap")
        self.assertEqual(slots[20]["cells"], [3, 0])   # the one refreshed coordinate
        self.assertEqual(slots[10]["label"], "rotate")
        self.assertEqual(slots[10]["cells"], [8, 0])    # inherited unchanged
        report = result["report"]
        self.assertTrue(report["accepted"])
        self.assertEqual([(p["clip"], p["actual"], p["code"]) for p in report["probes"]],
                         [("safety-tap-at-zero", "tap", 20),
                          ("safety-rotate-at-eight", "rotate", 10)])
        # The package handed to the device is the same deterministic id inspected live.
        inspect = self.desk.call("/packages/inspect", dict(package=result["package"]["package"]))
        self.assertEqual({s["code"]: s["cells"] for s in inspect["slots"]},
                         {10: [8, 0], 20: [3, 0]})
        self.assertEqual(inspect["device"], DEVICE)

        # Edge probes: the canonical (4,0) tie now resolves to tap under the new package.
        edge = [{"clip": "edge-4", "label": "tap", "axes": [4, 0]},
                {"clip": "edge-3", "label": "tap", "axes": [3, 0]}]
        old_report = self.desk.call("/packages/test", dict(name="old", probes=edge))
        new_report = self.desk.call("/packages/test", dict(name=book["name"], probes=edge))
        self.assertEqual([p["code"] for p in old_report["probes"]], [10, 20])
        self.assertEqual([p["code"] for p in new_report["probes"]], [20, 20])

    def test_operator_override_is_persisted_and_replays_the_same_slot(self):
        self.register(round_document(cycle="override-cycle"))
        self.ingest(sample_windows(), cycle="override-cycle")
        first = self.desk.call("/refresh/flash", dict(
            cycle="override-cycle", choose="rotate",
            probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1))
        self.assertEqual(first["status"], "issued")
        self.assertEqual(first["chosen"]["label"], "rotate")
        self.assertEqual(first["chosen"]["code"], 10)
        self.assertEqual({s["code"]: s["cells"] for s in first["book"]["slots"]},
                         {10: [5, 0], 20: [0, 0]})
        self.assertTrue(first["report"]["accepted"])
        retry = self.desk.call("/refresh/flash", dict(cycle="override-cycle"))
        self.assertTrue(retry["replayed"])
        self.assertEqual(retry["chosen"]["label"], "rotate")
        self.assertEqual(retry["chosen"]["code"], 10)
        self.assertEqual(retry["package"]["package"], first["package"]["package"])
        self.assertEqual(self.desk.refresh.write_count("override-cycle"), 1)

    def test_flash_rejects_when_safety_probes_fail(self):
        self.register(round_document(cycle="unsafe-cycle"))
        self.ingest(sample_windows(), cycle="unsafe-cycle")
        bad = [{"clip": "wrong-safety", "label": "rotate", "axes": [0, 0]}]
        result = self.desk.call("/refresh/flash", dict(
            cycle="unsafe-cycle", probes=bad, safety=["rotate"]))
        self.assertEqual(result["status"], "rejected")
        self.assertTrue(result["report"]["safety_failures"])
        self.assertEqual(self.desk.refresh.write_count("unsafe-cycle"), 0)
        status = self.desk.call("/refresh/status", dict(cycle="unsafe-cycle"))
        self.assertEqual(status["cycle"]["status"], "registered")

    def test_recording_readback_uses_bound_package_coordinates(self):
        old_package = self.desk.issue(dict(
            device=DEVICE, name="old", probes=SAFETY_PROBES,
            safety=SAFETY_LABELS, minimum=1))["package"]["package"]
        self.register()
        self.ingest(sample_windows())
        flash = self.desk.call("/refresh/flash", dict(
            cycle=CYCLE, probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1))
        new_package = flash["package"]["package"]
        new_book_name = flash["book"]["name"]
        # Activate the refreshed book: a naive active-book read would return new coordinates.
        self.desk.call("/books/switch", dict(name=new_book_name, epoch=1))

        captured = self.desk.call("/recordings/capture", dict(
            device=DEVICE, sequence=901, package=new_package,
            readings=[{"tick": 100, "axes": [4, 0]}, {"tick": 101, "axes": [3, 0]}]))
        self.assertEqual(captured["recording"]["codes"], "1414")
        timeline = self.desk.call("/recordings/read", dict(device=DEVICE, sequence=901))
        self.assertEqual(timeline["package"], new_package)
        self.assertEqual(timeline["decoded_book"], new_book_name)
        self.assertEqual([s["axes"] for s in timeline["samples"]], [[3.0, 0.0], [3.0, 0.0]])

        # A late old-code stream carrying the changed slot (code 20) is read with OLD coordinates.
        late = dict(device=DEVICE, sequence=777, ticks=[200, 201], codes="1414")
        imported = self.desk.call("/recordings/import", dict(recording=late, package=old_package))
        self.assertEqual(imported["captured_book"], "old")
        old_timeline = self.desk.call("/recordings/read", dict(device=DEVICE, sequence=777))
        self.assertEqual(old_timeline["package"], old_package)
        self.assertEqual(old_timeline["decoded_book"], "old")
        self.assertEqual(old_timeline["binding"]["book"], "old")
        self.assertEqual([s["axes"] for s in old_timeline["samples"]], [[0.0, 0.0], [0.0, 0.0]])
        # Consistent retry returns the same upload result.
        self.assertEqual(self.desk.call("/recordings/import", dict(recording=late,
                                                                   package=old_package)),
                         imported)

        with self.assertRaises(KeyError):
            self.desk.call("/recordings/import",
                           dict(recording=dict(device=DEVICE, sequence=1, ticks=[1], codes="14"),
                                package="0" * 64))
        with self.assertRaisesRegex(ValueError, "wrong wristband"):
            self.desk.call("/recordings/import",
                           dict(recording=dict(device="intruder", sequence=2, ticks=[1],
                                               codes="14"), package=old_package))
        with self.assertRaisesRegex(ValueError, "changed content or package"):
            self.desk.call("/recordings/import", dict(recording=late, package=new_package))
        with self.assertRaises(KeyError):
            self.desk.call("/recordings/read", dict(device=DEVICE, sequence=404))


class RestartLedgerTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "bench.sqlite3"
        with closing(Workstation(self.path)) as desk:
            desk.save(codebook("old"))
            desk.switch(dict(name="old", epoch=0))

    def call(self, route, payload):
        with closing(Workstation(self.path)) as desk:
            return desk.call(route, json.loads(json.dumps(payload)))

    def test_flash_retry_after_restart_does_not_consume_second_write(self):
        self.call("/refresh/register", round_document())
        self.call("/refresh/ingest", dict(cycle=CYCLE, captures=sample_windows()))
        flash_payload = dict(cycle=CYCLE, probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1)
        first = self.call("/refresh/flash", flash_payload)
        self.assertEqual(first["status"], "issued")
        package_id = first["package"]["package"]

        # A fresh Workstation is the in-process equivalent of restarting the service.
        retry = self.call("/refresh/flash", flash_payload)
        self.assertTrue(retry["replayed"])
        self.assertEqual(retry["package"]["package"], package_id)
        self.assertEqual(retry["digest"], first["digest"])

        status = self.call("/refresh/status", dict(cycle=CYCLE))
        self.assertEqual(status["cycle"]["status"], "flashed")
        self.assertEqual(status["writes"], 1)
        self.assertEqual(status["cycle"]["chosen_label"], "tap")
        cycles = self.call("/refresh/cycles", {})
        self.assertEqual([c["id"] for c in cycles["cycles"]], [CYCLE])
        self.assertEqual(cycles["cycles"][0]["writes"], 1)

        # Re-request with empty probes after restart still replays the same signed result.
        again = self.call("/refresh/flash", dict(cycle=CYCLE, probes=[]))
        self.assertEqual(again["package"]["package"], package_id)
        self.assertTrue(again["replayed"])
        self.assertIn("report", again)
        self.assertEqual(self.call("/refresh/status", dict(cycle=CYCLE))["writes"], 1)


class SampleCsvIntegrationTests(unittest.TestCase):
    def test_provided_csv_drives_the_same_working_sample(self):
        csv_path = Path(__file__).resolve().parents[1] / "sample_data" / "training.csv"
        with csv_path.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        local_serial = {("A", "tap"): "take-7", ("B", "tap"): "take-7",
                        ("A", "rotate"): "spin-4", ("B", "rotate"): "spin-4"}
        windows = []
        for row in rows:
            windows.append(dict(
                serial=local_serial[(row["station"], row["label"])],
                station=row["station"], label=row["label"], mass=float(row["mass"]),
                active=row["active"] == "on",
                axes=[float(row["axis0"]), float(row["axis1"])]))
        desk = Workstation(":memory:")
        self.addCleanup(desk.close)
        desk.save(codebook("old"))
        desk.switch(dict(name="old", epoch=0))
        desk.call("/refresh/register", round_document())
        desk.call("/refresh/ingest", dict(cycle=CYCLE, chunk="csv-derived", captures=windows))
        view = desk.call("/refresh/evaluate", dict(cycle=CYCLE))
        self.assertEqual({c["label"]: c["cells"] for c in view["candidates"]},
                         {"tap": [3, 0], "rotate": [5, 0]})
        self.assertEqual(view["selection"]["chosen_label"], "tap")


if __name__ == "__main__":
    unittest.main()
