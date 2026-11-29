"""Bounded legacy PC bundle containers and v9 object-table serialization."""
from __future__ import annotations

from hashlib import md5
import lzma
import struct

MAX_PAYLOAD = 256 * 1024 * 1024


def request_file(logical: str) -> str:
    return md5(logical.encode("utf-16le")).hexdigest() + ".unity3d"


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


def pack_pc(header: bytes, name: str, node: bytes) -> bytes:
    directory = struct.pack('>I', 1) + name.encode('ascii') + b'\0'
    offset = (len(directory) + 8 + 3) & ~3
    directory += struct.pack('>II', offset, len(node))
    payload = directory.ljust(offset, b'\0') + node
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('output exceeds offline media limit')
    comp = lzma.compress(payload, format=lzma.FORMAT_ALONE,
        filters=[dict(id=lzma.FILTER_LZMA1, dict_size=1 << 23, lc=3, lp=0, pb=2)])
    comp = comp[:5] + struct.pack('<Q', len(payload)) + comp[13:]
    pos = 13
    for _ in range(2):
        pos = header.index(b'\0', pos) + 1
    result = bytearray(header)
    struct.pack_into('>IIIIIIII', result, pos, len(header) + len(comp),
        len(header), 1, 1, len(comp), len(payload), len(header) + len(comp), offset)
    blob = bytes(result) + comp
    header_info(blob)
    return blob


def repack_serialized(raw: bytes, sf, replacements: dict[int, bytes]) -> bytes:
    """Preserve v9 metadata; change only object offsets/sizes and file length.

    UnityPy records metadata offsets in the parent reader's address space, so
    subtract byte_base_offset. Verify both original values before writing them.
    """
    if sf.header.version != 9 or sf.header.endian != '<' or int(sf.target_platform) != 7:
        raise ValueError('little-endian v9 WebPlayerStreamed PC template required')
    if not 20 <= sf.header.data_offset <= len(raw) or sf.header.file_size != len(raw):
        raise ValueError('invalid PC serialized-file bounds')
    if not replacements.keys() <= sf.objects.keys():
        raise ValueError('replacement references an unknown object')
    out = bytearray(raw[:sf.header.data_offset])
    previous_end = sf.header.data_offset
    for obj in sorted(sf.objects.values(), key=lambda o: o.byte_start):
        if obj.byte_start < previous_end or obj.byte_start + obj.byte_size > len(raw):
            raise ValueError('overlapping or truncated PC template object')
        previous_end = obj.byte_start + obj.byte_size
        out += b'\0' * (-len(out) % 8)
        relative = len(out) - sf.header.data_offset
        data = replacements.get(obj.path_id, raw[obj.byte_start:obj.byte_start + obj.byte_size])
        for field, previous, updated in (
            ('byte_start_offset', obj.byte_start - sf.header.data_offset, relative),
            ('byte_size_offset', obj.byte_size, len(data)),
        ):
            position, width = getattr(obj, field)
            position -= obj.byte_base_offset
            if width != 4 or not 20 <= position <= sf.header.data_offset - 4:
                raise ValueError('unsupported object metadata offset')
            if struct.unpack_from('<I', raw, position)[0] != previous:
                raise ValueError('object metadata does not match the PC template')
            struct.pack_into('<I', out, position, updated)
        out += data
    struct.pack_into('>I', out, 4, len(out))
    return bytes(out)


def rebuild_v9_objects(raw: bytes, sf, original: dict, replacements: dict[int, bytes], *,
                       additions: dict[int, int], keep: set[int] | None = None) -> bytes:
    """Update the native 20-byte v9 object table; keep type trees verbatim.

    UnityPy 1.10.18's recursive type-tree writer cannot save this old v9 schema.
    Reuse the repository's offset-patching approach rather than regenerating it.
    """
    if sf.big_id_enabled or sf.header.version != 9 or sf.header.endian != "<":
        raise ValueError("only native v9 32-bit PathID tables are supported")
    rows = sorted(original.values(), key=lambda obj: obj.byte_start_offset[0])
    positions = [obj.byte_start_offset[0]-obj.byte_base_offset-4 for obj in rows]
    count_pos = positions[0]-4
    if positions != list(range(count_pos+4, count_pos+4+20*len(rows), 20)):
        raise ValueError("unexpected v9 object table stride")
    if struct.unpack_from("<I", raw, count_pos)[0] != len(rows):
        raise ValueError("v9 object table count mismatch")
    metadata_end = 20+struct.unpack_from(">I", raw)[0]
    table_end = positions[-1]+20
    if not 20 <= count_pos < table_end <= metadata_end <= sf.header.data_offset:
        raise ValueError("invalid v9 metadata bounds")
    records = {obj.path_id: raw[pos:pos+20] for obj, pos in zip(rows, positions)}
    added = {pid: records[donor] for pid, donor in additions.items()}
    if keep is not None:
        records = {pid: records[pid] for pid in keep}
    records.update(added)
    metadata = bytearray(raw[20:count_pos]+struct.pack("<I", len(records)))
    data = bytearray()
    for pid, record in sorted(records.items()):
        data.extend(bytes(-len(data) % 8))
        payload = replacements.get(pid)
        if payload is None:
            obj = original[pid]
            payload = raw[obj.byte_start:obj.byte_start+obj.byte_size]
        record = bytearray(record)
        struct.pack_into("<iII", record, 0, pid, len(data), len(payload))
        metadata.extend(record)
        data.extend(payload)
    metadata.extend(raw[table_end:metadata_end])
    offset = (20+len(metadata)+15) & ~15
    header = bytearray(raw[:20])
    struct.pack_into(">4I", header, 0, len(metadata), offset+len(data), 9, offset)
    return (bytes(header)+bytes(metadata)).ljust(offset, b"\0")+bytes(data)
