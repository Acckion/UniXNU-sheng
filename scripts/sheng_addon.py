# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Parse a local sheng NGPUADD2 receipt without extracting any of its files."""
from pathlib import PurePosixPath
import struct
import zlib


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(raw):
    require(24 <= len(raw) <= 192 << 20, "invalid addon size")
    magic, count, reserved, length = struct.unpack_from("<8sIIQ", raw)
    require(magic == b"NGPUADD2" and length == len(raw) and not reserved
            and 0 < count <= 4096, "invalid NGPUADD2 header")
    index, names, entries, remaining = 24, set(), {}, 384 << 20

    def field(n):
        nonlocal index
        end = index + n
        padded = (end + 7) & ~7
        require(padded <= length and not any(raw[end:padded]), "bad record bounds or padding")
        chunk = raw[index:end]
        index = padded
        return chunk

    for _ in range(count):
        plen, mode, size, stored = struct.unpack("<IIQQ", field(24))
        require(2 <= plen <= 160 and mode in (0o644, 0o755) and size <= min(remaining, 96 << 20)
                and stored, "invalid name, mode or size")
        key = field(plen)
        require(key[-1] == 0 and all(c >= 32 and c != 127 for c in key[:-1]), "invalid file name")
        name = key[:-1].decode("utf-8")
        path = PurePosixPath(name)
        require(not path.is_absolute() and name == path.as_posix() and len(path.parts) > 1 and
                ".." not in name and "\\" not in name and name.casefold() not in names,
                "duplicate or unsafe addon path")
        names.add(name.casefold())
        unpacker = zlib.decompressobj()
        body = unpacker.decompress(field(stored), size + 1)
        require(unpacker.eof and not unpacker.unused_data and not unpacker.unconsumed_tail
                and len(body) == size, "invalid compressed stream")
        entries[name] = (mode, body)
        remaining -= size
    require(index == length, "unclaimed bytes after NGPUADD2 records")
    for name in names:
        require(not any(str(p) in names for p in PurePosixPath(name).parents), "path collision")
    return entries
