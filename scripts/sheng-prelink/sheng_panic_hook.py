# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the J820AP watchdog import against the matching release and development XNU."""
import hashlib
import json
from pathlib import Path

OWNER = "com.apple.driver.AppleARMWatchdogTimer"
TRACE = "com.apple.driver.AppleProcessorTrace"
ORIGINAL = "0xfffffe00070446a8"
HOOK = "_PE_arm_debug_panic_hook"
FUNCTION = "_PE_arm_panic_hook"
SITES = {OWNER: 0xf833f0, TRACE: 0x117e0a8}
# The reference was built for RELEASE. Compare a unique read-only region
# spanning the pointer, not just the value of a zero-initialized export.
ANCHOR = "40fa73c8c30e3c1ebe89ca5eabc8e62ce0f21e986856aebc3af6972ca400cd57"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_profile(record):
    # The pinned emitter uses --allow-missing to route the existing six
    # function sites to the diagnostic stub. Do not accept any missing data
    # or any additional sites, even if totals would still be within budget.
    limits = json.loads(Path(__file__).with_name("24A446-limits.json").read_text())
    require(record["inputs"]["kernelcache_sha256"] == limits["kernelcache_sha256"]
            and record["mapping_complete"] is True and record["missing"] == {}
            and not record["statistics"].get("closure_pointers_unmapped", 0),
            "incomplete J820AP prelink")
    require(OWNER in record["closure"] and TRACE not in record["closure"], "wrong hook clients")
    require(record["allow_missing"] is True and record["stub_symbol"] == "_unixnu_fileset_unmapped",
            "unexpected prelink diagnostic mode")
    slide = int(record["collection_slide"], 16)
    for owner, entries in record["stubbed"].items():
        allowed = limits["stubbed"].get(owner, {})
        for address, count in entries.items():
            target = hex((int(address, 16) - slide) % (1 << 64))
            require(type(count) is int and 0 < count <= allowed.get(target, 0)
                    and hex(int(address, 16)) == address and 0 <= int(address, 16) < 1 << 64,
                    "unexpected J820AP function stub")


def symbol(symbols, name):
    values = [address for address, names in symbols.items() if name in names]
    require(len(values) == 1, "missing or ambiguous " + name)
    return values[0]


def section(image, addr, segment, name, count=8):
    s = image.section(addr) or {}
    require(s.get("segment") == segment and s.get("name") == name
            and s["va"] <= addr and addr + count <= s["va"] + s["size"],
            "unexpected section for " + hex(addr))
    return s


def release_window(image, address):
    s = section(image, address - 128, "__TEXT", "__const", 192)
    window = image.read(address - 128, 192)
    require(len(window) == 192 and window[128:136] == bytes(8)
            and hashlib.sha256(window).hexdigest() == ANCHOR,
            "J820AP panic hook reference context changed")
    require(image.read(s["va"], s["size"]).count(window) == 1, "ambiguous release data window")
    return window


def check_reference(cache, ref, image_type):
    original = int(ORIGINAL, 16)
    kernel = image_type(cache.data, cache.entries["com.apple.kernel"][1])
    names = ref.symbols()
    address = symbol(names, HOOK)
    require(symbol(names, "_empty_label") == address + 8
            and symbol(names, "___kernelVersionString") == address + 40,
            "unexpected release export order")
    require(release_window(kernel, original) == release_window(ref, address),
            "source and reference context differ")
    fixups = cache.fixups()
    require(original not in fixups and address not in ref.fixups(),
            "release hook is no longer an empty constant")
    sites = {site for site, entry in fixups.items() if entry[0] == original}
    require(sites == {cache.base + delta for delta in SITES.values()}, "unexpected hook clients")
    for identifier, delta in SITES.items():
        client = image_type(cache.data, cache.entries[identifier][1])
        section(client, cache.base + delta, "__DATA_CONST", "__got")


def check_native(image, fixups):
    names = image.symbols()
    variable, function = symbol(names, HOOK), symbol(names, FUNCTION)
    section(image, variable, "__DATA", "__data")
    section(image, function, "__TEXT_EXEC", "__text", 4)
    require(fixups.get(variable, (None,))[0] == function,
            "expected development XNU panic hook initializer")
    return variable


def check_image(image, image_type, mapping, source=None):
    record = mapping["data"].get(ORIGINAL, {})
    require(record.get("name") == HOOK and record.get("how") == "reviewed", "wrong hook identity")
    kernel = image_type(image.data, image.entries["com.apple.kernel"][1])
    chains = image.fixups()
    variable = check_native(kernel, chains)
    if source is not None:
        native = check_native(source, source.fixups())
        require(record.get("native") == hex(native)
                and native - source.section(native)["va"] == variable - kernel.section(variable)["va"],
                "panic hook offset changed across relocation")
    # Only the watchdog is selected. Do not add the processor trace driver.
    site = image.base + SITES[OWNER]
    watchdog = image_type(image.data, image.entries[OWNER][1])
    section(watchdog, site, "__DATA_CONST", "__got")
    require(chains.get(site, (None,))[0] == variable,
            "watchdog must import the address of the variable, not its callback")
    require(TRACE not in image.entries and image.base + SITES[TRACE] not in chains,
            "unexpected processor trace client")
    return 1
