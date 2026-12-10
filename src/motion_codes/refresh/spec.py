"""The round manifest: original codebook, shared grid, expected stations and per-gesture stations.

A maintenance round registers, in one document, everything the sharded fit is allowed to use:

* ``book``      - the immutable original codebook whose integer slots are refreshed;
* ``grid``      - the single integer grid (step/zero/bits) every station quantizes on;
* ``stations``  - the expected (registered) workstations;
* ``gestures``  - the ordered manifest of labels and the stations each label must cover.

Window identity is the composite ``(station, local serial)``; a serial reused by two
independent stations therefore names two different windows.
"""

from dataclasses import dataclass, replace

from ..axes import Grid
from ..captures.observation import tag

DEFAULT_RULE = "motion-then-manifest"
RULES = (
    # Greatest grid-cell displacement wins; ties follow the ordered gesture manifest.
    "motion-then-manifest",
    # Greatest displacement wins; ties follow the smallest integer slot code.
    "motion-then-code",
    # The first eligible gesture in the registered manifest order wins.
    "manifest-first",
)


@dataclass(frozen=True, slots=True)
class GestureRequirement:
    label: str
    stations: tuple[str, ...]
    order: int
    code: int | None = None
    before_cells: tuple[int, ...] | None = None

    def wire(self):
        return dict(label=self.label, stations=list(self.stations), order=self.order,
                    code=self.code,
                    before_cells=list(self.before_cells) if self.before_cells is not None else None)

    def with_reference(self, code, cells):
        return replace(self, code=code, before_cells=tuple(cells))


@dataclass(frozen=True, slots=True)
class RoundSpec:
    cycle: str
    book: str
    grid: Grid
    stations: tuple[str, ...]
    gestures: tuple[GestureRequirement, ...]
    device: str
    minimum: int
    rule: str

    def wire(self):
        return dict(cycle=self.cycle, book=self.book, grid=self.grid.wire(),
                    stations=list(self.stations), gestures=[g.wire() for g in self.gestures],
                    device=self.device, minimum=self.minimum, rule=self.rule)

    def with_book(self, book):
        """Fill authoritative slot codes and old coordinates from the registered codebook."""
        slots = {slot.label: slot for slot in book.slots.values()}
        gestures = tuple(
            g.with_reference(slots[g.label].code, slots[g.label].coordinates)
            if g.label in slots else g
            for g in self.gestures
        )
        return replace(self, gestures=gestures)

    @property
    def labels(self):
        return tuple(g.label for g in self.gestures)

    @classmethod
    def read(cls, document):
        if not isinstance(document, dict):
            raise ValueError("round registration must be an object")
        cycle = tag(document.get("cycle", "maintenance"), "cycle")
        if len(cycle) > 32:
            raise ValueError("cycle id must be at most 32 characters")
        book = tag(document.get("book"), "original codebook")
        if "grid" not in document:
            raise ValueError("round must register the fitting grid (or bind it from the codebook)")
        grid = Grid.read(document["grid"])
        stations = _station_list(document.get("stations"), "stations")
        minimum = document.get("minimum", 1)
        if type(minimum) is not int or minimum < 1:
            raise ValueError("coverage minimum must be a positive integer")
        rule = document.get("rule", DEFAULT_RULE)
        if rule not in RULES:
            raise ValueError(f"unknown selection rule {rule!r}; choose one of {RULES}")
        device = tag(document.get("device"), "device")
        gestures = _read_gestures(document.get("gestures"), document.get("gesture_stations"),
                                  grid, stations)
        return cls(cycle=cycle, book=book, grid=grid, stations=stations, gestures=gestures,
                   device=device, minimum=minimum, rule=rule)


def _station_list(value, field):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a nonempty array of station names")
    stations = tuple(sorted({tag(item, field) for item in value}))
    if not stations:
        raise ValueError(f"{field} must name at least one station")
    return stations


def _read_gestures(gestures_doc, mapping_doc, grid, stations):
    entries = []
    if gestures_doc is not None:
        if not isinstance(gestures_doc, list) or not gestures_doc:
            raise ValueError("gestures must be a nonempty ordered array")
        for order, item in enumerate(gestures_doc):
            if not isinstance(item, dict):
                raise ValueError("each gesture requirement must be an object")
            label = tag(item.get("label"), "gesture label")
            required = _station_list(item.get("stations"), f"gesture {label} stations")
            _check_subset(required, stations, label)
            code = item.get("code")
            if code is not None and (type(code) is not int or not 0 <= code <= 255):
                raise ValueError(f"gesture {label} code must be a byte")
            cells = item.get("before_cells")
            if cells is None:
                cells = item.get("cells")
            before = None
            if cells is not None:
                grid.dequantize(cells)  # validates width and signed grid range
                before = tuple(cells)
            entries.append(GestureRequirement(label, required, order, code, before))
    elif mapping_doc is not None:
        if not isinstance(mapping_doc, dict) or not mapping_doc:
            raise ValueError("gesture_stations must be a nonempty label->stations object")
        for order, label in enumerate(sorted(mapping_doc)):
            label = tag(label, "gesture label")
            required = _station_list(mapping_doc[label], f"gesture {label} stations")
            _check_subset(required, stations, label)
            entries.append(GestureRequirement(label, required, order))
    else:
        raise ValueError("register gestures as an ordered 'gestures' array or 'gesture_stations' map")
    labels = [g.label for g in entries]
    if len(set(labels)) != len(labels):
        raise ValueError("gesture requirements must not repeat a label")
    return tuple(entries)


def _check_subset(required, stations, label):
    unknown = sorted(set(required) - set(stations))
    if unknown:
        raise ValueError(f"gesture {label} uses stations not registered in 'stations': {unknown}")
