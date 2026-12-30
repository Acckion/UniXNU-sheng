#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the actual 24A446 runtime archive and its links to the original IPSW inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import sheng_addon
import sheng_store
from tablet_runtime import DISPLAY_ABI, ENDPOINT, digest, layout_version, temp_observer, type_observer, validate

HERE = Path(__file__).resolve().parent
PLUGIN = "addons/NativeAdrenoMetal.bundle"
WALL = {"wallpaper": (5, 4), "wallpaper-834": (5, 4),
        "wallpaper-floating": (16, 302), "wallpaper-floating-834": (16, 302)}
APPS = {PLUGIN + "/NativeAdrenoMetal", "wifi-bin/unixnu-wpa_supplicant",
        "bluetooth-bin/BlueTool", "bluetooth-bin/bluetoothd", "bluetooth-lib/QcaBTType0.dylib",
        "wifi-bin/sheng-selfcheck", "sheng-b1/libexec/backboardd", "sheng-b1/lib/" + DISPLAY_ABI}
OTHER = {PLUGIN + "/" + name for name in
         ("Info.plist", "_CodeSignature/CodeResources", "gpu-build.json", "air-cache.nmpack")} | {
    "addons/NativeAdrenoMetal.publish", "bluetooth-bin/QcaBluetooth.runtime",
    "etc/wifi/wpa_supplicant.conf", "xpc/launchd.plist", "xpc/launchd.plist.sig",
    "daemons/org.unixnu.sheng-selfcheck.plist", "daemons/org.unixnu.wifi.supplicant.plist"}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def check_shaders(data, expected):
    """Check both sorted pack index and every NMAC v13 / AIR C ABI v6 payload."""
    check(16 <= len(data) <= 256 << 20, "out of range AIR pack size")
    magic, count, flags = struct.unpack_from("<8sII", data)
    check(magic == b"NMAIRPK1" and not flags and 0 < count == expected <= 1 << 20,
          "wrong AIR header or metadata count")
    pos = 16 + count * 48
    check(pos < len(data), "invalid AIR table length")
    previous = b""
    for i in range(count):
        key, offset, size = struct.unpack_from("<32sQQ", data, 16 + i * 48)
        check(previous < key and pos == offset and 128 <= size <= min(64 << 20, len(data) - pos),
              "unsorted key, overlapping or invalid shader extent")
        item = data[pos:pos + size]
        prefix, version, abi, chip, payload, rev, ir = struct.unpack_from("<4s6I", item)
        check((prefix, version, abi, chip) == (b"NMAC", 13, 6, 0x43050A01)
              and payload == size - 128 and rev <= 1024 and 0 < ir <= payload
              and not any(item[56:64]) and item[64:96] == key, "stale or malformed A740 cache entry")
        check(hashlib.sha256(item[:96] + item[128:]).digest() == item[96:128],
              "AIR binary checksum mismatch")
        pos, previous = pos + size, key
    check(pos == len(data), "unclaimed AIR bytes")
    return count


def check_wall(entries):
    all_files, total = set(), 0
    for prefix, (count, references) in WALL.items():
        layout = {name.split("/", 1)[1]: raw for name, (_, raw) in entries.items()
                  if name.startswith(prefix + "/")}
        required = {"assetManifest.caml", "index.xml", "main.caml"}
        check(required <= set(layout) and len(layout) == count, "incomplete " + prefix)
        xml = layout["main.caml"].decode()
        ET.fromstring(xml)
        refs = re.findall(r'"(?:/)?([^"]+?\.png)"', xml)
        check(not re.search(r"\.hei[cf]\b", xml, re.I) and len(refs) == references and
              set(refs) == set(layout) - required, "missing assets in " + prefix)
        for name in set(refs):
            raw = layout[name]
            check(raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                  and raw.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")
                  and raw == entries[prefix.removesuffix("-834") + "/" + name][1],
                  "incomplete or inconsistent wallpaper asset")
        all_files.update(prefix + "/" + name for name in layout)
        total += len(refs)
    return all_files, total


