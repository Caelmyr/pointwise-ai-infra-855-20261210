#!/usr/bin/env python3
"""End-to-end verification for the single-slot field maintenance cycle (task 855).

Runs the whole procedure from the task brief against a real ``motion_codes serve``
process over HTTP, restarts that process to prove the write ledger survives, and writes
machine-readable evidence to ``verification/field-cycle-report.json`` plus a Markdown
transcript. Standard library only; the server subprocess gets ``PYTHONPATH=src``.

Usage:
    python3 scripts/verify_field_cycle.py [--db verification/field-cycle.sqlite3]
                                         [--port 18591]
"""

import argparse
import csv
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFY_DIR = ROOT / "verification"

GRID = {"step": [1, 1], "bits": 8}
ORIGINAL_BOOK = "field-original-855"
CYCLE = "field-cycle-855"
MIRROR_CYCLE = "mirror-check-855"
CONFLICT_CYCLE = "conflict-check-855"
DEVICE = "wrist-field-855"
SAFETY_PROBES = [
    {"clip": "safety-tap-(0,0)", "label": "tap", "axes": [0, 0]},
    {"clip": "safety-rotate-(8,0)", "label": "rotate", "axes": [8, 0]},
]
SAFETY_LABELS = ["tap", "rotate"]
RULE = "motion-then-manifest"


class CheckReport:
    def __init__(self):
        self.checks = []
        self.observations = {}

    def check(self, step, name, condition, detail=""):
        ok = bool(condition)
        self.checks.append(dict(step=step, name=name, ok=ok, detail=str(detail)))
        print(f"[{'PASS' if ok else 'FAIL'}] {step} :: {name}"
              + (f" — {detail}" if detail and not ok else ""))
        return ok

    def set(self, key, value):
        self.observations[key] = value

    @property
    def all_passed(self):
        return all(item["ok"] for item in self.checks)


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.transcript = []

    def call(self, path, payload=None, method="POST"):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(self.base + path, data=data, headers=headers,
                                         method=method)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = response.status
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            status = exc.code
            body = json.loads(exc.read().decode("utf-8"))
        self.transcript.append(dict(path=path, payload=payload, status=status, response=body))
        return status, body

    def ok(self, path, payload):
        status, body = self.call(path, payload)
        if status != 200:
            raise AssertionError(f"{path} expected HTTP 200, got {status}: {body}")
        return body

    def expect_error(self, path, payload, expected_status, fragment):
        status, body = self.call(path, payload)
        error = body.get("error", "") if isinstance(body, dict) else str(body)
        ok = status == expected_status and fragment in error
        return ok, status, error


