"""Compare playback at matching sample ticks."""

from collections import Counter
from math import fsum, sqrt


def align(before, after):
    left = {sample["tick"]: sample for sample in before["samples"]}
    right = {sample["tick"]: sample for sample in after["samples"]}
    changed = []
    moves = []
    matrix = Counter()
    for tick in sorted(left.keys() & right.keys()):
        previous = left[tick]
        current = right[tick]
        matrix[previous["label"], current["label"]] += 1
        if previous["label"] != current["label"]:
            changed.append(dict(tick=tick, before=previous["label"], after=current["label"]))
        axes = previous["axes"], current["axes"]
        if len(axes[0]) != len(axes[1]):
            raise ValueError("reader comparison requires the same axes")
        squared = fsum((a - b) ** 2 for a, b in zip(*axes, strict=True))
        moves.append(squared)
    table = [{"before": first, "after": second, "count": count}
             for (first, second), count in sorted(matrix.items())]
    return dict(matched=len(moves), changes=changed, before_only=sorted(left.keys() - right.keys()),
                after_only=sorted(right.keys() - left.keys()), rms_coordinate_delta=sqrt(fsum(moves) / len(moves)) if moves else None,
                transitions=table)


def steady_segments(samples, max_gap, minimum):
    """Extract continuous runs of the same gesture from a sampled timeline."""
    if type(max_gap) is not int or max_gap < 0:
        raise ValueError("allowed tick gap must be nonnegative")
    if type(minimum) is not int or minimum < 1:
        raise ValueError("segment minimum must be positive")
    runs = []
    active = None
    discarded = 0
    total = 0
    for sample in samples:
        joined = (active is not None and sample["label"] == active["label"]
                  and 0 < sample["tick"] - active["last_tick"] <= max_gap + 1)
        if joined:
            active["count"] += 1
            active["last_tick"] = sample["tick"]
            continue
        if active is not None:
            if active["count"] >= minimum:
                runs.append(active)
            else:
                discarded += active["count"]
            total += 1
        active = dict(label=sample["label"], first_tick=sample["tick"], last_tick=sample["tick"], count=1)
    if active is not None:
        if active["count"] >= minimum:
            runs.append(active)
        else:
            discarded += active["count"]
        total += 1
    return dict(segments=runs, rejected_samples=discarded, total_runs=total)
