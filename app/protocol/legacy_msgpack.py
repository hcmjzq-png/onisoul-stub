"""The small MessagePack subset read by the PC's MsgPack.ResponseUnpacker.

Use legacy raw16/raw32 strings, never str8/bin/ext from newer MessagePack.
Native arrays become pre-sized Hashtables with integer keys. This preserves
the relative order of character prizes in mixed lottery results; JSON string
keys in differently sized Hashtables do not provide that guarantee.
"""
from __future__ import annotations

import math
import struct


class NativeMsgpackResponse(dict):
    """Keep diagnostic JSON maps; send selected ordered rows as native arrays."""
    def native_payload(self):
        return {key: list(value.values()) if key in ("prizes", "characters", "equips") else value
                for key, value in self.items()}


def pack(value, *, _depth=0):
    if _depth > 64:
        raise ValueError("MessagePack nesting limit")
    if value is None:
        return b"\xc0"
    if isinstance(value, bool):
        return b"\xc3" if value else b"\xc2"
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or abs(value) > 2**53:
            raise ValueError("MessagePack number outside PC double range")
        return b"\xcb" + struct.pack(">d", value)
    def header(size, base, short, long, inline):
        if size < inline:
            return bytes((base | size,))
        if size <= 65535:
            return bytes((short,)) + struct.pack(">H", size)
        return bytes((long,)) + struct.pack(">I", size)
    if isinstance(value, str):
        raw = value.encode("utf8")
        return header(len(raw), 0xa0, 0xda, 0xdb, 32) + raw
    if isinstance(value, (list, tuple)):
        return header(len(value), 0x90, 0xdc, 0xdd, 16) + b"".join(
            pack(item, _depth=_depth + 1) for item in value)
    if isinstance(value, dict):
        return header(len(value), 0x80, 0xde, 0xdf, 16) + b"".join(
            pack(key, _depth=_depth + 1) + pack(item, _depth=_depth + 1)
            for key, item in value.items())
    raise ValueError("unsupported MessagePack value")


def unpack(raw: bytes):
    """Decode our bounded native response subset for redacted gateway capture."""
    position = 0
    def take(count):
        nonlocal position
        if count < 0 or position + count > len(raw):
            raise ValueError("truncated MessagePack")
        value = raw[position:position + count]
        position += count
        return value
    def length(width):
        return int.from_bytes(take(width), "big")
    def read(depth=0):
        if depth > 64:
            raise ValueError("MessagePack nesting limit")
        prefix = take(1)[0]
        if prefix == 0xc0:
            return None
        if prefix in (0xc2, 0xc3):
            return prefix == 0xc3
        if prefix == 0xcb:
            value, = struct.unpack(">d", take(8))
            if not math.isfinite(value):
                raise ValueError("non-finite MessagePack")
            return value
        if 0xa0 <= prefix <= 0xbf or prefix in (0xda, 0xdb):
            size = prefix & 31 if prefix < 0xc0 else length(2 if prefix == 0xda else 4)
            return take(size).decode("utf8")
        if 0x90 <= prefix <= 0x9f or prefix in (0xdc, 0xdd):
            size = prefix & 15 if prefix < 0xc0 else length(2 if prefix == 0xdc else 4)
            if size > len(raw) - position:
                raise ValueError("invalid MessagePack array size")
            return [read(depth + 1) for _ in range(size)]
        if 0x80 <= prefix <= 0x8f or prefix in (0xde, 0xdf):
            size = prefix & 15 if prefix < 0xc0 else length(2 if prefix == 0xde else 4)
            if size * 2 > len(raw) - position:
                raise ValueError("invalid MessagePack map size")
            result = {}
            for _ in range(size):
                key, value = read(depth + 1), read(depth + 1)
                if not isinstance(key, str) or key in result:
                    raise ValueError("invalid or duplicate MessagePack map key")
                result[key] = value
            return result
        raise ValueError("unsupported MessagePack prefix")
    result = read()
    if position != len(raw):
        raise ValueError("trailing MessagePack bytes")
    return result
