"""Assess per-gesture coverage across recording stations before fitting."""

from collections import Counter
from math import fsum

from .intake import CaptureSet
from .observation import tag


def balance(rows, dimension, expected, minimum):
    if not isinstance(expected, list):
        raise ValueError("expected stations must be an array")
    stations = sorted({tag(item, "station") for item in expected})
    if type(minimum) is not int or minimum < 1:
        raise ValueError("capture count minimum must be positive")
    captures = CaptureSet.from_rows(rows, dimension)
    counts = Counter()
    weighted = {}
    masked = Counter()
    labels = set()
    for item in captures.rows():
        key = item.label, item.station
        labels.add(item.label)
        if item.effective:
            counts[key] += 1
            weighted.setdefault(key, []).append(item.mass)
        else:
            masked[key] += 1
    preview = []
    missed = []
    for label in sorted(labels):
        for station in stations:
            key = label, station
            amount = counts[key]
            if amount < minimum:
                missed.append(dict(label=label, station=station, additional=minimum - amount))
            preview.append(dict(label=label, station=station, count=amount,
                                masked=masked[key], mass=fsum(weighted.get(key, []))))
    extras = set(captures.report()["stations"]) - set(stations)
    return dict(passed=bool(labels and stations) and not missed and not captures.rejected,
                rows=preview, missing=missed, extra_stations=sorted(extras), rejected=captures.rejected)


def clip_series(captures, label, station, offset, count):
    if type(offset) is not int or offset < 0 or type(count) is not int or not 1 <= count <= 256:
        raise ValueError("invalid capture preview range")
    criteria = [item for item in captures.rows() if item.label == label and item.station == station]
    selected = criteria[offset:offset + count]
    return dict(total=len(criteria), next_offset=offset + len(selected) if offset + len(selected) < len(criteria) else None,
                windows=[capture.wire() for capture in selected])
