# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the SoftwareAES IOService to J820AP. Keep the OS cryptographic implementation unchanged."""
from hashlib import sha256
from pathlib import Path
import struct

OWNER = "com.apple.iokit.IOCryptoAcceleratorFamily"
DONOR = 0xfffffe0007004000
LINKED = 0xfffffff007004000
CACHE = "38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a"
TABLE = 0x130e678
COUNT = 181
TYPES = "41e7d3a52493c99633bb716a0d50f171e5e1ac724031127e462c1bef6b123877"
PROVIDER = "e05761b7c7a5077f695a108b522cc5b4b77ffc65be7c1ddf731fa37168499f22"
HEADER = "2b3f65a6244a20b23429725d16cdff87e36331602b893e863ebc44578a74dcf7"
# Method names follow the fuxi 5449614 slot roles. All targets are tablet
# function starts. No V57AP address is used in the build.
METHODS = {
    86: ("__ZN16IOAESAccelerator5startEP9IOService", 0x30a4360),
    111: ("__ZNK16IOAESAccelerator11getWorkLoopEv", 0x30a4bf8),
    117: ("__ZN16IOAESAccelerator20callPlatformFunctionEPK8OSSymbolbPvS3_S3_S3_", 0x30a4ad8),
    168: ("__ZN16IOAESAccelerator16getAlgorithmNameEv", 0x30a4350),
    169: ("__ZN16IOAESAccelerator10performAESEPvS0_P4taskyP7IOAESIV14IOAESOperationP12IOAESKeyDataPFvS0_iES0_", 0x30a4c30),
    170: ("__ZN16IOAESAccelerator10performAESEP18IOMemoryDescriptorS1_yP7IOAESIV14IOAESOperationP12IOAESKeyDatayyPFvPviES7_", 0x30a7084),
    171: ("__ZN16IOAESAccelerator14isKeySupportedEj", 0x30a5138),
    172: ("__ZN16IOAESAccelerator19getSupportedOptionsEv", 0x30a5144),
    173: ("__ZN16IOAESAccelerator17performAESQuantumEP23IOAESAcceleratorCommand", 0x30a50f4),
    174: ("__ZN16IOAESAccelerator18completeAESQuantumEP23IOAESAcceleratorCommand", 0x30a4ff8),
    175: ("__ZN16IOAESAccelerator19performImmediateAESEP23IOAESAcceleratorCommand", 0x30a5120),
    176: ("__ZN16IOAESAccelerator18disableHardwareKeyEj", 0x30a5130),
    177: ("__ZN16IOAESAccelerator17createSpecialKeysEv", 0x30a55fc),
    178: ("__ZN16IOAESAccelerator12_queueLockedEP23IOAESAcceleratorCommand", 0x30a515c),
    179: ("__ZN16IOAESAccelerator13_startCommandEv", 0x30a5314),
    180: ("__ZN16IOAESAccelerator12_completeAESEP23IOAESAcceleratorCommand", 0x30a53f0),
}
BASE_CALLS = {
    "__ZN16IOAESAcceleratorC2EPK11OSMetaClass": 0x30a3e14,
    "__ZN16IOAESAcceleratorD2Ev": 0x30a3e84,
}
DATA = {
    "__ZTV16IOAESAccelerator": TABLE - 16,
    "__ZN16IOAESAccelerator10gMetaClassE": 0x4b39df0,
    "__ZN19IOCryptoAccelerator10gMetaClassE": 0x4b39e78,
}


def require(condition, message):
    if not condition:
        raise ValueError("J820AP SoftwareAES: " + message)


def check_sources(provider, header):
    for path, expected in ((provider, PROVIDER), (header, HEADER)):
        require(sha256(Path(path).read_bytes()).hexdigest() == expected, "unexpected " + Path(path).name)


