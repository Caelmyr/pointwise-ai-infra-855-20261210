"""Exercise a proposed codebook against labeled gesture clips before issuing it."""

from collections import Counter
from math import fsum

from ..captures import tag


def evaluate(book, probes, safety=(), minimum=0):
    if not isinstance(probes, list) or not isinstance(safety, (list, tuple)):
        raise ValueError("probes and safety labels must be arrays")
    if type(minimum) not in (int, float) or not 0 <= minimum <= 1:
        raise ValueError("minimum accuracy must be in [0,1]")
    seen = set()
    hits = Counter()
    labels = Counter()
    confusions = {}
    predictions = []
    failed = []
    margins = []
    for row in probes:
        key = tag(row.get("clip"), "clip")
        if key in seen:
            raise ValueError(f"repeated probe clip {key}")
        seen.add(key)
        expected = tag(row.get("label"), "expected label")
        predicted = book.classify(row.get("axes"))
        label = predicted["label"]
        labels[expected] += 1
        hits[expected] += label == expected
        guesses = confusions.setdefault(expected, Counter())
        guesses[label] += 1
        if label != expected and expected in safety:
            failed.append(key)
        if predicted["margin"] is not None:
            margins.append(predicted["margin"])
        predictions.append(dict(clip=key, expected=expected, actual=label, code=predicted["code"]))
    missing = sorted(set(safety) - labels.keys())
    rate = sum(hits.values()) / len(seen) if seen else None
    accepted = rate is not None and rate >= minimum and not failed and not missing
    recall = {label: hits[label] / total for label, total in sorted(labels.items())}
    return dict(book=book.name, accuracy=rate, recall=recall, accepted=accepted,
                margin_mean=fsum(margins) / len(margins) if margins else None,
                probes=predictions, confusions={k: dict(v) for k, v in confusions.items()},
                safety_failures=failed, safety_missing=missing)


def compare_approvals(before, after):
    pairs = {item["clip"]: item for item in before["probes"]}
    changes = []
    for item in after["probes"]:
        previous = pairs.pop(item["clip"], None)
        if previous is None or previous["expected"] != item["expected"]:
            raise ValueError("reports require the same probes")
        old = previous["actual"]
        new = item["actual"]
        if old != new:
            changes.append(dict(clip=item["clip"], before=old, after=new,
                                improved=new == item["expected"], expected=item["expected"]))
    if pairs:
        raise ValueError("reports require the same probes")
    return dict(before=before["book"], after=after["book"], changes=changes)


def decision_margins(book, probes, minimum_margin):
    """Find clips near a decision boundary before promoting a calibration."""
    if type(minimum_margin) not in (int, float) or not 0 <= minimum_margin <= 1e13:
        raise ValueError("minimum margin must be in [0,1e13]")
    if not isinstance(probes, list):
        raise ValueError("probes must be an array")
    seen = set()
    by_label = {}
    risky = []
    for probe in probes:
        key = tag(probe.get("clip"), "clip")
        if key in seen:
            raise ValueError(f"probe clip repeated: {key}")
        seen.add(key)
        expected = tag(probe.get("label"), "reference gesture")
        result = book.classify(probe.get("axes"))
        margin = result["margin"]
        stats = by_label.setdefault(expected, {"count": 0, "near": 0, "misclassified": 0, "smallest_margin": None})
        stats["count"] += 1
        wrong = expected != result["label"]
        stats["misclassified"] += wrong
        near = margin is not None and margin <= minimum_margin
        stats["near"] += near
        old_min = stats["smallest_margin"]
        if margin is not None and (old_min is None or margin < old_min):
            stats["smallest_margin"] = margin
        if wrong or near:
            risky.append(dict(clip=key, expected=expected, predicted=result["label"], margin=margin,
                              near=near, wrong=wrong, saturation=result["clipped"]))
    return dict(book=book.name, level=minimum_margin, labels=by_label, risky=risky)
