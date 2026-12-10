"""Sharded window merge, coverage gating and deterministic single-slot selection.

The arithmetic deliberately reuses :func:`motion_codes.reducer.moments.reduce_rows` so the
sharded path aggregates valid vectors and weights per label *before* the shared grid
quantization, with the same Decimal half-even rounding as the whole-batch fit. Chunk
boundaries, arrival order, tail blocks, empty padding and consistent resends cannot move a
candidate: every window is keyed by ``(station, serial)`` and summed once.
"""

from collections import Counter
from dataclasses import dataclass, field
from math import fsum

from ..captures.observation import Capture
from ..reducer.moments import reduce_rows


@dataclass(slots=True)
class MergedWindows:
    included: list = field(default_factory=list)
    repeated: int = 0
    conflicts: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    station_filtered: int = 0


def window_identity(capture):
    return capture.station, capture.serial


def merge_raw_rows(rows, dimension, registered_stations=()):
    """Merge raw capture documents with composite ``(station, serial)`` identity.

    Same identity + same content is counted once (further copies are ``repeated``).
    Same identity + different content is a hard conflict: the first content stays the
    representative window and the identity is reported as conflicting so the affected
    candidate can be blocked explicitly.
    """
    if not isinstance(rows, list):
        raise ValueError("captures must be an array")
    allowed = frozenset(registered_stations)
    merged = MergedWindows()
    by_identity = {}
    for position, item in enumerate(rows, 1):
        try:
            capture = Capture.read(item, dimension)
        except ValueError as exc:
            merged.rejected.append(dict(position=position, problem=str(exc)))
            continue
        if allowed and capture.station not in allowed:
            merged.station_filtered += 1
            continue
        key = window_identity(capture)
        old = by_identity.get(key)
        if old is None:
            by_identity[key] = capture
            merged.included.append(capture)
        elif old == capture:
            merged.repeated += 1
        else:
            problem = (f"conflicting window {key[0]}/{key[1]} for label {capture.label}: "
                       "same station and local serial carries different content")
            merged.conflicts.append(dict(position=position, station=key[0], serial=key[1],
                                         label=capture.label, problem=problem,
                                         stored=old.wire(), incoming=capture.wire()))
    merged.included.sort(key=lambda c: (c.label, c.station, c.serial))
    return merged


def _coverage(spec, captures):
    counts = Counter()
    masses = {}
    masked = Counter()
    for capture in captures:
        key = (capture.label, capture.station)
        if capture.effective:
            counts[key] += 1
            masses.setdefault(key, []).append(capture.mass)
        else:
            masked[key] += 1
    rows = []
    missing = []
    for gesture in spec.gestures:
        for station in gesture.stations:
            key = (gesture.label, station)
            count = counts[key]
            amount = fsum(masses.get(key, ()))
            covered = count >= spec.minimum
            rows.append(dict(label=gesture.label, station=station, count=count,
                             masked=masked[key], mass=amount, required=True, covered=covered))
            if not covered:
                missing.append(dict(label=gesture.label, station=station,
                                    additional=spec.minimum - count))
    return rows, missing


def _conflict_index(conflicts):
    """Map (label, station, serial) and label -> conflict records."""
    by_identity = {}
    by_label = {}
    for item in conflicts:
        by_identity[(item.get("station"), item.get("serial"))] = item
        by_label.setdefault(item.get("label"), []).append(item)
    return by_identity, by_label


