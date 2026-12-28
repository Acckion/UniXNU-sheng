#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Repeat a sheng 24A446 prelink without reusing any candidate or mapping."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile


def require(value, message):
    if not value:
        raise SystemExit(message)


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def verify_hid(image, image_type, mapping):
    """Check the shipped GOT destination, not only the matcher's requested identity."""
    symbol = "_kext_assertions_enable"
    link = mapping["data"].get("0xfffffe000b8b3ce8", {})
    require(link.get("how") == "reviewed" and link.get("name") == symbol,
            "J820AP IOHID flag binding drift")
    k = image_type(image.data, image.entries["com.apple.kernel"][1])
    values = [a for a, names in k.symbols().items() if symbol in names]
    require(len(values) == 1, "ambiguous IOHID flag symbol")
    hid = image_type(image.data, image.entries["com.apple.iokit.IOHIDFamily"][1])
    site = image.base + 0x13546a8  # J820AP 24A446 donor IOHIDFamily __got 0xfffffe00083586a8
    section = hid.section(site)
    require(section and section["segment"] == "__DATA_CONST" and section["name"] == "__got"
            and image.fixups().get(site, (None,))[0] == values[0], "IOHID GOT does not point to its symbol")
    return 1


def verify_bindings(image, image_type, mapping):
    from sheng_panic_hook import check_image
    return verify_hid(image, image_type, mapping) + check_image(image, image_type, mapping)


SCAN_SLOTS = ("12on_scan_doneEi", "15on_connect_doneEi", "12on_link_lostEi", "5on_rxEPKhm",
              "8flush_rxEv", "12on_rx_packetEPvmPFiS0_mS0_mE", "14on_link_updateEPK14nw_wifi_status",
              "15on_rx_packet_exEPvmPFiS0_mS0_mEj")


def verify_station(kernel, links):
    """Check the linked sheng arm64e event table, including its unused ninth slot."""
    names = kernel.symbols()
    prefix = "__ZN12_GLOBAL__N_1"
    # Two translation units use gEvents. Only the board table is a constant.
    tables = [va for va, labels in names.items() if prefix + "7gEventsE" in labels
              and (kernel.section(va) or {}).get("name") == "__const"]
    require(len(tables) == 1, "missing or ambiguous sheng station table")
    table, = tables
    for i, callback in enumerate(SCAN_SLOTS):
        dest = links.get(table + 8 * i)
        require(dest and prefix + callback in names.get(dest[0], ())
                and (kernel.section(dest[0]) or {}).get("name") == "__text",
                "unexpected sheng station callback in slot " + str(i))
    last = table + 8 * len(SCAN_SLOTS)
    require(last not in links and kernel.read(last, 8) == bytes(8), "duplicate station cache notification")
    for marker in ("_nwk_nw_cfg80211_scan_cache_updated", prefix + "16tabletAirRequestE"):
        require(sum(marker in labels for labels in names.values()) == 1, "missing scan transport or pending state")
    return dict(scan_result="int", callbacks=len(SCAN_SLOTS), cache_notification=False)


def strict_profile(record):
    from sheng_panic_hook import check_profile
    check_profile(record)


def verify(ctx, kernel, directory):
    sys.path.insert(0, str(ctx.device / "scripts/sheng-prelink"))
    first = ctx.work / "kernel"
    a = load(first / "kernel.json")
    policy = load(ctx.device / "scripts/sheng-prelink/24A446-limits.json")
    require(a["inputs"]["kernelcache_sha256"] == policy["kernelcache_sha256"], "Wrong iPadOS build")
    require(a["page_size"] == 16384, "Expected a 16 KiB build")
    abi = sha(ctx.tree / "drivers/Adreno740/NativeAdrenoABI.h")
    require(a["adreno_abi_sha256"] == abi, "Adreno ABI drift")
    kernel.check_prelink_regressions(a, policy)
    strict_profile(a)
    require(not any(directory.iterdir()), "Prelink test must start in an empty directory")
    old_tree = ctx.tree
    ctx.work, ctx.tree, ctx.logs = directory, old_tree, directory / "logs"
    ctx.logs.mkdir()
    kernel.prelink(ctx, abi)
    second = directory / "kernel"
    b = load(second / "kernel.json")
    strict_profile(b)
    for attr in ("adreno_abi_sha256", "inputs", "candidate_sha256", "candidate_bytes", "reference_sha256",
                 "stubbed", "missing", "matcher_signature", "closure", "statistics", "page_size",
                 "mapping_complete", "loadable", "runtime_qualified"):
        require(a[attr] == b[attr], "Different prelink result for " + attr)
    for name in ("kernel.macho", "kernel.map.json"):
        require(sha(first / name) == sha(second / name), name + " depends on a cached map")
    require(sha(first / "kernel.macho") == a["candidate_sha256"], "Candidate has changed")
    symbols = load(ctx.device / "scripts/sheng-prelink/fileset-24A446-sheng-symbols.json")["functions"]
    compiled = load(second / "kernel.map.json")
    mapping = compiled["functions"]
    require(len(symbols) == 13 and all(mapping[item["original"]]["name"] == item["native_symbol"]
                                        for item in symbols), "J820AP binding drift")
    counts = {key: sum(sum(refs.values()) for refs in a[key].values()) for key in ("missing", "stubbed")}
    sys.path.insert(0, str(old_tree / "kits/XnuPrelink"))
    from kc_image import Image
    from sheng_j820_layout import inspect
    image = Image((first / "kernel.macho").read_bytes())
    layout = inspect(image, a["statistics"], Image)
    reviewed_data = verify_bindings(image, Image, compiled)
    station = verify_station(Image(image.data, image.entries["com.apple.kernel"][1]), image.fixups())
    return dict(independent_prelink=True, station=station, layout=layout, candidate_sha256=a["candidate_sha256"],
                candidate_bytes=a["candidate_bytes"], map_sha256=sha(first / "kernel.map.json"),
                adreno_abi_sha256=abi, page_size=a["page_size"], reviewed_symbols=len(symbols), reviewed_data=reviewed_data,
                closure_count=len(a["closure"]), mapping_complete=a["mapping_complete"],
                runtime_qualified=a["runtime_qualified"], loadable=a["loadable"], **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("unixnu", "device", "kernelcache", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.unixnu.resolve(strict=True) / "scripts"))
    from unixnu import cli, kernel
    from unixnu.config import Context
    ctx = Context(cli.parser().parse_args(["build", "prelink", "-D", str(args.device.resolve(strict=True)),
                                           "--os", "ipados-27", "--kernelcache", str(args.kernelcache.resolve(strict=True)),
                                           "--gpu-backend", "native"]))
    with tempfile.TemporaryDirectory(prefix="prelink-24A446-") as directory:
        result = verify(ctx, kernel, Path(directory))
    with args.out.open("x") as output:
        print(json.dumps(result, indent=2), file=output)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
