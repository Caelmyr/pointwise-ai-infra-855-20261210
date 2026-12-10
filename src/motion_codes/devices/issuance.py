"""Bind a wristband installation to an immutable, checked package."""

from hashlib import sha256
import json

from ..captures import tag
from ..codebooks import canonical
from .qualification import evaluate


class Installer:
    def __init__(self, vault):
        self.vault = vault
        vault.db.executescript("""
            CREATE TABLE IF NOT EXISTS packages (
                id TEXT PRIMARY KEY, device TEXT NOT NULL, book TEXT NOT NULL REFERENCES books(name),
                digest TEXT NOT NULL, body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS install_device ON packages(device, id);
        """)

    def issue(self, device, name, probes, safety=(), minimum=0):
        device = tag(device, "device")
        book = self.vault.get(name)
        audit = evaluate(book, probes, safety, minimum)
        if not audit["accepted"]:
            return dict(status="rejected", report=audit)
        body = dict(device=device, book=book.name, digest=book.digest, calibration=book.wire())
        package = sha256(canonical(body).encode()).hexdigest()
        payload = body | {"package": package}
        with self.vault.commit() as db:
            db.execute("INSERT OR IGNORE INTO packages VALUES(?,?,?,?,?)",
                       (package, device, book.name, book.digest, canonical(payload)))
        return dict(status="issued", package=payload, report=audit)

    def get(self, package):
        stored = self.vault.db.execute("SELECT * FROM packages WHERE id=?", (package,)).fetchone()
        if stored is None:
            raise KeyError(f"unknown device package {package}")
        data = json.loads(stored["body"])
        identity = data.pop("package")
        if sha256(canonical(data).encode()).hexdigest() != identity or stored["id"] != identity:
            raise ValueError("device package digest mismatch")
        return data | {"package": identity}

    def book_for(self, package, device=None):
        """Resolve the exact calibrated codebook embedded in a package.

        Unknown package ids raise ``KeyError`` (surfaced as 404); a package bound to
        another wristband raises ``ValueError`` (surfaced as 400).
        """
        info = self.get(package)
        if device is not None and info["device"] != device:
            raise ValueError(
                f"package {package} is bound to wristband {info['device']}, "
                f"not {device}")
        book = self.vault.get(info["book"])
        if book.digest != info["digest"]:
            raise ValueError("package calibration no longer matches its codebook")
        return info, book

    def classify(self, package, device, axes):
        info = self.get(package)
        if info["device"] != device:
            raise ValueError("package is for a different wristband")
        book = self.vault.get(info["book"])
        if book.digest != info["digest"]:
            raise ValueError("package content no longer matches the codebook")
        return book.classify(axes) | {"book": book.name, "package": package}

    def installs(self, device, after="", limit=32):
        if type(limit) is not int or not 1 <= limit <= 256:
            raise ValueError("installation limit must be in [1,256]")
        ids = self.vault.db.execute("SELECT id FROM packages WHERE device=? AND id>? ORDER BY id LIMIT ?",
                                    (device, after, limit))
        return [self.get(row["id"]) for row in ids]

    def inspection(self, package, probes, safety=(), minimum=0):
        installation = self.get(package)
        stored = self.vault.get(installation["book"])
        return evaluate(stored, probes, safety, minimum) | {"package": package}
