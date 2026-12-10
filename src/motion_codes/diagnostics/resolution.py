"""Score a change of bit depth on training prototypes and separate probe clips."""

from ..axes import Grid
from ..codebooks import Codebook
from ..devices import evaluate
from ..reducer import fit


def profile(captures, probes, dimensions, depths):
    if not isinstance(dimensions, int) or dimensions < 1:
        raise ValueError("dimensions must be positive")
    if not captures or not probes:
        raise ValueError("provide training captures and independent probes")
    if not isinstance(depths, list) or not depths or len(depths) > 8:
        raise ValueError("select 1–8 bit depths")
    vectors = [item["axes"] for item in captures if item.get("active", True) and item.get("mass", 1) > 0]
    results = []
    for depth in sorted(set(depths)):
        learned = Grid.scale_from(vectors, dimensions, depth)
        report = fit({"captures": captures, "grid": learned.wire()})
        if report["status"] != "ready":
            raise ValueError("fit must produce all declared labels")
        slots = []
        by_position = {}
        for code, item in enumerate(report["centers"]):
            coordinates = tuple(item["cells"])
            by_position.setdefault(coordinates, []).append(item["label"])
            slots.append(dict(label=item["label"], code=code, cells=list(coordinates)))
        book = Codebook(dict(name=f"depth-{depth}", grid=learned.wire(), slots=slots))
        tested = evaluate(book, probes)
        collapsed = [names for names in by_position.values() if len(names) > 1]
        results.append(dict(bits=depth, accuracy=tested["accuracy"], recall=tested["recall"],
                            mean_margin=tested["margin_mean"], collapsed=collapsed, grid=learned.wire()))
    return results


def select_minimum(results, threshold):
    if not 0 <= threshold <= 1:
        raise ValueError("minimum accuracy must be in [0,1]")
    eligible = sorted((entry for entry in results if not entry["collapsed"] and entry["accuracy"] >= threshold),
                      key=lambda entry: entry["bits"])
    return dict(selected=eligible[0]["bits"] if eligible else None, threshold=threshold,
                tested=[entry["bits"] for entry in results], usable=len(eligible))