class Server:
    def __init__(self, db, port, log_path):
        self.db = Path(db)
        self.port = port
        self.log_path = Path(log_path)
        self.proc = None
        self.log_handle = None

    def start(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.log_handle = self.log_path.open("wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "motion_codes", "--db", str(self.db),
             "serve", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(ROOT), env=env, stdout=self.log_handle, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited early; see {self.log_path}")
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/healthz", timeout=2) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.25)
        raise RuntimeError("server did not become healthy within 30s")

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.log_handle is not None:
            self.log_handle.close()


def free_port(preferred):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]


def load_sample_windows(report):
    """Derive the round windows from sample_data/training.csv.

    The two stations reuse the local serial ``take-7`` for their tap row (and
    ``spin-4`` for rotate); identity is (station, serial), so these are four windows.
    """
    csv_path = ROOT / "sample_data" / "training.csv"
    with csv_path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    local_serial = {("A", "tap"): "take-7", ("B", "tap"): "take-7",
                     ("A", "rotate"): "spin-4", ("B", "rotate"): "spin-4"}
    windows = []
    sums = {}
    masses = {}
    for row in rows:
        key = (row["station"], row["label"])
        axes = [float(row["axis0"]), float(row["axis1"])]
        mass = float(row["mass"])
        windows.append(dict(serial=local_serial[key], station=row["station"],
                            label=row["label"], mass=mass, active=row["active"] == "on",
                            axes=axes))
        label = row["label"]
        sums.setdefault(label, [0.0, 0.0])
        masses[label] = masses.get(label, 0.0) + mass
        for i, value in enumerate(axes):
            sums[label][i] += value * mass
    aggregates = {label: [round(value / masses[label], 6) for value in sums[label]]
                  for label in sorted(sums)}
    report.set("csv_aggregates", aggregates)
    report.check("sample", "training.csv weighted aggregates are tap (3,0) / rotate (5,0)",
                 aggregates == {"rotate": [5.0, 0.0], "tap": [3.0, 0.0]}, aggregates)
    return windows


def round_document(cycle=CYCLE, book=ORIGINAL_BOOK, gestures=None, rule=RULE):
    return dict(cycle=cycle, book=book, grid=GRID, stations=["A", "B"], device=DEVICE,
                rule=rule,
                gestures=gestures or [
                    {"label": "tap", "stations": ["A", "B"]},
                    {"label": "rotate", "stations": ["A", "B"]}])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(VERIFY_DIR / "field-cycle.sqlite3"))
    parser.add_argument("--port", type=int, default=18591)
    parser.add_argument("--no-fresh-db", action="store_true")
    args = parser.parse_args()

    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db)
    if not args.no_fresh_db:
        for suffix in ("", "-wal", "-shm"):
            try:
                (Path(str(db_path) + suffix)).unlink()
            except FileNotFoundError:
                pass
    port = free_port(args.port)
    base = f"http://127.0.0.1:{port}"
    report = CheckReport()
    client = Client(base)
    server = Server(db_path, port, VERIFY_DIR / "server-phase1.log")
    fatal = None
    old_pkg = new_pkg = first_flash = None
    try:
        windows = load_sample_windows(report)
        report.set("windows", windows)

        print(f"\n== starting server on {base} (db={db_path}) ==")
        server.start()
        routes = client.call("/routes", method="GET")[1]
        report.check("server", "GET /routes lists the refresh routes",
                     all(route in routes["post"] for route in
                         ("/refresh/register", "/refresh/ingest", "/refresh/evaluate",
                          "/refresh/status", "/refresh/flash", "/packages/inspect")),
                     routes.get("post"))

        # 1. Register the original codebook and activate it.
        client.ok("/books/save", dict(name=ORIGINAL_BOOK, grid=GRID, slots=[
            dict(code=20, label="tap", cells=[0, 0]),
            dict(code=10, label="rotate", cells=[8, 0])]))
        switched = client.ok("/books/switch", dict(name=ORIGINAL_BOOK, epoch=0))
        report.check("round-0", "original codebook activated at epoch 1",
                     switched["epoch"] == 1, switched)

        # 2. Issue the old package with the fixed independent safety probes.
        old_issue = client.ok("/packages/issue", dict(
            device=DEVICE, name=ORIGINAL_BOOK, probes=SAFETY_PROBES,
            safety=SAFETY_LABELS, minimum=1))
        old_pkg = old_issue["package"]["package"]
        report.set("packages", {"old": {"id": old_pkg, "book": ORIGINAL_BOOK,
                                        "digest": old_issue["package"]["digest"]}})
        report.check("round-0", "old package passes (0,0)->tap20 and (8,0)->rotate10 safety",
                     old_issue["report"]["accepted"]
                     and [(p["clip"], p["code"]) for p in old_issue["report"]["probes"]]
                     == [("safety-tap-(0,0)", 20), ("safety-rotate-(8,0)", 10)],
                     old_issue["report"])

        # 3. Register the same-round manifest.
        registered = client.ok("/refresh/register", round_document())
        report.check("round-1", "cycle registered with composite identity manifest",
                     registered["cycle"]["status"] == "registered"
                     and [g["label"] for g in registered["cycle"]["spec"]["gestures"]]
                     == ["tap", "rotate"], registered["cycle"])

        # 4. Sharded, out-of-order, tail, padding and consistent-resend ingestion.
        by_key = {(w["station"], w["serial"], w["label"]): w for w in windows}
        a_tap = by_key[("A", "take-7", "tap")]
        b_tap = by_key[("B", "take-7", "tap")]
        a_rot = by_key[("A", "spin-4", "rotate")]
        b_rot = by_key[("B", "spin-4", "rotate")]
        shard_calls = [
            ("B-tail-out-of-order", "B-tail", [b_rot]),
            ("A-micro-batch", "A-micro", [a_tap, a_rot]),
            ("B-micro-batch", "B-micro", [b_tap]),
            ("empty-padding-block", "pad-empty", []),
            ("padded-fixed-width-duplicate", "pad-dup", [a_tap, a_tap]),
            ("consistent-full-resend", "resend-once", windows),
        ]
        receipts = []
        for step, chunk, rows in shard_calls:
            receipt = client.ok("/refresh/ingest",
                                dict(cycle=CYCLE, chunk=chunk, captures=rows))
            receipts.append(dict(step=step, **{k: receipt[k] for k in
                                               ("received", "added", "repeated",
                                                "station_filtered", "windows")}))
        report.set("ingest_receipts", receipts)
        final_receipt = receipts[-1]
        report.check("shard", "four composite windows merge; resend adds nothing",
                     receipts[0]["added"] == 1 and receipts[1]["added"] == 2
                     and receipts[2]["added"] == 1 and final_receipt["added"] == 0
                     and final_receipt["repeated"] == 4
                     and receipts[3]["received"] == 0 and receipts[4]["repeated"] == 2,
                     receipts)

        # 5. Coverage/missing through the actual entry, with chunk-size invariance.
        views = {}
        for chunk_size in (1, 2, 64):
            views[chunk_size] = client.ok("/refresh/evaluate",
                                         dict(cycle=CYCLE, chunk=chunk_size))
        cells_by_chunk = {str(k): {c["label"]: c["cells"] for c in v["candidates"]}
                          for k, v in views.items()}
        report.set("cells_by_chunk", cells_by_chunk)
        report.check("shard", "chunk 1/2/64 yields identical integer slots tap(3,0) rotate(5,0)",
                     all(cells == {"tap": [3, 0], "rotate": [5, 0]}
                         for cells in cells_by_chunk.values()), cells_by_chunk)
        view = views[64]
        coverage_ok = (not view["missing"]
                       and {(r["label"], r["station"]): r["count"] for r in view["coverage"]}
                       == {("tap", "A"): 1, ("tap", "B"): 1,
                           ("rotate", "A"): 1, ("rotate", "B"): 1})
        report.check("coverage", "every registered gesture has A+B valid coverage; missing=[]",
                     coverage_ok, dict(missing=view["missing"], coverage=view["coverage"]))
        selection = view["selection"]
        report.set("selection", selection)
        report.check("select", "two candidates pass; rule deterministically selects tap slot 20",
                     selection["chosen_label"] == "tap"
                     and selection["chosen_code"] == 20
                     and [(r["label"], r["motion_l1"], r["chosen"]) for r in selection["ranking"]]
                     == [("tap", 3, True), ("rotate", 3, False)], selection)

        # Stateless shard plan with reversed rows must agree.
        plan = client.ok("/refresh/plan",
                         {k: v for k, v in round_document().items() if k != "cycle"}
                         | dict(captures=list(reversed(windows)), chunk=1))
        report.check("shard", "stateless /refresh/plan on reversed rows agrees",
                     {c["label"]: c["cells"] for c in plan["candidates"]}
                     == {"tap": [3, 0], "rotate": [5, 0]})

        # 6. Mirror replay: B rotate replaced by unregistered mirror -> rotate coverage fails.
        client.ok("/refresh/register", round_document(MIRROR_CYCLE))
        mirror_rows = [dict(w) for w in windows]
        mirror_rows[3] = dict(mirror_rows[3], label="mirror")
        client.ok("/refresh/ingest", dict(cycle=MIRROR_CYCLE, chunk="mirror",
                                          captures=mirror_rows))
        client.ok("/refresh/ingest", dict(cycle=MIRROR_CYCLE, chunk="mirror-resend",
                                          captures=mirror_rows))
        mirror_view = client.ok("/refresh/evaluate", dict(cycle=MIRROR_CYCLE))
        report.set("mirror", dict(missing=mirror_view["missing"],
                                  unregistered=mirror_view["unregistered_labels"],
                                  eligible={c["label"]: c["eligible"]
                                            for c in mirror_view["candidates"]},
                                  chosen=mirror_view["selection"]["chosen_label"]))
        report.check("mirror", "unregistered mirror replacement blocks rotate B coverage",
                     mirror_view["missing"]
                     == [dict(label="rotate", station="B", additional=1)]
                     and mirror_view["unregistered_labels"] == ["mirror"]
                     and {c["label"]: c["eligible"] for c in mirror_view["candidates"]}
                     == {"tap": True, "rotate": False}
                     and mirror_view["selection"]["chosen_label"] == "tap",
                     report.observations["mirror"])

        # 7. Conflict replay explicitly blocks the affected candidate and cannot flash.
        client.ok("/refresh/register", round_document(
            CONFLICT_CYCLE, gestures=[{"label": "tap", "stations": ["A", "B"]}]))
        client.ok("/refresh/ingest", dict(cycle=CONFLICT_CYCLE, captures=[a_tap, b_tap]))
        conflict_receipt = client.ok("/refresh/ingest", dict(
            cycle=CONFLICT_CYCLE, captures=[dict(a_tap, axes=[9, 0])]))
        conflict_view = client.ok("/refresh/evaluate", dict(cycle=CONFLICT_CYCLE))
        ok, status, error = client.expect_error(
            "/refresh/flash", dict(cycle=CONFLICT_CYCLE, probes=[]), 400,
            "no eligible refresh candidate")
        conflict_status = client.ok("/refresh/status", dict(cycle=CONFLICT_CYCLE))
        report.set("conflict", dict(receipt=conflict_receipt["conflicts"],
                                    blocked=conflict_view["blocked"],
                                    flash_status=status, flash_error=error,
                                    writes=conflict_status["writes"]))
        report.check("conflict", "same (A,take-7) different content blocks tap and flash is 400",
                     bool(conflict_receipt["conflicts"])
                     and conflict_view["candidates"][0]["block_reasons"]
                     == ["window-conflict", "missing-station-coverage"]
                     and ok and conflict_status["writes"] == 0,
                     report.observations["conflict"])

        # 8. Flash the one chosen slot through the real issuance path with safety re-verification.
        first_flash = client.ok("/refresh/flash", dict(
            cycle=CYCLE, probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1))
        new_pkg = first_flash["package"]["package"]
        new_book = first_flash["book"]["name"]
        report.set("packages", {"old": report.observations["packages"]["old"],
                                "new": {"id": new_pkg, "book": new_book,
                                        "digest": first_flash["digest"]}})
        delta = client.ok("/books/delta", dict(before=ORIGINAL_BOOK, after=new_book))
        report.set("slot_delta", delta["changes"])
        flash_checks = [
            first_flash["status"] == "issued" and not first_flash["replayed"],
            first_flash["chosen"]["label"] == "tap" and first_flash["chosen"]["code"] == 20
            and first_flash["chosen"]["cells"] == [3, 0],
            len(delta["changes"]) == 1 and delta["changes"][0]["code"] == 20
            and delta["changes"][0]["before"]["cells"] == [0, 0]
            and delta["changes"][0]["after"]["cells"] == [3, 0],
            first_flash["report"]["accepted"]
            and [(p["actual"], p["code"]) for p in first_flash["report"]["probes"]]
            == [("tap", 20), ("rotate", 10)],
            first_flash["inherited"]["slot_codes"] == [10, 20]
            and first_flash["inherited"]["grid"]["step"] == [1.0, 1.0],
        ]
        report.check("flash", "legal package changes only tap slot 20 to (3,0); safety probes hold",
                     all(flash_checks),
                     dict(chosen=first_flash["chosen"], delta=delta["changes"],
                          report=first_flash["report"]["probes"]))

        # 9. Retry the same issuance in the live process: identical package, one write.
        retry_flash = client.ok("/refresh/flash", dict(
            cycle=CYCLE, probes=SAFETY_PROBES, safety=SAFETY_LABELS, minimum=1))
        main_status = client.ok("/refresh/status", dict(cycle=CYCLE))
        retry_same = (retry_flash["replayed"]
                      and retry_flash["package"]["package"] == new_pkg
                      and retry_flash["digest"] == first_flash["digest"]
                      and main_status["writes"] == 1
                      and main_status["cycle"]["status"] == "flashed")
        report.check("flash", "in-process retry replays the same package and keeps write count 1",
                     retry_same,
                     dict(replay=retry_flash["replayed"],
                          same_package=retry_flash["package"]["package"] == new_pkg,
                          writes=main_status["writes"]))

        # 10. Edge gesture comparison on the actual classification entries.
        edge_probes = [
            {"clip": "edge-(4,0)", "label": "tap", "axes": [4, 0]},
            {"clip": "edge-(3,0)", "label": "tap", "axes": [3, 0]},
        ]
        old_edge = client.ok("/packages/test", dict(name=ORIGINAL_BOOK, probes=edge_probes))
        new_edge = client.ok("/packages/test", dict(name=new_book, probes=edge_probes))
        edge_observation = dict(
            old=[(p["clip"], p["actual"], p["code"]) for p in old_edge["probes"]],
            new=[(p["clip"], p["actual"], p["code"]) for p in new_edge["probes"]])
        report.set("edge_classification", edge_observation)
        report.check("edge", "new package moves the (4,0) tie edge rotate(10)->tap(20); (3,0) stays tap",
                     [p["code"] for p in old_edge["probes"]] == [10, 20]
                     and [p["code"] for p in new_edge["probes"]] == [20, 20],
                     edge_observation)

        # 11. Record the edge readings with the NEW package through the recording entry.
        recording = client.ok("/recordings/capture", dict(
            device=DEVICE, sequence=9001, package=new_pkg,
            readings=[{"tick": 100, "axes": [4, 0]}, {"tick": 101, "axes": [3, 0]}]))
        new_timeline = client.ok("/recordings/read", dict(device=DEVICE, sequence=9001))
        report.set("new_recording", dict(codes=recording["recording"]["codes"],
                                         package=new_timeline["package"],
                                         decoded_book=new_timeline["decoded_book"],
                                         codes_read=[s["code"] for s in new_timeline["samples"]],
                                         axes=[s["axes"] for s in new_timeline["samples"]],
                                         counts=new_timeline["summary"]["counts"]))
        report.check("record", "new-package recording of (4,0),(3,0) is 1414 and reads tap (3,0)",
                     recording["recording"]["codes"] == "1414"
                     and [s["code"] for s in new_timeline["samples"]] == [20, 20]
                     and [s["axes"] for s in new_timeline["samples"]] == [[3.0, 0.0], [3.0, 0.0]]
                     and new_timeline["decoded_book"] == new_book,
                     report.observations["new_recording"])

        # ------------------------------------------------------------- restart phase
        print("\n== restarting the service process on the same database ==")
        server.stop()
        server = Server(db_path, port, VERIFY_DIR / "server-phase2.log")
        server.start()
        report.check("restart", "server process restarted and healthy", True)

        # 12. The write ledger survives restart: retry returns the same result, no new write.
        after_restart_flash = client.ok("/refresh/flash", dict(cycle=CYCLE, probes=[]))
        after_status = client.ok("/refresh/status", dict(cycle=CYCLE))
        cycles = client.ok("/refresh/cycles", {})
        report.check("restart", "post-restart flash retry replays same package; writes remain 1",
                     after_restart_flash["replayed"]
                     and after_restart_flash["package"]["package"] == new_pkg
                     and after_restart_flash["digest"] == first_flash["digest"]
                     and after_status["writes"] == 1
                     and {c["id"]: c["writes"] for c in cycles["cycles"]}
                     .get(CYCLE) == 1,
                     dict(package=after_restart_flash["package"]["package"][:12],
                          writes=after_status["writes"],
                          cycles=[(c["id"], c["status"], c["writes"]) for c in cycles["cycles"]]))

        # 13. Unknown package vs wrong device are explicitly distinguished over HTTP.
        ok_unknown, status_u, err_u = client.expect_error(
            "/recordings/import",
            dict(recording=dict(device=DEVICE, sequence=9101, ticks=[1], codes="14"),
                 package="0" * 64), 404, "unknown device package")
        ok_device, status_d, err_d = client.expect_error(
            "/recordings/import",
            dict(recording=dict(device="wrist-intruder", sequence=9102, ticks=[1], codes="14"),
                 package=old_pkg), 400, "wrong wristband")
        report.set("binding_errors", dict(unknown=dict(status=status_u, error=err_u),
                                          wrong_device=dict(status=status_d, error=err_d)))
        report.check("binding", "unknown package -> 404 explicit; wrong device -> 400 explicit",
                     ok_unknown and ok_device, report.observations["binding_errors"])

        # 14. Late old-code stream containing the changed slot, uploaded with the OLD package.
        late_tape = dict(device=DEVICE, sequence=777001, ticks=[2000, 2001], codes="1414")
        late_import = client.ok("/recordings/import", dict(recording=late_tape, package=old_pkg))
        late_retry = client.ok("/recordings/import", dict(recording=late_tape, package=old_pkg))
        old_timeline = client.ok("/recordings/read",
                                 dict(device=DEVICE, sequence=777001, start=2000, stop=2001))
        old_full = client.ok("/recordings/read", dict(device=DEVICE, sequence=777001))
        report.set("late_old_stream", dict(
            captured_book=late_import["captured_book"],
            retry_identical=late_retry == late_import,
            package=old_timeline["package"], binding_book=old_timeline["binding"]["book"],
            decoded_book=old_timeline["decoded_book"],
            axes_range=[s["axes"] for s in old_timeline["samples"]],
            axes_full=[s["axes"] for s in old_full["samples"]],
            codes=[s["code"] for s in old_full["samples"]]))
        report.check("late-stream", "old-package late tape reads changed slot at OLD coords (0,0)",
                     late_import["captured_book"] == ORIGINAL_BOOK
                     and late_retry == late_import
                     and old_timeline["package"] == old_pkg
                     and old_timeline["binding"]["book"] == ORIGINAL_BOOK
                     and [s["axes"] for s in old_full["samples"]] == [[0.0, 0.0], [0.0, 0.0]]
                     and [s["code"] for s in old_full["samples"]] == [20, 20]
                     and [s["axes"] for s in old_timeline["samples"]] == [[0.0, 0.0]],
                     report.observations["late_old_stream"])

        # 15. Same route after restart gives the same new-package readback.
        new_after = client.ok("/recordings/read", dict(device=DEVICE, sequence=9001))
        report.check("restart", "new recording timeline is identical after restart",
                     new_after["package"] == new_timeline["package"]
                     and [s["axes"] for s in new_after["samples"]]
                     == [s["axes"] for s in new_timeline["samples"]]
                     and new_after["decoded_book"] == new_timeline["decoded_book"])

        # 16. Package identities and coordinates side by side.
        old_inspect = client.ok("/packages/inspect", dict(package=old_pkg))
        new_inspect = client.ok("/packages/inspect", dict(package=new_pkg))
        ok_mismatch, status_m, err_m = client.expect_error(
            "/packages/inspect", dict(package=new_pkg, device="wrist-intruder"),
            400, "bound to wristband")
        report.set("package_identity", dict(
            old=dict(id=old_inspect["package"], device=old_inspect["device"],
                     book=old_inspect["book"], digest=old_inspect["digest"],
                     slots={str(s["code"]): s["cells"] for s in old_inspect["slots"]}),
            new=dict(id=new_inspect["package"], device=new_inspect["device"],
                     book=new_inspect["book"], digest=new_inspect["digest"],
                     slots={str(s["code"]): s["cells"] for s in new_inspect["slots"]}),
            mismatch_status=status_m, mismatch_error=err_m))
        report.check("identity", "old/new packages have distinct ids/digests and the one-slot coordinate delta",
                     old_inspect["package"] != new_inspect["package"]
                     and old_inspect["digest"] != new_inspect["digest"]
                     and {s["code"]: s["cells"] for s in old_inspect["slots"]} == {10: [8, 0], 20: [0, 0]}
                     and {s["code"]: s["cells"] for s in new_inspect["slots"]} == {10: [8, 0], 20: [3, 0]}
                     and old_inspect["device"] == new_inspect["device"] == DEVICE and ok_mismatch,
                     report.observations["package_identity"])

        # 17. Same recording cannot rebind package or change codes.
        ok_rebind, status_r, err_r = client.expect_error(
            "/recordings/import", dict(recording=late_tape, package=new_pkg),
            400, "changed content or package")
        ok_codes, status_c, err_c = client.expect_error(
            "/recordings/import",
            dict(recording=dict(device=DEVICE, sequence=777001, ticks=[2000, 2001],
                                codes="140a"), package=old_pkg),
            400, "changed content or package")
        ok_missing_tape, status_t, err_t = client.expect_error(
            "/recordings/read", dict(device=DEVICE, sequence=999999), 404,
            "recording does not exist")
        report.check("binding", "recording rebind/code-change rejected; unknown read is 404",
                     ok_rebind and ok_codes and ok_missing_tape,
                     dict(rebind=(status_r, err_r), code_change=(status_c, err_c),
                          missing=(status_t, err_t)))

    except Exception as exc:  # noqa: BLE001 - report every failure to the artifact
        fatal = repr(exc)
        print(f"\nFATAL: {fatal}", file=sys.stderr)
    finally:
        server.stop()
        report.set("server_logs", {"phase1": str(VERIFY_DIR / "server-phase1.log"),
                                   "phase2": str(VERIFY_DIR / "server-phase2.log")})
        artifact = dict(
            task="gsb_solo_855_1 single-slot field refresh",
            generated_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            base_url=base, db=str(db_path), port=port,
            selection_rule=RULE, chosen=report.observations.get("selection", {}).get("chosen_label"),
            all_passed=report.all_passed and fatal is None, fatal=fatal,
            checks=report.checks, observations=report.observations,
            http_transcript=client.transcript)
        (VERIFY_DIR / "field-cycle-report.json").write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        write_markdown(artifact)
        passed = sum(1 for c in report.checks if c["ok"])
        print(f"\n== {passed}/{len(report.checks)} checks passed; "
              f"report: {VERIFY_DIR / 'field-cycle-report.json'} ==")
        return 0 if artifact["all_passed"] else 1


