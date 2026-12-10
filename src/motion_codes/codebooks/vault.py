"""Immutable stored codebooks and the default reader generation."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from .book import Codebook, canonical


class Vault:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS books(name TEXT PRIMARY KEY, digest TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS switches(epoch INTEGER PRIMARY KEY, book TEXT NOT NULL REFERENCES books(name));
        """)

    @contextmanager
    def commit(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def register(self, book):
        with self.commit() as db:
            stored = db.execute("SELECT digest FROM books WHERE name=?", (book.name,)).fetchone()
            if stored and stored["digest"] != book.digest:
                raise ValueError("codebook name already names different coordinates")
            db.execute("INSERT OR IGNORE INTO books VALUES(?,?,?)",
                       (book.name, book.digest, canonical(book.wire())))
        return book.digest

    def get(self, name):
        try:
            row = self.db.execute("SELECT digest,payload FROM books WHERE name=?", (name,)).fetchone()
        except sqlite3.InterfaceError as exc:
            raise ValueError("invalid codebook name") from exc
        if not row:
            raise KeyError(f"unknown codebook {name}")
        book = Codebook(json.loads(row["payload"]))
        if book.digest != row["digest"]:
            raise ValueError("stored codebook digest mismatch")
        return book

    def switch(self, name, expected):
        if type(expected) is not int or expected < 0:
            raise ValueError("expected epoch must be nonnegative")
        with self.commit() as db:
            self.get(name)
            latest = db.execute("SELECT * FROM switches ORDER BY epoch DESC LIMIT 1").fetchone()
            epoch = latest["epoch"] if latest else 0
            if epoch != expected:
                raise ValueError(f"update epoch changed to {epoch}")
            if latest and latest["book"] == name:
                return epoch
            db.execute("INSERT INTO switches VALUES(?,?)", (epoch + 1, name))
            return epoch + 1

    def latest(self):
        row = self.db.execute("SELECT * FROM switches ORDER BY epoch DESC LIMIT 1").fetchone()
        if row is None:
            raise ValueError("no codebook has been activated")
        return self.get(row["book"]), row["epoch"]

    def catalog(self, count=32):
        if type(count) is not int or not 1 <= count <= 256:
            raise ValueError("catalog count must be in [1,256]")
        return [dict(row) for row in self.db.execute("SELECT * FROM switches ORDER BY epoch DESC LIMIT ?", (count,))]