def check_firmware(device, entries):
    names = set()
    for sub, prefix in (("wcn7850", "ath12k/WCN7850/hw2.0"), ("bluetooth", "qca")):
        manifest = load(device / "firmware" / sub / "manifest.json")
        for name, meta in manifest["files"].items():
            key = f"firmware/{prefix}/{name}"
            raw = entries[key][1]
            check(len(raw) == meta["bytes"] and sha(raw) == meta["sha256"], "wrong firmware " + key)
            names.add(key)
    vpu = "qcom/sm8550/sheng/vpu30_4v.mbn"
    record = vpu + "|" + sha(entries["firmware/" + vpu][1])
    check(record in (device / "proprietary-files.txt").read_text().splitlines(), "wrong sheng video firmware")
    names.add("firmware/" + vpu)
    check(len(names) == 7, "changed tablet firmware manifest")
    return names


def verify(directory, tree, ipsw, seed):
    request = load(directory / "request.json")
    validate(request)
    check(Path(request["tree"]).resolve() == tree, "different staged kernel tree")
    device = Path(request["device"]).resolve(strict=True)
    report = load(directory / "tablet-runtime.json")
    generated = {k: Path(v).resolve(strict=True) for k, v in load(directory / "generated.json").items()}
    addon, trust = generated["gpu_addon"], generated["trust_cache"]
    check(addon.parent == trust.parent == directory and generated["data_ramdisk"] == seed ==
          Path(request["data_ramdisk"]).resolve(), "foreign runtime input")
    check(seed.stat().st_size <= 256 << 20, "packed Data seed too large")
    packed = runpy.run_path(str(tree / "drivers/DarwinBoot/Test/packed_ramdisk.py"))
    size, extents = packed["regions"](seed.read_bytes())
    check(size == 215 << 30 and extents and extents[0][0] == 0 and
          bytes(extents[0][1][32:36]) == b"NXSB", "expected existing 215 GiB sheng APFS seed")
    check(addon.stat().st_size <= 192 << 20, "invalid runtime archive size")
    raw = addon.read_bytes()
    entries = sheng_addon.read(raw)
    apps, other = APPS.copy(), OTHER.copy()
    store = sheng_store.selected(request)
    component = report.get("apple_auth_store")
    check(store == (component is not None), "missing or unexpected Store receipt")
    if store:
        check(component.get("profile") == sheng_store.PROFILE and
              component.get("source") == sheng_store.SOURCE and
              component.get("fuxi") == sheng_store.FUXI and
              component.get("label") == sheng_store.LABEL and
              component.get("consumer") == sheng_store.CONFIG["ProgramArguments"][0] and
              component.get("library") == sheng_store.INSTALL and
              component.get("authorization_provider") == "system" and
              report.get("jobs", []).count(sheng_store.CACHE_PATH) == 1,
              "unexpected Store provider")
        apps.update((sheng_store.EXE, sheng_store.DYLIB))
        other.add(sheng_store.JOB)
    sheng_store.check_entries(entries, component)
    walls, references = check_wall(entries)
    firmware = check_firmware(device, entries)
    check(set(entries) == apps | other | walls | firmware, "unexpected file inventory")
    check({name for name, (mode, _) in entries.items() if mode == 0o755} == apps,
          "unexpected executable mode")
    check({name for name, (_, data) in entries.items() if data[:4] in
           (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")} == apps, "unlisted executable")
    check(sha(entries["sheng-b1/libexec/backboardd"][1]) == ENDPOINT and
          sha(entries["sheng-b1/lib/" + DISPLAY_ABI][1]) == report["display"]["adapter_sha256"] and
          sha(entries["wifi-bin/sheng-selfcheck"][1]) == report["selfcheck_sha256"], "wrong B1 or diagnostic")
    check(b"-earlyu32v1-relshuf1-poster2" in entries[PLUGIN + "/NativeAdrenoMetal"][1],
          "unchanged AIR cache namespace")
    info = json.loads(entries[PLUGIN + "/gpu-build.json"][1])
    expected = [device / "patches/tablet-gpu" / name for name in
                ("sheng-functions.patch", "sheng-air.patch", "air-empty-blocks.patch")]
    expected.append(device / "scripts/tablet-graphics/native-metal-msl.patch")
    expected.extend(device / "patches/tablet-gpu" / name for name in
                    ("optional-a740-single-tile.patch", "a740-private-sampling.patch"))
    expected.extend([device / "scripts/tablet-graphics/ShengRetireScratch.h",
                     device / "patches/tablet-gpu/a740-retire-scratch.patch",
                     device / "patches/tablet-gpu/fuxi-first-slot.patch",
                     device / "patches/tablet-gpu/sheng-pass-index.patch",
                     device / "scripts/tablet-graphics/ShengFetchRegions.h",
                     device / "patches/tablet-gpu/sheng-compositor-coverage.patch",
                     device / "scripts/tablet-graphics/ShengAirCache.h",
                     device / "patches/tablet-gpu/fuxi-air-cache.patch",
                     device / "scripts/tablet-graphics/ShengPassStats.h",
                     device / "patches/tablet-gpu/sheng-viewport.patch",
                     device / "patches/tablet-gpu/sheng-state.patch",
                     device / "patches/tablet-gpu/a740-overlap-1a15702.patch",
                     device / "patches/tablet-gpu/sheng-compose.patch"])
    driver = entries[PLUGIN + "/NativeAdrenoMetal"][1]
    ui_probe = "sheng-ui-geometry.patch" in report["graphics"]["patches"]
    import sheng_refresh as refresh
    textures = "sheng-rotation-g3.patch" in report["graphics"]["patches"]
    check(not textures or ui_probe, "the texture observer requires the UI variant")
    if ui_probe:
        expected.append(device / "patches/tablet-gpu/sheng-ui-geometry.patch")
    if textures:
        expected.append(device / "patches/tablet-gpu/sheng-rotation-g3.patch")
    interaction = "sheng-fs-uv-paired.patch" in report["graphics"]["patches"]
    if interaction:
        check(textures, "R26 needs texture observation")
        expected.extend(device / "patches/tablet-gpu" / p for p in (
            "sheng-fs-uv-paired.patch", "a740-barriers.patch", "sheng-retained-scissor.patch",
            "sheng-paired-clone.patch"))
    portrait = "sheng-fs-uv-r26emit.patch" in report["graphics"]["patches"]
    if portrait:
        check(interaction, "R26D needs R26")
        expected.extend(device / "patches/tablet-gpu" / ("sheng-fs-uv-r26" + stage + ".patch")
                        for stage in ("mix", "query", "rim", "fixed", "emit"))
    for marker in (b"nmv2-sheng-fsmix-v1 ", b"nmv2-sheng-fsemit-v1 ", b"nmv2-sheng-rotcost-v1 ",
                   b"__nm_r26_no_", b"fixed_frag_lph_cph", b"simple_rim_lph"):
        check((marker in driver) == portrait, "mismatched R26D sampler")
    edge = "sheng-fs-uv-r26edge.patch" in report["graphics"]["patches"]
    if edge:
        check(portrait, "R26E needs R26D")
        expected.append(device / "patches/tablet-gpu/sheng-fs-uv-r26edge.patch")
    for marker in (b"nmv2-sheng-fsedge-v1 ", b"nmv2-sheng-fsdrop-v1 "):
        check((marker in driver) == edge, "mismatched R26E sampler")
    for marker in (b"nmv2-sheng-fsuv-v2 ", b"build-tag=dual-c26", b"build-tag=dual-b26", b"build-tag=dual-r26", b"__nm_r26_uv_"):
        check((marker in driver) == interaction, "mismatched R26 paired sampler")
    for marker in refresh.ROTATION_MARKERS:
        check(driver.count(marker) == int(textures), "mismatched texture observer")
    for marker in (b"nmv2-sheng-screen-v1 ", b"nmv2-sheng-blur-v1 ", b"CA_DISABLE_BACKDROP_COMPUTE",
                   b"build-tag=dual-b25"):
        check(driver.count(marker) == int(ui_probe), "mismatched graphics diagnostics")
    for marker in (b"nmv2-sheng-size-v1 ", b"nmv2-sheng-rt-v1 ", b"NATIVE_METAL_DISABLE_SHENG_VP",
                   b"nmv2-sheng-state-v1 ", b"nmv2-sheng-encode-v1 ", b"NATIVE_METAL_DISABLE_SHENG_STATE",
                   b"nmv2-sheng-compose-v1 ", b"NATIVE_METAL_DISABLE_SHENG_COMPOSE",
                   b"NATIVE_METAL_SHENG_TILE_TRIAL"):
        check(marker in driver, "compositor statistics or viewport switch missing")
    check(report["graphics"] == {"original": info["driver_rev"],
                                 "patches": {p.name: digest(p) for p in expected}},
          "NativeMetal sources changed since packaging")
    version = layout_version(entries["wifi-bin/sheng-selfcheck"][1])
    check(report.get("service_layout", 1) == version, "selfcheck receipt mismatch")
    probe = temp_observer(entries["wifi-bin/sheng-selfcheck"][1])
    check(report.get("temp_observer", False) is probe, "temporary observer receipt mismatch")
    types = type_observer(entries["wifi-bin/sheng-selfcheck"][1])
    check(report.get("type_observer", False) is types, "account type receipt mismatch")
    check(info["build_mode"] == "release" and info["mesa_compiler_commit"] ==
          "85fda3b36405bcaea8bffc64aa4f2651dc90770d", "unreviewed shader compiler")
    count = check_shaders(entries[PLUGIN + "/air-cache.nmpack"][1], info["air_cache_entries"])
    modules = runpy.run_path(str(HERE / "build-mounted-runtime.py"))["MODULES"]
    sources = []
    for filename, checksum in modules.values():
        original = ipsw / filename
        check(digest(original) == checksum, "modified IPSW module")
        sources.append(original)
    core = runpy.run_path(str(tree / "scripts/build-boot-runtime.py"))
    with tempfile.TemporaryDirectory(prefix="verify-tablet-") as scratch:
        work = Path(scratch)
        # Give the core checker the exact bytes just parsed, never a second read of an input path.
        copy = work / "input"
        copy.write_bytes(raw)
        extracted = work / "files"
        hashes = core["addon_hashes"](copy, extracted)
        if store:
            for name in (sheng_store.EXE, sheng_store.DYLIB):
                file = extracted / name
                digest_value, cdhash = sheng_store.inspect(file, name == sheng_store.DYLIB)
                check(component["files"][sheng_store.FILES[name]] == digest_value and
                      component["cdhashes"][file.name] == cdhash, "Store signature receipt mismatch")
        check(len(hashes) == len(apps) + 1, "non-unique or missing signed executable or job cache")
        subprocess.run(["codesign", "--verify", "--strict", extracted / PLUGIN], check=True)
        runpy.run_path(str(HERE / "check-tablet-gpu.py"))["check_bundle"](extracted / PLUGIN, False)
        original = work / "original"
        combined = work / "verified"
        subprocess.run([sys.executable, tree / "scripts/bundle-ipsw-trust.py", original, *sources], check=True)
        subprocess.run([sys.executable, tree / "scripts/trust-append-module.py", original, combined, *hashes],
                       check=True)
        check(combined.read_bytes() == trust.read_bytes(), "unexpected, missing or stale trust entry")
    return dict(build="24A446", files=len(entries), verified_executables=len(apps),
                apple_auth_store=component,
                exact_apple_modules=len(sources), matching_owner_entries=len(hashes),
                firmware_files=len(firmware), driver=info["driver_rev"], cache_entries=count,
                wallpaper_files=len(walls), wallpaper_references=references,
                seed_bytes=size, seed_sha256=digest(seed), addon_sha256=sha(raw),
                service_layout=version, temp_observer=probe, type_observer=types,
                trust_sha256=digest(trust), device_verified=False, **({"ui_probe": True} if ui_probe else {}),
                **({"texture_probe": True} if textures else {}),
                **({"interaction_probe": True} if interaction else {}),
                **({"portrait_probe": True} if portrait else {}),
                **({"edge_probe": True} if edge else {}))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "tree", "ipsw-cache", "seed", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    result = verify(*(path.resolve(strict=True) for path in
                      (args.runtime, args.tree, args.ipsw_cache, args.seed)))
    with args.out.open("x") as output:
        print(json.dumps(result, indent=2), file=output)
    print(f"Verified {result['files']} files, {result['verified_executables']} signed programs, "
          f"{result['cache_entries']} A740 shaders and {result['wallpaper_references']} wallpaper references.")


if __name__ == "__main__":
    main()