def write_markdown(artifact):
    lines = ["# 现场单槽刷新验证记录 (task 855)", "",
             f"- 时间: {artifact['generated_at']}",
             f"- 数据库: `{artifact['db']}`",
             f"- 服务: `{artifact['base_url']}` (含一次真实进程重启)",
             f"- 刷写规则: `{artifact['selection_rule']}`",
             f"- 本轮采用槽: **{artifact.get('chosen')}**",
             f"- 总体: **{'全部通过' if artifact['all_passed'] else '存在失败'}**",
             ""]
    if artifact.get("fatal"):
        lines += [f"## FATAL\n\n```\n{artifact['fatal']}\n```", ""]
    lines += ["## 检查步骤", "", "| # | 阶段 | 检查 | 结果 | 细节 |",
              "|---|---|---|---|---|"]
    for index, check in enumerate(artifact["checks"], 1):
        detail = check["detail"].replace("|", "\\|").replace("\n", " ")[:240]
        lines.append(f"| {index} | {check['step']} | {check['name']} | "
                     f"{'✅' if check['ok'] else '❌'} | {detail} |")
    obs = artifact["observations"]
    lines += ["", "## 关键证据", ""]
    for key in ("csv_aggregates", "cells_by_chunk", "selection", "edge_classification",
                "new_recording", "late_old_stream", "package_identity", "binding_errors",
                "mirror", "conflict", "slot_delta"):
        if key in obs:
            lines += [f"### {key}", "", "```json",
                      json.dumps(obs[key], ensure_ascii=False, indent=2, allow_nan=False)[:6000],
                      "```", ""]
    (VERIFY_DIR / "field-cycle-report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
