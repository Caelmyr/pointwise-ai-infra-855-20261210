"""Gesture bench application with a shared JSON request interface."""

import base64
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

from .axes import Grid, compare_resolution, pack_vectors
from .captures import CaptureSet, balance, clip_series
from .codebooks import Codebook, Vault, confusion_grid
from .devices import Installer, decision_margins, encode, evaluate
from .recordings import Library, align, steady_segments
from .reducer import as_slots, fit, independent_pairs, station_sensitivity
from .refresh import RefreshService
from .diagnostics.resolution import profile, select_minimum


class Workstation:
    def __init__(self, path):
        self.vault = Vault(path)
        self.installer = Installer(self.vault)
        self.library = Library(self.vault, self.installer)
        self.refresh = RefreshService(self.vault, self.installer)
        self.business = {
            "/fit": fit,
            "/fit/sensitivity": station_sensitivity,
            "/fit/compare-stations": independent_pairs,
            "/packages/margins": self.margins,
            "/recordings/segments": self.segments,
            "/fit/slots": lambda d: as_slots(fit(d), d["assignments"]),
            "/captures/coverage": lambda d: balance(d["captures"], d["dimensions"], d["stations"], d.get("minimum", 1)),
            "/captures/page": self.capture_page,
            "/grid/pack": self.pack_grid,
            "/books/boundary": self.boundary,
            "/packages/export": self.export_package,
            "/packages/inspect": self.inspect_package,
            "/recordings/compare": self.compare_tapes,
            "/diagnostics/resolution": self.profile,

            "/grid/compare": lambda d: compare_resolution(d["vectors"], d["dimensions"], d["bits"]),
            "/books/save": self.save,
            "/books/inspect": self.book,
            "/books/switch": self.switch,
            "/books/current": self.latest,
            "/books/delta": self.delta,
            "/packages/issue": self.issue,
            "/packages/list": lambda d: self.installer.installs(d["device"], d.get("after", ""), d.get("limit", 32)),
            "/packages/test": self.qualify,
            "/recordings/capture": self.capture,
            "/recordings/import": lambda d: self.library.save(d["recording"], d.get("package")),
            "/recordings/read": self.timeline,
            "/recordings/list": lambda d: self.library.list_recordings(d["device"], d.get("after", -1), d.get("limit", 32)),
            "/recordings/download": self.download,

            "/refresh/register": self.refresh.register,
            "/refresh/ingest": self.refresh.ingest,
            "/refresh/evaluate": self.refresh.evaluate_route,
            "/refresh/plan": self.refresh.evaluate_route,
            "/refresh/coverage": self.refresh.evaluate_route,
            "/refresh/status": self.refresh.status,
            "/refresh/flash": self.refresh.flash,
            "/refresh/apply": self.refresh.flash,
            "/refresh/cycles": self.refresh.list_cycles,
            # Short aliases for the same maintenance-cycle entry points.
            "/cycles/register": self.refresh.register,
            "/cycles/ingest": self.refresh.ingest,
            "/cycles/evaluate": self.refresh.evaluate_route,
            "/cycles/coverage": self.refresh.evaluate_route,
            "/cycles/status": self.refresh.status,
            "/cycles/flash": self.refresh.flash,
            "/cycles/list": self.refresh.list_cycles,
        }

    def margins(self, data):
        book = self.vault.get(data["name"])
        return decision_margins(book, data["probes"], data.get("minimum_margin", 0))

    def segments(self, data):
        samples = self.timeline(data)["samples"]
        return steady_segments(samples, data.get("max_gap", 0), data.get("minimum", 1))

    def capture_page(self, data):
        captures = CaptureSet.from_rows(data["captures"], data["dimensions"])
        page = clip_series(captures, data["label"], data["station"], data.get("offset", 0), data.get("limit", 32))
        return page | {"rejected": captures.rejected}

    def pack_grid(self, data):
        grid = Grid.read(data["grid"])
        bytecode, report = pack_vectors(grid, data["vectors"])
        return report | {"packed": bytecode.hex()}

    def boundary(self, data):
        return confusion_grid(self.vault.get(data["name"]), data["limits"], data.get("step", 1))

    def export_package(self, data):
        packet = encode(self.installer.get(data["package"]))
        return {"binary_base64": base64.b64encode(packet).decode("ascii"), "bytes": len(packet)}

    def inspect_package(self, data):
        """Show a package's device binding, identity and every slot's prototype coordinates."""
        info, book = self.installer.book_for(data["package"], data.get("device"))
        return dict(package=info["package"], device=info["device"], book=book.name,
                    digest=book.digest, package_digest=info["digest"],
                    grid=book.grid.wire(), weights=list(book.weights),
                    slots=[slot.wire() | {"axes": list(book.grid.dequantize(slot.coordinates))}
                           for slot in book.slots.values()])

    def compare_tapes(self, data):
        return align(self.timeline(data["before"]), self.timeline(data["after"]))

    def profile(self, data):
        ratings = profile(data["captures"], data["probes"], data["dimensions"], data["bits"])
        return {"profiles": ratings, "approval": select_minimum(ratings, data.get("minimum", 1))}

    def close(self):
        self.vault.db.close()

    def save(self, payload):
        book = Codebook(payload)
        return dict(book=book.wire(), digest=self.vault.register(book))

    def book(self, payload):
        book = self.vault.get(payload["name"])
        return dict(book=book.wire(), digest=book.digest)

    def switch(self, payload):
        return dict(activated=payload["name"], epoch=self.vault.switch(payload["name"], payload["epoch"]))

    def latest(self, payload):
        book, epoch = self.vault.latest()
        return dict(active=book.wire(), epoch=epoch, history=self.vault.catalog(payload.get("limit", 5)))

    def delta(self, payload):
        a = self.vault.get(payload["before"])
        b = self.vault.get(payload["after"])
        return dict(before=a.name, after=b.name, changes=a.delta(b))

    def qualify(self, payload):
        book = self.vault.get(payload["name"])
        return evaluate(book, payload["probes"], payload.get("safety", []), payload.get("minimum", 0))

    def issue(self, payload):
        return self.installer.issue(payload["device"], payload["name"], payload["probes"],
                                    payload.get("safety", []), payload.get("minimum", 0))

    def capture(self, payload):
        return self.library.capture(payload["package"], payload["device"], payload["sequence"], payload["readings"])

    def timeline(self, payload):
        return self.library.timeline(payload["device"], payload["sequence"], payload.get("start", 0),
                                     payload.get("stop", 2**63))

    def download(self, payload):
        tape, package = self.library.detail(payload["device"], payload["sequence"])
        encoded = base64.b64encode(tape.codes).decode("ascii")
        return dict(device=tape.device, sequence=tape.sequence, package=package,
                    ticks=list(tape.ticks), binary_base64=encoded)

    def call(self, path, data):
        if path == "/healthz":
            self.vault.db.execute("SELECT 1").fetchone()
            return {"status": "ok"}
        if path == "/routes":
            return {"get": ["/healthz", "/routes"], "post": sorted(self.business)}
        if not isinstance(data, dict):
            raise ValueError("request must be an object")
        return self.business[path](data)


def serve(database, host, port):
    class Handler(BaseHTTPRequestHandler):
        def answer(self, status, result):
            response = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def run_call(self, data):
            with closing(Workstation(database)) as bench:
                try:
                    result = bench.call(self.path, data)
                except KeyError as exc:
                    self.answer(404, {"error": str(exc)})
                except (ValueError, TypeError, AttributeError) as exc:
                    self.answer(400, {"error": str(exc)})
                else:
                    self.answer(200, result)

        def do_GET(self):
            if self.path not in ("/healthz", "/routes"):
                self.answer(405, {"error": "use POST for business operations"})
                return
            self.run_call({})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4_000_000:
                    raise ValueError("payload size out of range")
                request = json.loads(self.rfile.read(size))
            except ValueError as exc:
                self.answer(400, {"error": str(exc)})
                return
            self.run_call(request)

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()
