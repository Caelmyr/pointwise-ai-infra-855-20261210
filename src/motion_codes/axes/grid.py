"""Integer axes shared by fitting stations and wristbands."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from math import isfinite

from ..captures import vector


@dataclass(frozen=True, slots=True)
class Grid:
    steps: tuple
    zero: tuple
    bits: int

    @classmethod
    def read(cls, document):
        if not isinstance(document, dict) or not isinstance(document.get("step"), list):
            raise ValueError("grid steps must be an array")
        n = len(document["step"])
        if not 1 <= n <= 12:
            raise ValueError("grid must have 1–12 axes")
        steps = vector(document["step"], n)
        if any(step < 1e-9 for step in steps):
            raise ValueError("grid steps must be at least 1e-9")
        zero = vector(document.get("zero", [0] * n), n)
        bits = document.get("bits", 8)
        if type(bits) is not int or not 2 <= bits <= 16:
            raise ValueError("grid bits must be within 2–16")
        return cls(steps, zero, bits)

    def wire(self):
        return dict(step=list(self.steps), zero=list(self.zero), bits=self.bits)

    @property
    def width(self):
        return len(self.steps)

    @property
    def bounds(self):
        return -(1 << (self.bits - 1)), (1 << (self.bits - 1)) - 1

    def quantize(self, axes):
        plain = vector(axes, self.width)
        lo, hi = self.bounds
        clipped = []
        units = []
        with localcontext() as context:
            context.prec = 42
            for index, (value, step, zero) in enumerate(zip(plain, self.steps, self.zero, strict=True)):
                scaled = (Decimal(str(value)) - Decimal(str(zero))) / Decimal(str(step))
                code = int(scaled.to_integral_value(rounding=ROUND_HALF_EVEN))
                bounded = max(lo, min(hi, code))
                if bounded != code:
                    clipped.append(index)
                units.append(bounded)
        return tuple(units), tuple(clipped)

    def dequantize(self, cells):
        if len(cells) != self.width:
            raise ValueError("integer vector width differs from grid")
        lower, upper = self.bounds
        values = []
        for code, step, zero in zip(cells, self.steps, self.zero, strict=True):
            if type(code) is not int or not lower <= code <= upper:
                raise ValueError("integer axis outside of grid")
            values.append(zero + code * step)
        return tuple(values)

    @classmethod
    def scale_from(cls, vectors, dimension, bits=8):
        if type(bits) is not int or not 2 <= bits <= 16:
            raise ValueError("unexpected bit depth")
        if type(dimension) is not int or not 1 <= dimension <= 12:
            raise ValueError("unexpected dimension")
        maxima = [0.0] * dimension
        observed = 0
        for row in vectors:
            for index, value in enumerate(vector(row, dimension)):
                maxima[index] = max(maxima[index], abs(value))
            observed += 1
        if not observed:
            raise ValueError("a scale requires at least one vector")
        max_code = (1 << (bits - 1)) - 1
        return cls(tuple(max(1e-9, value / max_code) for value in maxima), (0.0,) * dimension, bits)
