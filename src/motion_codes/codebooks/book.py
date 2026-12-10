"""Codebook coordinates, reproducible classification and change estimates."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import fsum

from ..axes import Grid, movement
from ..captures import tag, validate_weights


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class Slot:
    code: int
    label: str
    coordinates: tuple

    def wire(self):
        return dict(code=self.code, label=self.label, cells=list(self.coordinates))


class Codebook:
    def __init__(self, document):
        self.name = tag(document.get("name"), "codebook")
        self.grid = Grid.read(document.get("grid"))
        self.weights = validate_weights(document.get("weights", [1] * self.grid.width), self.grid.width)
        entries = document.get("slots")
        if not isinstance(entries, list) or not 1 <= len(entries) <= 256:
            raise ValueError("codebook needs 1–256 slots")
        by_code = {}
        labels = set()
        for item in entries:
            code = item.get("code")
            if type(code) is not int or not 0 <= code <= 255 or code in by_code:
                raise ValueError("slot code must be a unique byte")
            label = tag(item.get("label"), "gesture")
            if label in labels:
                raise ValueError("gesture label must be unique")
            cells = item.get("cells")
            self.grid.dequantize(cells)
            labels.add(label)
            by_code[code] = Slot(code, label, tuple(cells))
        self.slots = dict(sorted(by_code.items()))
        self.digest = sha256(canonical(self.wire()).encode()).hexdigest()

    def wire(self):
        return dict(name=self.name, grid=self.grid.wire(), weights=list(self.weights),
                    slots=[slot.wire() for slot in self.slots.values()])

    def classify(self, axes):
        cells, clipped = self.grid.quantize(axes)
        scores = []
        for code, slot in self.slots.items():
            distance = fsum(weight * (observed - stored) ** 2 for weight, observed, stored
                            in zip(self.weights, cells, slot.coordinates, strict=True))
            scores.append((distance, code))
        scores.sort()
        score, winner = scores[0]
        return dict(code=winner, label=self.slots[winner].label, cells=list(cells),
                    clipped=list(clipped), distance=score, margin=scores[1][0] - score if len(scores) > 1 else None)

    def decode(self, code):
        if type(code) is not int or code not in self.slots:
            raise KeyError(f"unknown gesture slot {code}")
        slot = self.slots[code]
        return slot.wire() | {"axes": list(self.grid.dequantize(slot.coordinates))}

    def delta(self, other):
        if self.grid != other.grid or self.weights != other.weights:
            raise ValueError("codebook delta requires the same resolution and axis weights")
        changes = []
        for code in sorted(self.slots.keys() | other.slots.keys()):
            first = self.slots.get(code)
            last = other.slots.get(code)
            if first != last:
                change = dict(code=code, before=first.wire() if first else None,
                              after=last.wire() if last else None, motion=None)
                if first and last:
                    change["motion"] = movement(first.coordinates, last.coordinates, self.grid)
                changes.append(change)
        return changes


def confusion_grid(book, limits, step):
    """Map the slot decision boundary on a two-axis service screen."""
    if book.grid.width != 2:
        raise ValueError("decision boundary view requires exactly two dimensions")
    if not isinstance(limits, list) or len(limits) != 4 or any(type(limit) is not int for limit in limits):
        raise ValueError("limits require four integer endpoints")
    if type(step) is not int or step < 1:
        raise ValueError("boundary sample step must be positive")
    a, b, c, d = limits
    if a >= b or c >= d:
        raise ValueError("boundary view must have positive area")
    xs, ys = range(a, b, step), range(c, d, step)
    if len(xs) * len(ys) > 10000:
        raise ValueError("boundary view exceeds 10000 points")
    rows = []
    ties = 0
    totals = {}
    for y in ys:
        encoded = []
        for x in xs:
            found = book.classify([x, y])
            code = found["code"]
            ties += found["margin"] == 0
            totals[code] = totals.get(code, 0) + 1
            encoded.append(code)
        rows.append(dict(y=y, codes=encoded))
    return dict(book=book.name, x_coordinates=list(xs), rows=rows, tied_points=ties,
                slot_counts={str(k): v for k, v in sorted(totals.items())})
