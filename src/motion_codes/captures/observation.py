"""Acquisition schema for inertial training vectors."""

from dataclasses import dataclass
from math import isfinite


def tag(value, field):
    if not isinstance(value, str) or not value or len(value) > 48:
        raise ValueError(f"{field} needs a nonempty string of at most 48 characters")
    if any(ord(letter) < 32 for letter in value):
        raise ValueError(f"{field} contains control bytes")
    return value


def vector(values, dimension):
    if not isinstance(values, (list, tuple)) or len(values) != dimension:
        raise ValueError(f"vector must have {dimension} axes")
    if any(type(value) not in (int, float) or not -1e6 <= value <= 1e6 for value in values):
        raise ValueError("axes must be finite numbers in ±1000000")
    return tuple(float(value) for value in values)


@dataclass(frozen=True, slots=True)
class Capture:
    serial: str
    station: str
    label: str
    axes: tuple
    mass: float
    active: bool

    @classmethod
    def read(cls, row, dimension):
        if not isinstance(row, dict):
            raise ValueError("capture must be an object")
        serial = tag(row.get("serial"), "serial")
        station = tag(row.get("station"), "station")
        label = tag(row.get("label"), "label")
        axes = vector(row.get("axes"), dimension)
        mass = row.get("mass", 1)
        active = row.get("active", True)
        if type(mass) not in (float, int) or not 0 <= mass <= 1e6:
            raise ValueError("mass must be in [0,1000000]")
        if type(active) is not bool:
            raise ValueError("active must be boolean")
        return cls(serial, station, label, axes, float(mass), active)

    def wire(self):
        return dict(serial=self.serial, station=self.station, label=self.label,
                    axes=list(self.axes), mass=self.mass, active=self.active)

    @property
    def effective(self):
        return self.active and self.mass > 0


def validate_weights(weights, expected):
    if len(weights) != expected:
        raise ValueError("there must be one weight per axis")
    if any(type(x) not in (float, int) or not isfinite(x) or not 0 < x <= 100 for x in weights):
        raise ValueError("axis weights must be positive and at most 100")
    return tuple(float(x) for x in weights)
