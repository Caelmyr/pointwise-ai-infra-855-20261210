"""Record device code bytes and serve gesture timelines bound to their package."""

import json

from ..codebooks import canonical
from .tape import Tape, summarize


class Library:
    def __init__(self, vault, installer):
        self.vault = vault
        self.installer = installer
        vault.db.executescript("""
            CREATE TABLE IF NOT EXISTS recordings (
                device TEXT NOT NULL, sequence INTEGER NOT NULL,
                package TEXT REFERENCES packages(id), payload TEXT NOT NULL,
                PRIMARY KEY(device,sequence)
            );
        """)

    def save(self, document, package=None):
        take = Tape.read(document)
        if package is not None:
            # Unknown package -> KeyError (404 at the HTTP edge); wrong wristband -> ValueError (400).
            ticket, book = self.installer.book_for(package)
            if ticket["device"] != take.device:
                raise ValueError(
                    "recording was uploaded from the wrong wristband: "
                    f"package {package} is bound to {ticket['device']}, "
                    f"but the recording claims {take.device}")
        else:
            ticket = None
            book, _ = self.vault.latest()
        for code in set(take.codes):
            book.decode(code)
        body = canonical(take.wire())
        with self.vault.commit() as db:
            row = db.execute("SELECT package,payload FROM recordings WHERE device=? AND sequence=?",
                             (take.device, take.sequence)).fetchone()
            if row is not None:
                # A recording is immutable: same device+sequence may not change codes or rebound package.
                if row["payload"] != body or row["package"] != package:
                    raise ValueError("recording sequence has changed content or package")
            else:
                db.execute("INSERT INTO recordings VALUES(?,?,?,?)", (take.device, take.sequence, package, body))
        return dict(recording=take.wire(), package=package, captured_book=book.name)

    def capture(self, package, device, sequence, readings):
        if not isinstance(readings, list) or not 1 <= len(readings) <= 50000:
            raise ValueError("capture must have 1–50000 observations")
        codes = bytearray()
        ticks = []
        for snapshot in readings:
            output = self.installer.classify(package, device, snapshot.get("axes"))
            codes.append(output["code"])
            ticks.append(snapshot.get("tick"))
        return self.save(dict(device=device, sequence=sequence, ticks=ticks, codes=codes.hex()), package)

    def detail(self, device, sequence):
        row = self.vault.db.execute("SELECT * FROM recordings WHERE device=? AND sequence=?",
                                    (device, sequence)).fetchone()
        if row is None:
            raise KeyError(f"recording does not exist: {device}#{sequence}")
        return Tape.read(json.loads(row["payload"])), row["package"]

    def timeline(self, device, sequence, start=0, stop=2**63):
        take, package = self.detail(device, sequence)
        try:
            active, active_epoch = self.vault.latest()
        except KeyError:
            active, active_epoch = None, None
        if package is not None:
            # Readback restores gestures and prototype coordinates from the package the
            # recording was actually made with, never from a newer active codebook.
            ticket, decoder = self.installer.book_for(package, device)
            binding = dict(package=package, device=ticket["device"], book=ticket["book"],
                           digest=ticket["digest"], decoder=decoder.name,
                           decoder_digest=decoder.digest)
        else:
            if active is None:
                raise KeyError("recording has no bound package and no active codebook exists")
            decoder = active
            binding = None
        samples = [decoder.decode(code) | {"tick": tick} for tick, code in take.slice(start, stop)]
        return dict(device=device, sequence=sequence, package=package, binding=binding,
                    decoded_book=decoder.name, decoded_digest=decoder.digest,
                    active_book=active.name if active is not None else None,
                    epoch=active_epoch, samples=samples, summary=summarize(samples))

    def list_recordings(self, device, after=-1, limit=32):
        if type(limit) is not int or not 1 <= limit <= 256:
            raise ValueError("recording limit must be in [1,256]")
        rows = self.vault.db.execute("SELECT * FROM recordings WHERE device=? AND sequence>? ORDER BY sequence LIMIT ?",
                                     (device, after, limit))
        results = []
        for row in rows:
            doc = json.loads(row["payload"])
            results.append(dict(device=device, sequence=row["sequence"], package=row["package"],
                                count=len(doc["ticks"]), start=doc["ticks"][0], stop=doc["ticks"][-1] + 1))
        return results
