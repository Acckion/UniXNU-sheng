# SPDX-License-Identifier: BSD-2-Clause-Patent
"""NativeIOA2Audio bindings for the sheng J820AP 24A446 fileset.

Use the driver's original thunk macro and the tablet collection's own
entry points. The profile build number alone does not select this ABI.
No stock code, class metadata or pointer authentication policy is changed.
"""
from hashlib import sha256
from pathlib import Path
import struct

OWNER = "com.apple.iokit.IOAudio2Family"
DONOR = 0xfffffe0007004000
OUTPUT = 0xfffffff007004000
VT = 0x1305380  # First virtual method, after the two ABI header words.
COUNT = 197
TEMPLATE = "4f2f18708f6cfbf5c521c94257aa4faf0d0577d6975e54fd10614080398c0877"
SLOT_TYPES = "13150d3144b689be0d18b1c7ad08ffc17f96aff0dde4fde0265357f3836d3cc7"
# Constructor and base destructor are not virtual. Both start at LC_FUNCTION_STARTS
# entries. The constructor installs this exact vtable and D2 shares D1's parent.
SPECIAL = {
    0x3080f70: (56, "ded47cb7e093f02c0270d2b8a5a6cd43a3a351f19c1241d7ccfe9a1091b307a5"),
    0x3080fe0: (8, "8f4c7f5cc893f94b8ce72547004e4d27f4975b6ea06396cd8ec68878a909700d"),
}
# ABI symbol, zero-based virtual method or None, target relative to collection base.
BINDINGS = (
    ("__ZN14IOAudio2DeviceC2EPK11OSMetaClass", None, 0x3080f70),
    ("__ZN14IOAudio2DeviceD2Ev", None, 0x3080fe0),
    ("__ZN14IOAudio2Device4freeEv", 14, 0x3081234),
    ("_native_ioa2_super_free", 14, 0x3081234),
    ("__ZN14IOAudio2Device4initEP12OSDictionary", 21, 0x30811e4),
    ("__ZN14IOAudio2Device13setPropertiesEP8OSObject", 44, 0x3081650),
    ("__ZN14IOAudio2Device15configureReportEP19IOReportChannelListjPvS2_", 81, 0x3082584),
    ("__ZN14IOAudio2Device12updateReportEP19IOReportChannelListjPvS2_", 82, 0x308243c),
    ("__ZN14IOAudio2Device5startEP9IOService", 86, 0x308131c),
    ("_native_ioa2_super_start", 86, 0x308131c),
    ("__ZN14IOAudio2Device4stopEP9IOService", 87, 0x30815d4),
    ("__ZN14IOAudio2Device13newUserClientEP4taskPvjP12OSDictionaryPP12IOUserClient", 140, 0x3081aec),
    ("__ZNK14IOAudio2Device17isIOEngineRunningEv", 168, 0x308173c),
    ("__ZN14IOAudio2Device13startIOEngineEv", 169, 0x308174c),
    ("_native_ioa2_super_startIOEngine", 169, 0x308174c),
    ("__ZN14IOAudio2Device12stopIOEngineEv", 170, 0x308187c),
    ("_native_ioa2_super_stopIOEngine", 170, 0x308187c),
    ("__ZN14IOAudio2Device22startIOEngineWithFlagsEjPy", 171, 0x30819a8),
    ("_native_ioa2_super_startIOEngineWithFlags", 171, 0x30819a8),
    ("__ZN14IOAudio2Device21stopIOEngineWithFlagsEjPy", 172, 0x3081a0c),
    ("_native_ioa2_super_stopIOEngineWithFlags", 172, 0x3081a0c),
    ("__ZN14IOAudio2Device12_ioa2Slot568Eyyyyyy", 173, 0x3081a70),
    ("__ZNK14IOAudio2Device17getIOEngineStatusEv", 174, 0x3081aac),
    ("_native_ioa2_super_getIOEngineStatus", 174, 0x3081aac),
    ("__ZN14IOAudio2Device12_ioa2Slot578Ejjj", 175, 0x3081a7c),
    ("__ZN14IOAudio2Device12_ioa2Slot580Ejj", 176, 0x3081a8c),
    ("__ZN14IOAudio2Device12_ioa2Slot588Eyyyyyy", 177, 0x3081a9c),
    ("__ZN14IOAudio2Device12_ioa2Slot590EP24IOAudio2DeviceUserClient", 178, 0x3081da0),
    ("__ZN14IOAudio2Device24registerNotificationPortEP8ipc_portjj", 179, 0x3081e58),
    ("__ZN14IOAudio2Device22sendSingleNotificationEjjjjyy", 180, 0x3081e88),
    ("__ZN14IOAudio2Device21sendMultiNotificationEjPK20IOAudio2Notification", 181, 0x3081ef4),
    ("__ZN14IOAudio2Device19clientMemoryForTypeEjPjPP18IOMemoryDescriptor", 182, 0x3081fec),
    ("__ZN14IOAudio2Device15setControlValueEjjPj", 183, 0x3082170),
    ("__ZN14IOAudio2Device20setMultiControlValueEPjS0_yPy", 184, 0x3082188),
    ("__ZN14IOAudio2Device20moveBlockControlDataEjjj", 185, 0x3082198),
    ("__ZN14IOAudio2Device19requestConfigChangeEjjyy", 186, 0x30821a8),
    ("__ZN14IOAudio2Device18handleConfigChangeEP20IOAudio2Notificationy", 187, 0x30822cc),
    ("__ZN14IOAudio2Device12_ioa2Slot5e0EPvy", 188, 0x30823b8),
    ("__ZN14IOAudio2Device25requestStreamFormatChangeEjP14IOAudio2Formaty", 189, 0x30823c8),
    ("__ZN14IOAudio2Device15setStreamActiveEjj", 190, 0x30823d8),
    ("__ZN14IOAudio2Device12exchangeDataEjjj", 191, 0x30823e4),
    ("__ZN14IOAudio2Device20setClientDescriptionEyx", 192, 0x30823f4),
    ("__ZN14IOAudio2Device20getIOBufferForStreamEjPjPP18IOMemoryDescriptor", 193, 0x3082400),
    ("__ZN14IOAudio2Device20getDataExchangeBlockEjPjPP18IOMemoryDescriptor", 194, 0x3082410),
    ("__ZN14IOAudio2Device21getBlockControlBufferEjPjPP18IOMemoryDescriptor", 195, 0x3082420),
    ("__ZN14IOAudio2Device19performConfigChangeEP20IOAudio2Notification", 196, 0x3082430),
)


