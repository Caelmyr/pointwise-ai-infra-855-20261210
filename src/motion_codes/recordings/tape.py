"""Byte recording format for compact gesture logs."""

from dataclasses import dataclass
import json
import re

from ..captures import tag


@dataclass(frozen=True, slots=True)
class Tape:
    device: str
    sequence: int
    ticks: tuple
    codes: bytes

    @classmethod
    def read(cls, document):
        device = tag(document.get("device"), "device")
        sequence = document.get("sequence")
        if type(sequence) is not int or not 0 <= sequence < 2**63:
            raise ValueError("recording sequence must be a nonnegative integer")
        ticks = document.get("ticks")
        if not isinstance(ticks, list) or not 1 <= len(ticks) <= 50000:
            raise ValueError("recording must have 1–50000 ticks")
        if any(type(tick) is not int or not 0 <= tick < 2**63 for tick in ticks):
            raise ValueError("ticks must be nonnegative integers")
        if any(a >= b for a, b in zip(ticks, ticks[1:])):
            raise ValueError("recording ticks must be strictly increasing")
        encoded = document.get("codes")
        if not isinstance(encoded, str) or len(encoded) != 2 * len(ticks) or not re.fullmatch(r"[0-9a-fA-F]+", encoded):
            raise ValueError("provide one hex code byte for every tick")
        return cls(device, sequence, tuple(ticks), bytes.fromhex(encoded))

    def wire(self):
        return dict(device=self.device, sequence=self.sequence, ticks=list(self.ticks), codes=self.codes.hex())

    def slice(self, start, stop):
        from bisect import bisect_left
        if not 0 <= start <= stop:
            raise ValueError("invalid playback range")
        offset = bisect_left(self.ticks, start)
        limit = bisect_left(self.ticks, stop, lo=offset)
        return zip(self.ticks[offset:limit], self.codes[offset:limit], strict=True)


def summarize(samples):
    if not samples:
        return dict(count=0, start=None, end=None, transitions=[], idle=0)
    transitions = []
    previous = None
    idle = 0
    counts = {}
    for sample in samples:
        label = sample["label"]
        tick = sample["tick"]
        counts[label] = counts.get(label, 0) + 1
        if previous:
            idle += tick - previous["tick"] - 1
            if label != previous["label"]:
                transitions.append(dict(tick=tick, old=previous["label"], new=label))
        previous = sample
    return dict(count=len(samples), start=samples[0]["tick"], end=samples[-1]["tick"],
                transitions=transitions, idle=idle, counts=counts)
