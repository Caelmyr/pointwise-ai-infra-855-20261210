"""Numeric batch diagnostics for the station fit."""

import math
import random
from time import monotonic_ns
import tracemalloc

from ..reducer import drift, fit
from .sample import recording


def grid_for(dimensions):
    return dict(step=[0.125] * dimensions, bits=12)


def time_fits(count, seed, dimensions, repeats, chunk):
    if type(repeats) is not int or not 1 <= repeats <= 24:
        raise ValueError("repeat count must be within 1–24")
    samples = list(recording(count, seed, dimensions, 0.5))
    durations = []
    memory = []
    for _ in range(repeats):
        tracemalloc.start()
        try:
            start = monotonic_ns()
            report = fit(dict(grid=grid_for(dimensions), captures=samples, chunk=chunk))
            durations.append((monotonic_ns() - start) / 1e9)
            memory.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
    p95 = sorted(durations)[math.ceil(0.95 * repeats) - 1]
    return dict(count=count, labels=len(report["centers"]), p95_ms=1000 * p95,
                observations_per_second=count * repeats / math.fsum(durations), peak_bytes=max(memory))


def permute_fits(count, seed, dimensions, trials, chunk):
    if type(trials) is not int or not 1 <= trials <= 100:
        raise ValueError("trial count must be within 1–100")
    if type(chunk) is not int or not 1 <= chunk <= 16000:
        raise ValueError("comparison chunk must be in [1,16000]")
    rows = list(recording(count, seed, dimensions, 0.5))
    grid = grid_for(dimensions)
    original = fit(dict(grid=grid, captures=rows, chunk=chunk))
    gen = random.Random(seed ^ 8719)
    failures = []
    max_error = 0.0
    for trial in range(trials):
        comparison = list(rows)
        gen.shuffle(comparison)
        if len(rows) > 1 and trial % 2 == 0:
            comparison.append(comparison[0])
        measured = fit(dict(grid=grid, captures=comparison, chunk=gen.randint(1, chunk)))
        differences = drift(original, measured)
        for before, after in zip(original["centers"], measured["centers"], strict=True):
            if before["raw"] is not None and after["raw"] is not None:
                max_error = max(max_error, *(abs(a - b) for a, b in zip(before["raw"], after["raw"], strict=True)))
        if not differences["stable"]:
            failures.append(dict(trial=trial, differences=differences["changed"]))
    return dict(matched=not failures and max_error <= 1e-12, trials=trials,
                worst_center_error=max_error, failures=failures)


def batch_profile(count, seed, dimensions, caps):
    if not caps or any(type(n) is not int or n < 1 for n in caps):
        raise ValueError("at least one positive chunk size is required")
    samples = list(recording(count, seed, dimensions, 1.5))
    report = []
    before = None
    for chunk in sorted(set(caps)):
        start = monotonic_ns()
        measured = fit(dict(grid=grid_for(dimensions), captures=samples, chunk=chunk))
        runtime = (monotonic_ns() - start) / 1e6
        report.append(dict(chunk=chunk, elapsed_ms=runtime,
                           comparison=drift(before, measured) if before is not None else None))
        before = measured
    return {"count": count, "profile": report}
