# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep J820AP writable memory inside one collection segment on sheng.

This runs in a temporary copy of XnuPrelink, after placed code and before
link-editor tables are built. No change to matching or kext addresses.
"""
import struct

PAGE = 0x4000


def require(ok, reason):
    if not ok:
        raise ValueError("sheng 24A446 layout: " + reason)


def prefix_start(base, data, end_code, occupied, size):
    """Return the last possible aligned base below the first kept kext."""
    start = data["va"]
    end = start + data["size"]
    require(size > 0 and data["size"] > 0 and data["size"] == data["filesize"]
            and start - base == data["fileoff"], "expected linear file-backed __DATA")
    require(all(x % PAGE == 0 for x in (base, start, end, end_code, size)), "unaligned data or code")
    require(base < end_code <= start, "unexpected code boundary")
    limit = end
    for lo, hi in occupied:
        require(lo < hi, "invalid retained segment")
        if hi <= end_code or lo >= end:
            continue
        require(lo >= start, "retained object in candidate prefix")
        limit = min(limit, lo)
    new = min(start, (limit - size) & -PAGE)
    require(new >= end_code, "no room before first retained kext")
    return new


def place(layout):
    data = layout.roots["__DATA"]
    code = layout.roots["__TEXT_EXEC"]
    n = layout.segment("__DATA")
    require(layout.page_size == PAGE, "expected 16 KiB")
    require(layout.segment("__PRELINK_DATA")["size"] == 0, "non-empty data marker")
    require(not any(s["segment"] == "__DATA" for s in layout.cache.sections),
            "collection data has section records")
    require(struct.unpack_from("<4I", layout.cache.data, data["command_offset"] + 56) == (3, 3, 0, 0),
            "unexpected protection, sections or flags")
    cut = code["va"] + code["size"]
    require(cut == layout.end("__KLD") == layout.end("__LAST"), "unexpected code end")
    address = prefix_start(layout.cache.base, data, cut, layout.occupied, n["size"])
    extra = data["va"] - address
    for name, root in layout.roots.items():
        # XnuPrelink moves the old collection XML from the original input
        # to its own mapping before validation. No retained code lives there.
        if name not in ("__DATA", "__PRELINK_INFO") and root["size"]:
            require(root["va"] + root["size"] <= address or root["va"] >= data["va"] + data["size"],
                    "overlap with " + name)
    # Moving just the lower boundary leaves retained addresses and file offsets
    # unchanged. The emitter clears the native span (including BSS) before copy.
    data.update(va=address, fileoff=data["fileoff"] - extra, size=data["size"] + extra,
                filesize=data["filesize"] + extra)
    layout.reserve("__DATA", address)
    return False

def inspect(image, statistics, image_type):
    """Check the final collection rather than trusting the requested layout."""
    base = image.base
    parent = {s["name"]: s for s in image.segments}
    require(len(parent) == len(image.segments) and "__NATIVE_DATA" not in parent,
            "ambiguous collection data")
    embedded = image_type(image.data, image.entries["com.apple.kernel"][1])
    segments = {s["name"]: s for s in embedded.segments}
    data, inner = parent["__DATA"], segments["__DATA"]
    code = parent["__TEXT_EXEC"]
    marker = segments["__PRELINK_DATA"]
    end = inner["va"] + inner["size"]
    limit = data["va"] + data["size"]
    start = data["va"]
    gap = start - code["va"] - code["size"]
    require(start == inner["va"] and start - base == data["fileoff"] == inner["fileoff"]
            and data["size"] == data["filesize"] and limit - base <= len(image.data)
            and 0 < inner["filesize"] <= inner["size"] and end <= limit
            and gap >= 0 and all(v % PAGE == 0 for v in (start, end, gap, limit)),
            "wrong payload bounds")
    require(marker["va"] == end and marker["size"] == 0, "bad prelinked data boundary")
    for owner, seg in ((image, data), (embedded, inner)):
        require(struct.unpack_from("<II", owner.data, seg["command_offset"] + 56) == (3, 3),
                "data is not read/write only")
    for s in image.segments:
        if s["name"] == "__DATA" or s["size"] == 0:
            continue
        require(s["va"] + s["size"] <= start or s["va"] >= limit, "overlapping root mapping")
    count = 0
    for name, (_, offset) in image.entries.items():
        if name == "com.apple.kernel":
            continue
        for s in image_type(image.data, offset).segments:
            if not s["size"] or s["name"] == "__LINKEDIT":
                continue
            require(s["va"] + s["size"] <= start or s["va"] >= end, "overlapping kext mapping")
            require(not s["filesize"] or s["fileoff"] + s["filesize"] <= start - base or
                    s["fileoff"] >= end - base, "overlapping kext bytes")
            count += 1
    zero = 0
    for s in embedded.sections:
        if s["segment"] != "__DATA" or not s["size"]:
            continue
        require(start <= s["va"] and s["va"] + s["size"] <= end, "section outside data")
        if s["name"] in ("__common", "__bss"):
            pos = s["va"] - base
            require(not any(image.data[pos:pos + s["size"]]), "uncleared " + s["name"])
            zero += s["size"]
    sites = len(image.fixups())
    require(count > 0 and zero > 0 and sites > 0 and
            sites == statistics["native_chain_sites"] + statistics["kext_chain_sites_kept"],
            "unexpected fixups or missing sections")
    return dict(native_bytes=inner["size"], code_gap_bytes=gap, retained_segments=count,
                zero_bytes=zero, chain_sites=sites, separate_native_data=False)