def family(image, Image, fixups):
    require(OWNER in image.entries, "missing family")
    ext = Image(image.data, image.entries[OWNER][1])
    table = image.base + TABLE
    section = ext.section(table)
    require(section and section["segment"] == "__DATA_CONST" and section["name"] == "__const"
            and table + COUNT*8 <= section["va"] + section["size"], "invalid table")
    slots = [fixups.get(table + 8*i) for i in range(COUNT)]
    require(all(x and x[1:3] == (1, 0) and x[4] == 1 for x in slots), "method attributes")
    digest = sha256(struct.pack("<181H", *(x[3] for x in slots))).hexdigest()
    require(digest == TYPES, "wrong class layout")
    starts = set(ext.function_starts())
    for name, offset in [*BASE_CALLS.items(), *METHODS.values()]:
        target = image.base + offset
        sec = ext.section(target)
        require(target in starts and sec and sec["name"] == "__text" and sec["segment"] == "__TEXT_EXEC",
                "not a family entry " + name)
    for i, (name, offset) in METHODS.items():
        require(slots[i][0] == image.base + offset, "changed method " + name)
    for name, offset in DATA.items():
        sec = ext.section(image.base + offset)
        require(sec and sec["name"] == ("__const" if name.startswith("__ZTV") else "__common"),
                "invalid class data " + name)
    return slots


def check_donor(image, Image):
    require(image.base == DONOR and sha256(image.data).hexdigest() == CACHE, "wrong 24A446 collection")
    return family(image, Image, image.fixups())


def fixture(path, Image, pure):
    slots = check_donor(Image(path.read_bytes()), Image)
    names = {**DATA, **BASE_CALLS, **dict(METHODS.values())}
    return dict(kernelcache_sha256=CACHE, collection_slide=hex(LINKED - DONOR),
                vtable=hex(DONOR + TABLE), instance_size="0x120", base_slots=168,
                pure_target=hex(pure), slots=[[hex(x[0]), hex(x[3])] for x in slots],
                bindings={name: hex(DONOR + offset) for name, offset in names.items()})


def check_parent(image, symbols):
    # The prelinker resolves this class pointer in the native constant section.
    # This is a data reference. A valid instruction thunk does not verify it.
    name = "__ZN9NativeAES10superClassE"
    require(name in symbols, "missing provider superclass")
    parent, = struct.unpack("<Q", image.read(symbols[name], 8))
    require(parent == image.base + DATA["__ZN16IOAESAccelerator10gMetaClassE"],
            "provider superclass does not match the tablet")


def check_imports(names, symbols):
    expected = set(BASE_CALLS) | {METHODS[i][0] for i in range(173, 181)}
    require(set(names).intersection(symbols) == expected, "unexpected provider imports")


def check_image(image, Image):
    require(image.base == LINKED, "unexpected kernel base")
    fixups = image.fixups()
    slots = family(image, Image, fixups)
    native = Image(image.data, image.entries["com.apple.kernel"][1])
    names = {**BASE_CALLS, **dict(METHODS.values())}
    symbols = {name: va for va, group in native.symbols().items() for name in group}
    required = set(BASE_CALLS) | {"_sheng_software_aes_probe", "_sheng_software_aes_state",
                                  "_native_aes_kat_status", "_native_aes_registered", "__ZTV9NativeAES"}
    require(required <= symbols.keys(), "missing " + str(sorted(required - symbols.keys())))
    check_parent(image, symbols)
    check_imports(names, symbols)
    vt = symbols["__ZTV9NativeAES"] + 16
    for i, slot in enumerate(slots):
        actual = fixups.get(vt + 8*i)
        require(actual and actual[1:] == slot[1:], "provider method attributes " + str(i))
    calls = 0
    for name, offset in names.items():
        if name not in symbols:
            continue
        site = symbols[name]
        hint, jump = struct.unpack("<II", image.read(site, 8))
        require(hint == 0xd503245f and jump >> 26 == 5, "invalid branch " + name)
        delta = ((jump & 0x3ffffff) ^ 0x2000000) - 0x2000000
        require(site + 4 + 4 * delta == image.base + offset, "wrong destination " + name)
        calls += 1
    require(calls == 10, "incomplete provider bindings")
    return dict(profile="J820AP-24A446", methods=len(slots), bindings=calls, software_keys_only=True)
