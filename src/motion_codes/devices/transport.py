"""Transport immutable device packages as framed JSON with integrity checks."""

from hashlib import sha256
import json
import struct

from ..codebooks import Codebook, canonical


HEADER = struct.Struct("!4sI")
MAGIC = b"WCFG"
CONTENT_LIMIT = 100_000


def encode(payload):
    validated = validate(payload)
    body = canonical(validated).encode("utf-8")
    if len(body) > CONTENT_LIMIT:
        raise ValueError("configuration package exceeds storage budget")
    return HEADER.pack(MAGIC, len(body)) + body + sha256(body).digest()


def decode(frame):
    if len(frame) < HEADER.size + 32:
        raise ValueError("incomplete configuration frame")
    magic, size = HEADER.unpack_from(frame)
    if magic != MAGIC or size > CONTENT_LIMIT:
        raise ValueError("unknown or oversized configuration frame")
    if size != len(frame) - HEADER.size - 32:
        raise ValueError("configuration frame length mismatch")
    body = frame[HEADER.size:-32]
    if sha256(body).digest() != frame[-32:]:
        raise ValueError("configuration frame checksum mismatch")
    return validate(json.loads(body))


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("configuration must be an object")
    book = Codebook(payload["calibration"])
    if book.digest != payload.get("digest") or book.name != payload.get("book"):
        raise ValueError("configuration book digest mismatch")
    identity = payload.get("package")
    body = {key: value for key, value in payload.items() if key != "package"}
    if sha256(canonical(body).encode()).hexdigest() != identity:
        raise ValueError("configuration package identity mismatch")
    return payload
