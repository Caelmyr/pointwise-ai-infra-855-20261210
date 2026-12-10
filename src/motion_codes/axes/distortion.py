"""Track resolution and saturation at a fixed quantization grid."""

from math import fsum, sqrt


def measure(grid, vectors):
    powers = [[] for _ in grid.steps]
    max_error = [0.0] * grid.width
    saturated = [0] * grid.width
    count = 0
    for values in vectors:
        cells, limits = grid.quantize(values)
        decoded = grid.dequantize(cells)
        for index in limits:
            saturated[index] += 1
        for index, (reading, restored) in enumerate(zip(values, decoded, strict=True)):
            difference = abs(reading - restored)
            powers[index].append(difference ** 2)
            max_error[index] = max(max_error[index], difference)
        count += 1
    return dict(count=count, saturations=saturated, peak=max_error,
                rms=[sqrt(fsum(p) / count) if count else None for p in powers])


def movement(old, new, grid):
    previous = grid.dequantize(old)
    proposed = grid.dequantize(new)
    return [new - old for old, new in zip(previous, proposed, strict=True)]


def compare_resolution(vectors, dimension, bit_depths):
    from .grid import Grid

    if not isinstance(bit_depths, list) or not bit_depths or len(bit_depths) > 8:
        raise ValueError("specify 1–8 candidate bit depths")
    profiles = []
    for depth in sorted(set(bit_depths)):
        grid = Grid.scale_from(vectors, dimension, depth)
        metrics = measure(grid, vectors)
        worst = max(metrics["peak"], default=0)
        profiles.append({"bits": depth, "grid": grid.wire(), "metrics": metrics, "worst_error": worst})
    return profiles


def edge_report(grid, axes):
    encoded, clipped = grid.quantize(axes)
    low, high = grid.bounds
    per_axis = []
    for index, value in enumerate(encoded):
        per_axis.append(dict(axis=index, code=value,
                             lower_headroom=value - low, upper_headroom=high - value,
                             saturated=index in clipped))
    return dict(encoded=list(encoded), restored=list(grid.dequantize(encoded)), axes=per_axis)
