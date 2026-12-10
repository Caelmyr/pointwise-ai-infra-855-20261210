"""Candidate calculation and comparisons for gesture codebooks."""

from ..axes import Grid, edge_report
from ..captures import CaptureSet, tag
from .moments import reduce_rows


def fit(document):
    grid = Grid.read(document.get("grid"))
    station_filter = document.get("stations", [])
    known = document.get("labels", [])
    if not isinstance(station_filter, list) or not isinstance(known, list):
        raise ValueError("stations and labels must be arrays")
    labels = tuple(tag(label, "label") for label in known)
    candidates = CaptureSet.from_rows(document.get("captures"), grid.width, station_filter)
    return summarize(candidates, grid, document.get("chunk", 64), labels)


def summarize(captures, grid, chunk, labels):
    report = captures.report()
    if report["rejected"]:
        return dict(status="rejected", input=report, grid=grid.wire(), centers=[])
    centers = reduce_rows(captures.rows(), grid, chunk, labels)
    produced = []
    unknown = []
    for center in centers.values():
        item = center.wire()
        if center.cells is not None:
            item["grid_headroom"] = edge_report(grid, center.raw)["axes"]
        if center.cells is None:
            unknown.append(center.label)
        produced.append(item)
    if not produced:
        status = "empty"
    else:
        status = "partial" if unknown else "ready"
    return dict(status=status, input=report, grid=grid.wire(), centers=produced, empty_labels=unknown)


def drift(reference, next_run):
    if reference["grid"] != next_run["grid"]:
        raise ValueError("cannot compare different grids")
    old = {center["label"]: center for center in reference["centers"]}
    new = {center["label"]: center for center in next_run["centers"]}
    changed = []
    for label in sorted(old.keys() | new.keys()):
        a = old.get(label)
        b = new.get(label)
        if a is None or b is None:
            changed.append(dict(label=label, before=a, after=b, problem="label-coverage"))
        elif a["used"] != b["used"] or a["cells"] != b["cells"] or a["mass"] != b["mass"]:
            changed.append(dict(label=label, before=a["cells"], after=b["cells"], problem="center-drift",
                                used_delta=b["used"] - a["used"], mass_delta=b["mass"] - a["mass"]))
    return {"changed": changed, "stable": not changed}