def evaluate_captures(spec, book, captures, conflicts=(), rejected=(), chunk=64,
                      repeated=0, station_filtered=0, window_total=None):
    """Build the candidate view for a merged set of unique windows."""
    if type(chunk) is not int or not 1 <= chunk <= 16000:
        raise ValueError("chunk must be in [1,16000]")
    coverage, missing = _coverage(spec, captures)
    conflict_by_identity, conflict_by_label = _conflict_index(conflicts)

    centers = reduce_rows(list(captures), spec.grid, chunk=chunk, requested=spec.labels)
    reference = {slot.label: slot for slot in book.slots.values()} if book is not None else {}

    registered_labels = set(spec.labels)
    unregistered = sorted({c.label for c in captures if c.label not in registered_labels})
    known_stations = set(spec.stations)
    extra_stations = sorted({c.station for c in captures if c.station not in known_stations})

    candidates = []
    blocked = []
    for gesture in spec.gestures:
        center = centers.get(gesture.label)
        ref = reference.get(gesture.label)
        code = ref.code if ref is not None else gesture.code
        before = tuple(ref.coordinates) if ref is not None and ref.coordinates is not None \
            else gesture.before_cells
        center_wire = center.wire() if center is not None else None
        cells = center.cells if center is not None else None
        reasons = []
        label_conflicts = conflict_by_label.get(gesture.label, [])
        if label_conflicts:
            reasons.append("window-conflict")
        label_missing = [m for m in missing if m["label"] == gesture.label]
        if label_missing:
            reasons.append("missing-station-coverage")
        if cells is None:
            reasons.append("no-valid-vector")
        if code is None:
            reasons.append("no-registered-slot")
        motion = None
        motion_l1 = None
        motion_sq = None
        if cells is not None and before is not None and len(before) == len(cells):
            motion = [new - old for new, old in zip(cells, before, strict=True)]
            motion_l1 = sum(abs(delta) for delta in motion)
            motion_sq = sum(delta * delta for delta in motion)
        eligible = not reasons and code is not None and cells is not None
        candidate = dict(
            label=gesture.label, code=code, manifest_order=gesture.order,
            required_stations=list(gesture.stations),
            before_cells=list(before) if before is not None else None,
            raw=center_wire["raw"] if center_wire else None,
            cells=list(cells) if cells is not None else None,
            motion=motion, motion_l1=motion_l1, motion_squared=motion_sq,
            used=center.used if center is not None else 0,
            dropped=center.dropped if center is not None else 0,
            mass=center.mass if center is not None else 0.0,
            station_mass=center.station_mass if center is not None else {},
            residual_rms=center.residual_rms if center is not None else None,
            coverage=[row for row in coverage if row["label"] == gesture.label],
            missing=label_missing,
            conflicts=label_conflicts,
            eligible=eligible, block_reasons=reasons,
        )
        candidates.append(candidate)
        if not eligible:
            blocked.append(dict(label=gesture.label, code=code, reasons=reasons,
                                 missing=label_missing,
                                 conflicts=[dict(station=c.get("station"), serial=c.get("serial"),
                                                 problem=c.get("problem"))
                                            for c in label_conflicts]))

    selection = choose(candidates, spec.rule)
    unique_windows = window_total if window_total is not None else len(captures)
    view = dict(
        cycle=spec.cycle, rule=spec.rule, grid=spec.grid.wire(),
        stations=list(spec.stations),
        gestures=[g.wire() for g in spec.gestures],
        minimum=spec.minimum,
        windows=dict(unique=unique_windows, included=len(captures),
                     conflict_identities=len(conflict_by_identity), repeated=repeated,
                     rejected=len(rejected), station_filtered=station_filtered),
        coverage=coverage, missing=missing, conflicts=list(conflicts),
        rejected=list(rejected), unregistered_labels=unregistered,
        extra_stations=extra_stations, candidates=candidates, blocked=blocked,
        selection=selection,
        ready=bool(selection and selection.get("chosen_label")),
    )
    return view


def build_view(spec, book, raw_rows, chunk=64):
    """Stateless entry: merge raw shard rows and evaluate the round."""
    merged = merge_raw_rows(raw_rows, spec.grid.width, spec.stations)
    return evaluate_captures(
        spec, book, merged.included, conflicts=merged.conflicts, rejected=merged.rejected,
        chunk=chunk, repeated=merged.repeated, station_filtered=merged.station_filtered,
        window_total=len(merged.included) + len({(c.get("station"), c.get("serial"))
                                                  for c in merged.conflicts}),
    )


def choose(candidates, rule):
    """Deterministic single-slot decision over eligible candidates."""
    eligible = [c for c in candidates if c["eligible"]]
    ranking = []
    for candidate in sorted(candidates, key=lambda c: (c["manifest_order"], c["label"])):
        ranking.append(dict(label=candidate["label"], code=candidate["code"],
                            eligible=candidate["eligible"],
                            motion_l1=candidate.get("motion_l1"),
                            motion_squared=candidate.get("motion_squared"),
                            manifest_order=candidate["manifest_order"],
                            block_reasons=candidate.get("block_reasons", [])))
    if not eligible:
        return dict(rule=rule, chosen_label=None, chosen_code=None, ranking=ranking,
                    rationale="no candidate has valid coverage from every required station")
    if rule == "manifest-first":
        chosen = sorted(eligible, key=lambda c: (c["manifest_order"], c["label"]))[0]
        rationale = ("first eligible gesture in the registered manifest order")
    elif rule == "motion-then-code":
        chosen = sorted(eligible,
                        key=lambda c: (-(_motion(c)), c["code"] if c["code"] is not None else 256,
                                       c["label"]))[0]
        rationale = ("largest grid-cell displacement from the registered slot; "
                     "ties broken by smallest integer slot code then label")
    else:  # motion-then-manifest (default)
        chosen = sorted(eligible,
                        key=lambda c: (-(_motion(c)), c["manifest_order"],
                                       c["code"] if c["code"] is not None else 256, c["label"]))[0]
        rationale = ("largest grid-cell displacement from the registered slot; "
                     "ties broken by earliest manifest position, then slot code, then label")
    for row in ranking:
        row["chosen"] = row["label"] == chosen["label"] and row["code"] == chosen["code"]
    return dict(rule=rule, chosen_label=chosen["label"], chosen_code=chosen["code"],
                chosen_cells=chosen.get("cells"), before_cells=chosen.get("before_cells"),
                motion=chosen.get("motion"), motion_l1=chosen.get("motion_l1"),
                ranking=ranking, rationale=rationale)


def _motion(candidate):
    return candidate["motion_l1"] if candidate["motion_l1"] is not None else -1
