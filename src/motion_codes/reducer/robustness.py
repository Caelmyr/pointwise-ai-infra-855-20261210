"""Fit leave-one-station-out sensitivity profiles on a single grid."""

from math import fsum, sqrt

from ..axes import Grid
from ..captures import CaptureSet
from .moments import reduce_rows


def station_sensitivity(document):
    grid = Grid.read(document.get("grid"))
    batch = CaptureSet.from_rows(document.get("captures"), grid.width)
    if batch.rejected:
        raise ValueError("sensitivity comparison requires valid observations")
    captures = batch.rows()
    baseline = reduce_rows(captures, grid)
    stations = sorted({row.station for row in captures if row.effective})
    if len(stations) > 30:
        raise ValueError("comparison supports at most 30 stations")
    reports = []
    for station in stations:
        others = tuple(item for item in captures if item.station != station)
        candidate = reduce_rows(others, grid, requested=tuple(baseline))
        differences = []
        for label, old in baseline.items():
            new = candidate[label]
            if old.raw is None or new.raw is None:
                shift = None
            else:
                shift = sqrt(fsum((a - b) ** 2 for a, b in zip(old.raw, new.raw, strict=True)))
            differences.append(dict(label=label, lost_mass=old.mass - new.mass,
                                    position_shift=shift, vanished=old.raw is not None and new.raw is None,
                                    changed_bins=old.cells != new.cells))
        reports.append(dict(held_out=station, differences=differences))
    return dict(stations=reports, baseline=[center.wire() for center in baseline.values()])


def as_slots(result, assignments):
    if not isinstance(assignments, dict) or not assignments:
        raise ValueError("provide labels and their existing integer slots")
    slots = []
    missing = []
    centers = {center["label"]: center["cells"] for center in result["centers"]}
    for label, code in sorted(assignments.items()):
        if type(code) is not int or not 0 <= code <= 255:
            raise ValueError("assigned codes must be bytes")
        if centers.get(label) is None:
            missing.append(label)
        else:
            slots.append(dict(code=code, label=label, cells=centers[label]))
    if len(set(assignments.values())) != len(assignments):
        raise ValueError("assignments repeat a slot")
    return {"slots": slots, "unfitted": missing, "grid": result["grid"]}


def independent_pairs(document):
    """Report whether the same trained labels can be compared between two stations."""
    grid = Grid.read(document.get("grid"))
    batch = CaptureSet.from_rows(document.get("captures"), grid.width)
    names = document.get("pair")
    if not isinstance(names, list) or len(names) != 2 or names[0] == names[1]:
        raise ValueError("comparison needs two different stations")
    if batch.rejected:
        raise ValueError("station pair report needs valid captures")
    groups = {}
    for name in names:
        relevant = tuple(item for item in batch.rows() if item.station == name)
        groups[name] = reduce_rows(relevant, grid)
    left, right = [groups[name] for name in names]
    labels = set(left) | set(right)
    comparisons = []
    unavailable = []
    for label in sorted(labels):
        a = left.get(label)
        b = right.get(label)
        if not a or not b or a.raw is None or b.raw is None:
            unavailable.append(label)
            continue
        distances = [second - first for first, second in zip(a.raw, b.raw, strict=True)]
        comparisons.append(dict(label=label, signed_shift=distances, same_integer_center=a.cells == b.cells,
                                station_mass=[a.mass, b.mass], active_capture_count=[a.used, b.used]))
    return dict(pair=names, comparisons=comparisons, unavailable=unavailable)
