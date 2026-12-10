"""Encode the signed quantization grid into compact little-endian axis words."""

from collections.abc import Iterable


def pack_vectors(grid, vectors):
    if not isinstance(vectors, Iterable):
        raise ValueError("vectors must be iterable")
    encoding = 0
    count = 0
    mask = (1 << grid.bits) - 1
    used = 0
    packet = bytearray()
    clipping = []
    for axes in vectors:
        codes, limited = grid.quantize(axes)
        if limited:
            clipping.append(dict(index=count, axes=list(limited)))
        for code in codes:
            encoding |= (code & mask) << used
            used += grid.bits
            while used >= 8:
                packet.append(encoding & 255)
                encoding >>= 8
                used -= 8
        count += 1
    if used:
        packet.append(encoding)
    return bytes(packet), dict(vectors=count, clipping=clipping, trailing_pad=(8 - used) % 8)


def unpack_vectors(grid, packed, count):
    if type(count) is not int or count < 0:
        raise ValueError("vector count must be a nonnegative integer")
    needed = count * grid.width * grid.bits
    if len(packed) != (needed + 7) // 8:
        raise ValueError("packed vector length disagrees with count")
    mask = (1 << grid.bits) - 1
    sign = 1 << (grid.bits - 1)
    chunk = used = cursor = 0
    rows = []
    for _ in range(count):
        vector = []
        for _ in range(grid.width):
            while used < grid.bits:
                chunk |= packed[cursor] << used
                cursor += 1
                used += 8
            code = chunk & mask
            vector.append(code - mask - 1 if code >= sign else code)
            chunk >>= grid.bits
            used -= grid.bits
        rows.append(grid.dequantize(vector))
    if chunk:
        raise ValueError("nonzero padding in packed vectors")
    return rows
