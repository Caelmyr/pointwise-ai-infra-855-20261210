"""Weighted station vectors reduced with a common denominator per label."""

from dataclasses import dataclass
from math import fsum


@dataclass(frozen=True, slots=True)
class Center:
    label: str
    raw: tuple | None
    cells: tuple | None
    used: int
    dropped: int
    mass: float
    station_mass: dict
    clipped: tuple
    residual_rms: float | None

    def wire(self):
        return dict(label=self.label, raw=list(self.raw) if self.raw is not None else None,
                    cells=list(self.cells) if self.cells is not None else None,
                    used=self.used, dropped=self.dropped, mass=self.mass,
                    station_mass=self.station_mass, clipped=list(self.clipped), residual_rms=self.residual_rms)


class Group:
    def __init__(self, dimension):
        self.sums = [[] for _ in range(dimension)]
        self.rows = []
        self.stations = {}
        self.dropped = 0

    def add(self, capture):
        if not capture.effective:
            self.dropped += 1
            return
        self.rows.append(capture)
        self.stations.setdefault(capture.station, []).append(capture.mass)
        for column, value in zip(self.sums, capture.axes, strict=True):
            column.append(value * capture.mass)

    def finish(self, label, grid):
        from math import sqrt
        weights = {station: fsum(weight) for station, weight in sorted(self.stations.items())}
        mass = fsum(row.mass for row in self.rows)
        if not mass:
            return Center(label, None, None, 0, self.dropped, 0.0, {}, (), None)
        raw = tuple(fsum(axis) / mass for axis in self.sums)
        cells, clipped = grid.quantize(raw)
        decoded = grid.dequantize(cells)
        squared = (row.mass * fsum((a - b) ** 2 for a, b in zip(decoded, row.axes, strict=True))
                   for row in self.rows)
        return Center(label, raw, cells, len(self.rows), self.dropped, mass,
                      weights, clipped, sqrt(fsum(squared) / mass))


def reduce_rows(captures, grid, chunk=64, requested=()):
    if type(chunk) is not int or not 1 <= chunk <= 16000:
        raise ValueError("chunk must be in [1,16000]")
    groups = {label: Group(grid.width) for label in requested}
    for offset in range(0, len(captures), chunk):
        for row in captures[offset:offset + chunk]:
            if row.label not in groups:
                groups[row.label] = Group(grid.width)
            groups[row.label].add(row)
    return {label: group.finish(label, grid) for label, group in sorted(groups.items())}
