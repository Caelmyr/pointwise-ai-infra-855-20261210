"""Persistent maintenance rounds: shard ledger, candidate evaluation and guarded single-slot flash.

The SQLite tables make the round survive a service restart. Once a cycle is ``flashed`` its
single slot write is recorded in ``refresh_writes`` (primary key = cycle id) and every later
flash request replays the same deterministic package instead of consuming another write.
"""

import json

from ..codebooks import Codebook, canonical
from ..captures.observation import Capture
from .spec import RoundSpec
from .selection import evaluate_captures, merge_raw_rows


SCHEMA = """
CREATE TABLE IF NOT EXISTS refresh_cycles (
    id TEXT PRIMARY KEY,
    book TEXT NOT NULL,
    spec TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'registered',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    chosen_label TEXT,
    chosen_code INTEGER,
    selection TEXT,
    new_book TEXT,
    package TEXT,
    flash_report TEXT,
    flashed_at TEXT
);
CREATE TABLE IF NOT EXISTS refresh_windows (
    cycle TEXT NOT NULL,
    station TEXT NOT NULL,
    serial TEXT NOT NULL,
    label TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'included',
    occurrences INTEGER NOT NULL DEFAULT 1,
    chunk TEXT,
    PRIMARY KEY (cycle, station, serial)
);
CREATE INDEX IF NOT EXISTS refresh_window_cycle ON refresh_windows(cycle);
CREATE TABLE IF NOT EXISTS refresh_conflicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle TEXT NOT NULL,
    station TEXT NOT NULL,
    serial TEXT NOT NULL,
    label TEXT,
    chunk TEXT,
    detail TEXT NOT NULL,
    seen_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS refresh_ingest_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle TEXT NOT NULL,
    chunk TEXT,
    receipt TEXT NOT NULL,
    seen_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS refresh_writes (
    cycle TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    code INTEGER NOT NULL,
    book TEXT NOT NULL,
    package TEXT NOT NULL,
    rule TEXT NOT NULL,
    selection TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


class RefreshService:
    def __init__(self, vault, installer=None):
        self.vault = vault
        self.installer = installer
        vault.db.executescript(SCHEMA)

    # ---------------------------------------------------------------- registration
    def register(self, document):
        spec = RoundSpec.read(document)
        book = self.vault.get(spec.book)
        if book.grid != spec.grid:
            raise ValueError("round grid must be identical to the registered codebook grid")
        bound = spec.with_book(book)
        for gesture in bound.gestures:
            if gesture.code is None or gesture.before_cells is None:
                raise ValueError(f"gesture {gesture.label} is not a slot in codebook {spec.book}")
        stored_spec = canonical(bound.wire())
        with self.vault.commit() as db:
            existing = db.execute("SELECT spec FROM refresh_cycles WHERE id=?", (spec.cycle,)).fetchone()
            if existing is not None:
                if existing["spec"] != stored_spec:
                    raise ValueError(f"cycle {spec.cycle} is already registered with a different round")
                return self.status(dict(cycle=spec.cycle))
            db.execute("INSERT INTO refresh_cycles(id,book,spec) VALUES(?,?,?)",
                       (spec.cycle, spec.book, stored_spec))
        return self.status(dict(cycle=spec.cycle))

    # ------------------------------------------------------------------ ingestion
    def ingest(self, document):
        cycle_id = document.get("cycle", "maintenance")
        row = self._cycle_row(cycle_id)
        spec = RoundSpec.read(json.loads(row["spec"]))
        rows = document.get("captures", document.get("rows"))
        if not isinstance(rows, list):
            raise ValueError("ingest payload needs a 'captures' array of shard rows")
        chunk = document.get("chunk")
        chunk_token = None if chunk is None else str(chunk)[:64]
        receipt = dict(cycle=cycle_id, chunk=chunk_token, received=len(rows),
                       added=0, repeated=0, station_filtered=0, conflicts=[], rejected=[])
        with self.vault.commit() as db:
            for position, item in enumerate(rows, 1):
                try:
                    capture = Capture.read(item, spec.grid.width)
                except ValueError as exc:
                    receipt["rejected"].append(dict(position=position, chunk=chunk_token,
                                                    problem=str(exc)))
                    continue
                if capture.station not in spec.stations:
                    receipt["station_filtered"] += 1
                    continue
                key_row = db.execute(
                    "SELECT payload,state,occurrences FROM refresh_windows WHERE cycle=? AND station=? AND serial=?",
                    (cycle_id, capture.station, capture.serial)).fetchone()
                wire = canonical(capture.wire())
                if key_row is None:
                    db.execute("""INSERT INTO refresh_windows
                                  (cycle,station,serial,label,payload,state,occurrences,chunk)
                                  VALUES(?,?,?,?,?,'included',1,?)""",
                               (cycle_id, capture.station, capture.serial, capture.label, wire,
                                chunk_token))
                    receipt["added"] += 1
                    continue
                stored = json.loads(key_row["payload"])
                if stored == capture.wire():
                    db.execute("UPDATE refresh_windows SET occurrences=occurrences+1, chunk=? "
                               "WHERE cycle=? AND station=? AND serial=?",
                               (chunk_token, cycle_id, capture.station, capture.serial))
                    receipt["repeated"] += 1
                else:
                    problem = (f"conflicting window {capture.station}/{capture.serial} "
                               f"for label {capture.label}: same station and local serial "
                               "carries different content")
                    detail = dict(position=position, chunk=chunk_token,
                                  station=capture.station, serial=capture.serial,
                                  label=capture.label, problem=problem,
                                  stored=stored, incoming=capture.wire())
                    db.execute("UPDATE refresh_windows SET state='conflict', label=? "
                               "WHERE cycle=? AND station=? AND serial=?",
                               (capture.label, cycle_id, capture.station, capture.serial))
                    db.execute("""INSERT INTO refresh_conflicts
                                  (cycle,station,serial,label,chunk,detail) VALUES(?,?,?,?,?,?)""",
                               (cycle_id, capture.station, capture.serial, capture.label,
                                chunk_token, canonical(detail)))
                    receipt["conflicts"].append({k: detail[k] for k in
                                                 ("station", "serial", "label", "problem")})
            db.execute("INSERT INTO refresh_ingest_log(cycle,chunk,receipt) VALUES(?,?,?)",
                       (cycle_id, chunk_token, canonical(receipt)))
            total = db.execute("SELECT COUNT(*) AS n FROM refresh_windows WHERE cycle=?",
                               (cycle_id,)).fetchone()["n"]
        receipt["windows"] = total
        return receipt

    # ---------------------------------------------------------------- evaluation
    def evaluate_route(self, document):
        cycle_id = document.get("cycle")
        chunk = document.get("chunk", 64)
        if cycle_id:
            return self._stored_view(cycle_id, chunk)
        spec = RoundSpec.read(document)
        book = self.vault.get(spec.book)
        merged = merge_raw_rows(document.get("captures", document.get("rows")),
                               spec.grid.width, spec.stations)
        view = evaluate_captures(
            spec, book, merged.included, conflicts=merged.conflicts, rejected=merged.rejected,
            chunk=chunk, repeated=merged.repeated, station_filtered=merged.station_filtered,
            window_total=len(merged.included) + len({(c["station"], c["serial"])
                                                      for c in merged.conflicts}))
        return view

    def status(self, document):
        cycle_id = document.get("cycle", "maintenance")
        row = self._cycle_row(cycle_id)
        view = self._stored_view(cycle_id, document.get("chunk", 64))
        return dict(cycle=self._cycle_record(row), evaluation=view,
                    writes=self.write_count(cycle_id))

    def list_cycles(self, document):
        device = document.get("device")
        rows = self.vault.db.execute(
            """SELECT c.id,c.book,c.status,c.created_at,c.chosen_label,c.chosen_code,
                      c.new_book,c.package,c.spec
               FROM refresh_cycles c ORDER BY c.rowid""").fetchall()
        cycles = []
        for row in rows:
            spec = json.loads(row["spec"])
            if device is not None and spec.get("device") != device:
                continue
            cycles.append(dict(id=row["id"], book=row["book"], status=row["status"],
                               device=spec.get("device"), created_at=row["created_at"],
                               chosen_label=row["chosen_label"], chosen_code=row["chosen_code"],
                               new_book=row["new_book"], package=row["package"],
                               writes=self.write_count(row["id"])))
        return dict(cycles=cycles)

    def write_count(self, cycle_id):
        return self.vault.db.execute("SELECT COUNT(*) AS n FROM refresh_writes WHERE cycle=?",
                                    (cycle_id,)).fetchone()["n"]

    # --------------------------------------------------------------------- flash
    def flash(self, document):
        cycle_id = document.get("cycle", "maintenance")
        row = self._cycle_row(cycle_id)
        if row["status"] == "flashed":
            return self._replay_flash(row)

        view = self._stored_view(cycle_id, document.get("chunk", 64))
        selection = view["selection"]
        chosen_candidate = None
        override = document.get("choose")
        if override is not None:
            chosen_candidate = next((c for c in view["candidates"] if c["label"] == override), None)
            if chosen_candidate is None:
                raise ValueError(f"cycle {cycle_id} has no candidate labelled {override}")
            if not chosen_candidate["eligible"]:
                raise ValueError(f"candidate {override} is blocked: "
                                 f"{chosen_candidate['block_reasons']}")
            rule = selection["rule"]
            # The ledger must record the slot actually flashed, so replay reconstructs it.
            selection = dict(selection)
            selection.update(chosen_label=chosen_candidate["label"],
                             chosen_code=chosen_candidate["code"],
                             chosen_cells=chosen_candidate["cells"],
                             before_cells=chosen_candidate["before_cells"],
                             motion=chosen_candidate["motion"],
                             motion_l1=chosen_candidate["motion_l1"],
                             rationale=f"operator override selected eligible {override} "
                                        f"instead of the rule winner")
            for ranked in selection["ranking"]:
                ranked["chosen"] = (ranked["label"] == chosen_candidate["label"]
                                    and ranked["code"] == chosen_candidate["code"])
        else:
            if not selection["chosen_label"]:
                blockers = [f"{b['label']}:{','.join(b['reasons'])}" for b in view["blocked"]]
                raise ValueError("no eligible refresh candidate; blocked: " + "; ".join(blockers))
            chosen_candidate = next(c for c in view["candidates"]
                                    if c["label"] == selection["chosen_label"])
            rule = selection["rule"]

        spec = RoundSpec.read(json.loads(row["spec"]))
        original = self.vault.get(spec.book)
        new_name = f"refresh-{spec.cycle}"
        wire = original.wire()
        new_slots = [dict(slot) for slot in wire["slots"]]
        target = next(slot for slot in new_slots if slot["label"] == chosen_candidate["label"])
        if target["code"] != chosen_candidate["code"]:
            raise ValueError("candidate slot code does not match the registered codebook")
        target["cells"] = list(chosen_candidate["cells"])

        new_book = Codebook(dict(name=new_name, grid=wire["grid"], weights=wire["weights"],
                                 slots=new_slots))
        changes = original.delta(new_book)
        if len(changes) != 1 or changes[0]["code"] != target["code"]:
            raise RuntimeError("single-slot guard refused a package that changes more than one slot")
        self.vault.register(new_book)

        probes = document.get("probes", [])
        safety = document.get("safety", [])
        minimum = document.get("minimum", 0)
        if self.installer is None:
            raise ValueError("refresh flash requires the device installer")
        issued = self.installer.issue(spec.device, new_name, probes, safety, minimum)
        if issued["status"] != "issued":
            return dict(status="rejected", cycle=cycle_id, replayed=False, rule=rule,
                        selection=selection, report=issued["report"])

        package_id = issued["package"]["package"]
        chosen_summary = dict(label=chosen_candidate["label"], code=chosen_candidate["code"],
                              before_cells=chosen_candidate["before_cells"],
                              cells=chosen_candidate["cells"], motion=chosen_candidate["motion"],
                              motion_l1=chosen_candidate["motion_l1"])
        with self.vault.commit() as db:
            db.execute("""INSERT OR IGNORE INTO refresh_writes
                          (cycle,label,code,book,package,rule,selection)
                          VALUES(?,?,?,?,?,?,?)""",
                       (cycle_id, chosen_summary["label"], chosen_summary["code"], new_name,
                        package_id, rule, canonical(selection)))
            db.execute("""UPDATE refresh_cycles SET status='flashed', chosen_label=?, chosen_code=?,
                          selection=?, new_book=?, package=?, flash_report=?,
                          flashed_at=datetime('now')
                          WHERE id=? AND status!='flashed'""",
                       (chosen_summary["label"], chosen_summary["code"], canonical(selection),
                        new_name, package_id, canonical(issued["report"]), cycle_id))
        return dict(status="issued", cycle=cycle_id, replayed=False, rule=rule,
                    decided_by="request" if override is not None else "rule",
                    selection=selection, chosen=chosen_summary, original_book=original.name,
                    book=new_book.wire(), digest=new_book.digest,
                    inherited=dict(grid=wire["grid"], weights=list(wire["weights"]),
                                   slot_codes=sorted(slot["code"] for slot in wire["slots"])),
                    package=issued["package"], report=issued["report"])

    def _replay_flash(self, row):
        selection = json.loads(row["selection"]) if row["selection"] else None
        report = json.loads(row["flash_report"]) if row["flash_report"] else None
        package = self.installer.get(row["package"]) if self.installer is not None else None
        book = self.vault.get(row["new_book"])
        spec = RoundSpec.read(json.loads(row["spec"]))
        chosen = None
        if selection and selection.get("chosen_label"):
            chosen = dict(label=selection["chosen_label"], code=selection["chosen_code"],
                          before_cells=selection.get("before_cells"),
                          cells=selection.get("chosen_cells"), motion=selection.get("motion"),
                          motion_l1=selection.get("motion_l1"))
        return dict(status="issued", cycle=row["id"], replayed=True,
                    rule=selection["rule"] if selection else None,
                    decided_by="ledger", selection=selection, chosen=chosen,
                    original_book=spec.book, book=book.wire(), digest=book.digest,
                    inherited=dict(grid=book.wire()["grid"], weights=list(book.weights),
                                   slot_codes=sorted(book.slots)),
                    package=package, report=report)

    # -------------------------------------------------------------------- helpers
    def _cycle_row(self, cycle_id):
        if type(cycle_id) is not str or not cycle_id:
            raise ValueError("cycle id must be a nonempty string")
        row = self.vault.db.execute("SELECT * FROM refresh_cycles WHERE id=?",
                                    (cycle_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown refresh cycle {cycle_id}")
        return row

    def _cycle_record(self, row):
        return dict(id=row["id"], book=row["book"], status=row["status"],
                    spec=json.loads(row["spec"]), created_at=row["created_at"],
                    chosen_label=row["chosen_label"], chosen_code=row["chosen_code"],
                    selection=json.loads(row["selection"]) if row["selection"] else None,
                    new_book=row["new_book"], package=row["package"],
                    flashed_at=row["flashed_at"])

    def _stored_view(self, cycle_id, chunk=64):
        row = self._cycle_row(cycle_id)
        spec = RoundSpec.read(json.loads(row["spec"]))
        book = self.vault.get(spec.book)
        window_rows = self.vault.db.execute(
            "SELECT payload FROM refresh_windows WHERE cycle=? AND state='included' "
            "ORDER BY label,station,serial", (cycle_id,)).fetchall()
        captures = [Capture.read(json.loads(item["payload"]), spec.grid.width)
                    for item in window_rows]
        conflict_rows = self.vault.db.execute(
            "SELECT detail FROM refresh_conflicts WHERE cycle=? ORDER BY id",
            (cycle_id,)).fetchall()
        conflicts = [json.loads(item["detail"]) for item in conflict_rows]
        log_rows = self.vault.db.execute(
            "SELECT receipt FROM refresh_ingest_log WHERE cycle=? ORDER BY id",
            (cycle_id,)).fetchall()
        rejected = []
        repeated = 0
        for log in log_rows:
            receipt = json.loads(log["receipt"])
            rejected.extend(receipt.get("rejected", []))
            repeated += int(receipt.get("repeated", 0))
        total_windows = self.vault.db.execute(
            "SELECT COUNT(*) AS n FROM refresh_windows WHERE cycle=?", (cycle_id,)).fetchone()["n"]
        view = evaluate_captures(spec, book, captures, conflicts=conflicts, rejected=rejected,
                                chunk=chunk, repeated=repeated, window_total=total_windows)
        view["cycle"] = cycle_id
        return view
