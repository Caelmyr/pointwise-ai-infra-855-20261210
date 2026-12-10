"""Fixtures for a wristband profile and a repeatable workshop demo."""

import random


DEMO_GRID = {"step": [1, 1], "bits": 8}
DEMO_PROBES = [{"clip": "rest-tap", "label": "tap", "axes": [0, 0]},
               {"clip": "end-rotate", "label": "rotate", "axes": [8, 0]}]


def codebook(name, tap=(0, 0), rotate=(8, 0)):
    return dict(name=name, grid=DEMO_GRID.copy(),
                slots=[dict(code=20, label="tap", cells=list(tap)),
                       dict(code=10, label="rotate", cells=list(rotate))])


def reference_captures():
    specifications = [("a1", "A", "tap", 2), ("b1", "B", "tap", 4),
                      ("a2", "A", "rotate", 4), ("b2", "B", "rotate", 6)]
    return [dict(serial=key, station=station, label=label, axes=[angle, 0])
            for key, station, label, angle in specifications]


def recording(count, seed, dimensions, noise):
    if type(count) is not int or not 1 <= count <= 300000:
        raise ValueError("observation count must be within 1–300000")
    if type(dimensions) is not int or not 1 <= dimensions <= 12:
        raise ValueError("dimensions must be in [1,12]")
    if type(noise) not in (int, float) or not 0 <= noise <= 16:
        raise ValueError("capture noise must be within [0,16]")
    generator = random.Random(seed)
    stations = ("north", "south", "east")
    labels = ("tap", "rotate", "double")
    for index in range(count):
        signal = index % len(labels)
        label = labels[signal]
        station = stations[(index // len(labels)) % len(stations)]
        values = [signal * 8 + generator.uniform(-noise, noise) * (axis + 1)
                  for axis in range(dimensions)]
        yield dict(serial=f"sample.{index}", station=station, label=label,
                   axes=values, mass=0.25 + index % 5, active=index % 17 != 0)


def tour(call):
    call("/books/save", codebook("firmware-a"))
    call("/books/switch", {"name": "firmware-a", "epoch": 0})
    first = call("/packages/issue", dict(device="wrist-7", name="firmware-a", probes=DEMO_PROBES, minimum=1))
    fitting = call("/fit", dict(grid=DEMO_GRID, captures=reference_captures(), chunk=3))
    resolved = {center["label"]: center["cells"] for center in fitting["centers"]}
    call("/books/save", codebook("full-fit", resolved["tap"], resolved["rotate"]))
    call("/books/switch", {"name": "full-fit", "epoch": 1})
    second = call("/packages/issue", dict(device="wrist-7", name="full-fit", probes=DEMO_PROBES, minimum=1))
    changed = call("/recordings/capture", dict(device="wrist-7", sequence=7,
                                                package=second["package"]["package"],
                                                readings=[{"tick": 5, "axes": [3, 0]}, {"tick": 8, "axes": [6, 0]}]))
    reading = call("/recordings/read", {"device": "wrist-7", "sequence": 7})
    return dict(base_package=first["package"]["package"], active_package=second["package"]["package"],
                centers=resolved, codes=changed["recording"]["codes"], timeline=reading)
