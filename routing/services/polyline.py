"""Encoded-polyline codec (Google format; OSRM uses precision 5 or 6)."""
from __future__ import annotations


def decode(encoded: str, precision: int = 6) -> list[tuple[float, float]]:
    """Decode to a list of (lat, lon)."""
    factor = 10 ** precision
    coords: list[tuple[float, float]] = []
    index = lat = lng = 0
    length = len(encoded)
    while index < length:
        for axis in (0, 1):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if axis == 0:
                lat += delta
            else:
                lng += delta
        coords.append((lat / factor, lng / factor))
    return coords


def encode(coords, precision: int = 6) -> str:
    """Encode (lat, lon) pairs. Used by tests and the local mock router."""
    factor = 10 ** precision
    out: list[str] = []
    prev_lat = prev_lng = 0
    for lat, lng in coords:
        for value, prev in ((round(lat * factor), prev_lat), (round(lng * factor), prev_lng)):
            delta = value - prev
            delta = ~(delta << 1) if delta < 0 else delta << 1
            while delta >= 0x20:
                out.append(chr((0x20 | (delta & 0x1F)) + 63))
                delta >>= 5
            out.append(chr(delta + 63))
        prev_lat, prev_lng = round(lat * factor), round(lng * factor)
    return "".join(out)