def require(ok, reason):
    if not ok:
        raise ValueError("sheng IOAudio2 J820AP: " + reason)


def emit(source, output):
    """Keep the shared driver unmodified. Emit a private, board-specific assembly file."""
    raw = Path(source).read_bytes()
    require(sha256(raw).hexdigest() == TEMPLATE, "unreviewed upstream binding template")
    prefix, sep, body = raw.decode("utf-8").partition("\n.text\n")
    upstream = [line.split()[1].rstrip(",") for line in body.splitlines() if line.startswith("IOA2_THUNK ")]
    require(sep and upstream == [name for name, _, _ in BINDINGS], "upstream symbol list changed")
    lines = [prefix, ".text", "// J820AP 24A446. Values include the collection relocation only."]
    for name, _, offset in BINDINGS:
        words = [f"0x{((OUTPUT + offset) >> bit) & 65535:04x}" for bit in range(0, 64, 16)]
        lines.append("IOA2_THUNK " + name + ", " + ", ".join(words))
    Path(output).write_text("\n".join(lines) + "\n", encoding="utf-8")


def family(image, Image, chains):
    require(OWNER in image.entries, "missing IOAudio2Family")
    ext = Image(image.data, image.entries[OWNER][1])
    starts = set(ext.function_starts())
    vt = image.base + VT
    section = ext.section(vt)
    require(section and section["name"] == "__const" and section["segment"] == "__DATA_CONST"
            and vt + COUNT * 8 <= section["va"] + section["size"], "vtable outside audio constants")
    slots = [chains.get(vt + index * 8) for index in range(COUNT)]
    require(all(item and item[1:3] == (1, 0) and item[4] == 1 for item in slots),
            "missing or unexpected slot attributes")
    slot_types = struct.pack("<197H", *(item[3] for item in slots))
    require(sha256(slot_types).hexdigest() == SLOT_TYPES, "virtual method signature drift")
    for name, slot, offset in BINDINGS:
        target = image.base + offset
        sec = ext.section(target)
        require(target in starts and sec and sec["segment"] == "__TEXT_EXEC" and sec["name"] == "__text",
                name + " is not a function entry in IOAudio2Family")
        if slot is None:
            size, digest = SPECIAL[offset]
            require(sha256(image.read(target, size)).hexdigest() == digest, name + " definition changed")
        else:
            require(slots[slot][0] == target, name + " virtual method target changed")
    return slots


def check_donor(image, Image):
    require(image.base == DONOR, "wrong original collection base")
    family(image, Image, image.fixups())


def decode(code, site, slide):
    """Check the linked thunk, including the slide load and the complete target."""
    bti, page, load, *moves, add, branch = struct.unpack("<9I", code)
    require((bti, add, branch) == (0xd503245f, 0x8b110210, 0xd61f0200), "unexpected thunk")
    require(page & 0x9f00001f == 0x90000010 and load & 0xffc003ff == 0xf9400210, "bad slide load")
    imm = ((page >> 29) & 3) | (((page >> 5) & 0x7ffff) << 2)
    pages = (imm ^ 0x100000) - 0x100000
    require((site + 4 & ~4095) + pages * 4096 + ((load >> 10) & 4095) * 8 == slide,
            "thunk does not load vm_kernel_slide")
    require([word & 0xffe0001f for word in moves] == [0xd2800011, 0xf2a00011, 0xf2c00011, 0xf2e00011],
            "unexpected target load")
    return sum(((word >> 5) & 65535) << (16 * i) for i, word in enumerate(moves))


def check_image(image, Image):
    require(image.base == OUTPUT, "wrong output collection base")
    chains = image.fixups()
    slots = family(image, Image, chains)
    native = Image(image.data, image.entries["com.apple.kernel"][1])
    wanted = {name for name, _, _ in BINDINGS} | {"_vm_kernel_slide", "__ZTV16NativeIOA2Device"}
    addresses = {}
    for address, names in native.symbols().items():
        for name in names:
            if name in wanted:
                require(name not in addresses, "ambiguous symbol " + name)
                addresses[name] = address
    require(addresses.keys() == wanted, "missing native audio symbols")
    for name, _, offset in BINDINGS:
        site = addresses[name]
        target = decode(image.read(site, 36), site, addresses["_vm_kernel_slide"])
        require(target == image.base + offset, f"{name} targets {target:#x} instead of {image.base+offset:#x}")
    table = addresses["__ZTV16NativeIOA2Device"] + 16
    for index, item in enumerate(slots):
        member = chains.get(table + index * 8)
        require(member and member[1:] == item[1:], f"native virtual method {index} has incompatible attributes")
    return dict(profile="J820AP-24A446", methods=len(slots), thunks=len(BINDINGS),
                targets=len({offset for _, _, offset in BINDINGS}))
