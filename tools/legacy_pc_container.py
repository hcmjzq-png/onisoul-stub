"""Bounded format-3 UnityWeb/UnityRaw containers; retain original v9 metadata.

The existing port_legacy_media serializer remains the authority for object data.
Only the old container signature and level sizes differ for UnityRaw. No UnityFS,
LZ4 or modern Unity serialization is introduced.
"""
from __future__ import annotations

import lzma
import struct
from tools.port_legacy_media import pack_pc
from tools.repair_unityweb_lzma import MAX_PAYLOAD


def header_info(blob: bytes) -> dict:
    if blob[:9] not in (b"UnityWeb\0", b"UnityRaw\0") or len(blob) < 45:
        raise ValueError("legacy UnityWeb/UnityRaw required")
    version = struct.unpack_from(">I", blob, 9)[0]
    if version != 3:
        raise ValueError("only verified container format 3 is supported")
    pos, strings = 13, []
    for _ in range(2):
        end = blob.index(b"\0", pos)
        strings.append(blob[pos:end].decode("ascii"))
        pos = end + 1
    if pos + 32 > len(blob):
        raise ValueError("truncated legacy header")
    minimum, header, streaming, levels, packed, size, complete, directory = struct.unpack_from(">8I", blob, pos)
    if (levels != 1 or streaming != 1 or header < pos + 32 or header + packed != len(blob)
            or minimum != len(blob) or complete != len(blob) or not 0 < size <= MAX_PAYLOAD
            or not 0 < directory <= size):
        raise ValueError("invalid single-level legacy container bounds")
    if blob.startswith(b"UnityRaw") and packed != size:
        raise ValueError("UnityRaw level lengths disagree")
    return dict(signature=blob[:8].decode(), format=version, player_version=strings[0],
                engine_version=strings[1], header_bytes=header, packed_bytes=packed,
                payload_bytes=size, directory_bytes=directory, fields_offset=pos)


def unpack(blob: bytes) -> tuple[bytes, str, bytes]:
    info = header_info(blob)
    header = info["header_bytes"]
    payload = blob[header:]
    if info["signature"] == "UnityWeb":
        props, dictionary, declared = struct.unpack_from("<BIQ", payload)
        if declared != info["payload_bytes"] or props >= 225 or dictionary > MAX_PAYLOAD:
            raise ValueError("invalid bounded LZMA properties/length")
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[dict(
            id=lzma.FILTER_LZMA1, dict_size=dictionary, lc=props % 9, lp=props // 9 % 5, pb=props // 45)])
        # Original Unity known-length streams may omit EOS. Stop at the declared
        # length exactly, as the legacy player does: asking for one extra byte
        # can decode an incidental zero from the encoder's range-coder flush.
        payload = decoder.decompress(payload[13:], max_length=declared)
        if len(payload) != declared or decoder.unused_data:
            raise ValueError("LZMA payload bounds mismatch")
    if struct.unpack_from(">I", payload)[0] != 1:
        raise ValueError("single archive required")
    end = payload.index(b"\0", 4)
    name = payload[4:end].decode("ascii")
    offset, size = struct.unpack_from(">II", payload, end + 1)
    if offset < end + 9 or offset + size != len(payload) or offset != info["directory_bytes"]:
        raise ValueError("invalid legacy archive bounds")
    return blob[:header], name, payload[offset:]


def pack(header: bytes, archive: str, node: bytes, compression: str = "raw") -> bytes:
    if compression not in ("raw", "lzma"):
        raise ValueError("compression must be raw or lzma")
    if compression == "lzma":
        return pack_pc(b"UnityWeb\0" + header[9:], archive, node)
    directory = struct.pack(">I", 1) + archive.encode("ascii") + b"\0"
    offset = (len(directory) + 11) & ~3
    payload = (directory + struct.pack(">II", offset, len(node))).ljust(offset, b"\0") + node
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("output exceeds offline media limit")
    pos = 13
    for _ in range(2):
        pos = header.index(b"\0", pos) + 1
    result = bytearray(b"UnityRaw\0" + header[9:])
    length = len(result) + len(payload)
    struct.pack_into(">8I", result, pos, length, len(result), 1, 1,
                     len(payload), len(payload), length, offset)
    blob = bytes(result) + payload
    header_info(blob)
    return blob
