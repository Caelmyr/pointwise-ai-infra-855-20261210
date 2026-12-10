"""Capture validation and per-station recording summaries."""

from collections import Counter
import csv
from math import fsum

from .observation import Capture, tag


class CaptureSet:
    def __init__(self, dimension, stations=()):
        if type(dimension) is not int or not 1 <= dimension <= 12:
            raise ValueError("dimensions must be in [1,12]")
        self.dimension = dimension
        self.stations = frozenset(tag(s, "station filter") for s in stations)
        self._captures = {}
        self.rejected = []
        self.skipped = 0
        self.repeated = 0

    def add(self, item, place):
        try:
            current = Capture.read(item, self.dimension)
        except ValueError as exc:
            self.rejected.append(dict(position=place, problem=str(exc)))
            return
        if self.stations and current.station not in self.stations:
            self.skipped += 1
            return
        # Whole-recording imports use serials allocated by the batch processor.
        old = self._captures.get(current.serial)
        if old is None:
            self._captures[current.serial] = current
        elif old == current:
            self.repeated += 1
        else:
            self.rejected.append(dict(position=place, problem=f"conflicting serial {current.serial}"))

    def rows(self):
        return tuple(self._captures.values())

    def report(self):
        total = Counter()
        usable = Counter()
        weights = {}
        for capture in self._captures.values():
            total[capture.station] += 1
            if capture.effective:
                usable[capture.station] += 1
                weights.setdefault(capture.station, []).append(capture.mass)
        return dict(captures=len(self._captures), rejected=list(self.rejected),
                    repeated=self.repeated, station_filtered=self.skipped,
                    stations={k: dict(total=total[k], valid=usable[k], mass=fsum(weights.get(k, [])))
                              for k in sorted(total)})

    @classmethod
    def from_rows(cls, rows, dimension, stations=()):
        if not isinstance(rows, list):
            raise ValueError("captures must be an array")
        result = cls(dimension, stations)
        for place, item in enumerate(rows, 1):
            result.add(item, place)
        return result

    @classmethod
    def from_csv(cls, stream, dimension, stations=()):
        reader = csv.reader(stream, strict=True)
        result = cls(dimension, stations)
        fields = ["serial", "station", "label", "mass", "active"] + [f"axis{i}" for i in range(dimension)]
        if next(reader, None) != fields:
            raise ValueError("incorrect inertial CSV header")
        for cells in reader:
            if not cells:
                continue
            try:
                if len(cells) != len(fields) or cells[4] not in ("on", "off"):
                    raise ValueError("wrong column count or activation flag")
                row = dict(serial=cells[0], station=cells[1], label=cells[2], mass=float(cells[3]),
                           active=cells[4] == "on", axes=[float(value) for value in cells[5:]])
            except ValueError as exc:
                result.rejected.append(dict(position=reader.line_num, problem=str(exc)))
                continue
            result.add(row, reader.line_num)
        return result

    def capture_summary(self, label):
        items = [item for item in self._captures.values() if item.label == label]
        stations = Counter(item.station for item in items if item.effective)
        masses = [item.mass for item in items if item.effective]
        return {"label": label, "stations": dict(sorted(stations.items())),
                "used": len(masses), "total": len(items), "mass": fsum(masses)}

    def selected_wires(self):
        return [item.wire() for item in self._captures.values() if item.effective]
