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
from sheng_graphics import Profile
from sheng_graphics.recipe import verify_receipt
from sheng.brightness import b1
from tablet_runtime import digest, layout_version, temp_observer, type_observer, validate

HERE = Path(__file__).resolve().parent
PLUGIN = "addons/NativeAdrenoMetal.bundle"
WALL = {"wallpaper": (5, 4), "wallpaper-834": (5, 4),
        "wallpaper-floating": (16, 302), "wallpaper-floating-834": (16, 302)}
APPS = {PLUGIN + "/NativeAdrenoMetal", "wifi-bin/unixnu-wpa_supplicant",
        "bluetooth-bin/BlueTool", "bluetooth-bin/bluetoothd", "bluetooth-lib/QcaBTType0.dylib",
        "wifi-bin/sheng-selfcheck"} | b1.FILES
OTHER = {PLUGIN + "/" + name for name in
         ("Info.plist", "_CodeSignature/CodeResources", "gpu-build.json", "air-cache.nmpack")} | {
    "addons/NativeAdrenoMetal.publish", "bluetooth-bin/QcaBluetooth.runtime",
    "etc/wifi/wpa_supplicant.conf", "xpc/launchd.plist", "xpc/launchd.plist.sig",
    "daemons/org.unixnu.sheng-selfcheck.plist", "daemons/org.unixnu.wifi.supplicant.plist"}
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
AUTH_LIB = "lib/libunixnu_apple_auth_store.dylib"
AUTH_BIN = "bin/unixnu-anisetted"
AUTH_NACD = "bin/unixnu-nacd"
AUTH_SAPD = "bin/unixnu-sapd"
AUTH_ENGINES = {"bin/unixnu-fp-engines/libCoreFP.so", "bin/unixnu-fp-engines/libstoreapi.so",
                "bin/unixnu-fp-engines/AOSKit_x86_64.zlib"}
APPSYNC_REQUIRED = {
    "appsync/lib/UniXNUAppSync.dylib", "appsync/lib/libunixnu-ldid.dylib",
    "appsync/libexec/unixnu-appinst", "appsync/libexec/installd",
    "appsync/helper/Info.plist", "appsync/helper/com.apple.MobileInstallationHelperService",
    "appsync/helper/UniXNUAppSync.runtime",
    "appsync/coreservices/SpringBoard.app/Info.plist",
    "appsync/coreservices/SpringBoard.app/SpringBoard",
    "appsync/coreservices/SpringBoard.app/UniXNUAppSync.runtime",
}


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
    walls, references = check_wall(entries)
    firmware = check_firmware(device, entries)
    apps = set(APPS)
    other = set(OTHER)
    auth_enabled = bool(request.get("apple_auth_compat", True))
    appsync_enabled = bool(request.get("appsync"))
    auth_report = load(directory / "apple-auth-store.json") if auth_enabled else None
    appsync_report = load(directory / "appsync-service.json") if appsync_enabled else None
    check(auth_enabled == (auth_report is not None), "missing AppleAuthStore receipt")
    check(appsync_enabled == (appsync_report is not None), "missing AppSync receipt")
    if auth_enabled:
        apps |= {AUTH_LIB, AUTH_BIN}
        other |= {"daemons/org.unixnu.anisetted.plist"}
        binaries = auth_report.get("binaries", [])
        check("unixnu-anisetted" in binaries, "missing anisetted binary")
        if "unixnu-nacd" in binaries:
            apps.add(AUTH_NACD)
            other |= {"daemons/org.unixnu.nacd.plist"}
        if "unixnu-sapd" in binaries:
            apps.add(AUTH_SAPD)
            other |= AUTH_ENGINES | {"daemons/org.unixnu.sapd.plist"}
        compat = auth_report.get("compat", {})
        check(compat.get("built") is True and
              compat.get("target") == "arm64e-apple-ios27.0" and compat.get("pagesize") == 16384,
              "unexpected AppleAuthStore receipt")
        files = compat.get("files", {})
        check(set(files) == {"lib/libunixnu_apple_auth_store.dylib"} and
              sha(entries[AUTH_LIB][1]) == files["lib/libunixnu_apple_auth_store.dylib"],
              "AppleAuthStore library differs from its receipt")
        check(report.get("account_services") == "apple_auth_store", "unexpected account service receipt")
    else:
        check(report.get("account_services") == "stock", "unexpected account service receipt")
    system_execs = {}
    if appsync_enabled:
        check(appsync_report.get("target") == "ios27" and appsync_report.get("build") == "24A446"
              and appsync_report.get("scope") == "all-user-bundles"
              and appsync_report.get("dynamic_user_trust") is True
              and appsync_report.get("signature_repair") is True, "unexpected AppSync receipt")
        check(appsync_report.get("directories") ==
              {f"appsync/{name}": name for name in ("lib", "libexec", "helper", "coreservices")},
              "unexpected AppSync directories")
        for relative, meta in appsync_report.get("files", {}).items():
            key = "appsync/" + relative
            check(key in entries and sha(entries[key][1]) == meta["sha256"],
                  "AppSync signed file differs from its receipt: " + key)
            apps.add(key)
        system_execs = appsync_report.get("system_executables", {})
        for key, expected_digest in system_execs.items():
            check(key.startswith("appsync/") and key in entries and sha(entries[key][1]) == expected_digest,
                  "AppSync system executable differs from its receipt: " + key)
        check(APPSYNC_REQUIRED <= set(entries), "incomplete AppSync overlay")
        check(entries["appsync/helper/UniXNUAppSync.runtime"] == (0o644, b"24A446\n")
              and entries["appsync/coreservices/SpringBoard.app/UniXNUAppSync.runtime"]
              == (0o644, b"24A446\n"), "unexpected AppSync runtime markers")
        check(any(n.startswith("appsync/libexec/appsync-licenses/") for n in entries),
              "missing AppSync signer licenses")
        check(report.get("installer") == "appsync", "unexpected installer receipt")
    else:
        check(report.get("installer") == "stock", "unexpected installer receipt")
        check(not any(name.startswith("appsync/") for name in entries), "unexpected AppSync overlay")
    known = apps | other | walls | firmware | set(system_execs)
    extra = set(entries) - known
    check(all(name.startswith("appsync/") for name in extra), "unexpected service runtime file")
    check(all(name.startswith(("appsync/lib/", "appsync/libexec/", "appsync/helper/",
                               "appsync/coreservices/SpringBoard.app/"))
              for name in entries if name.startswith("appsync/")), "unexpected AppSync tree path")
    check(all(entries[name][0] == 0o755 for name in apps), "unexpected executable mode")
    check({name for name, (_, data) in entries.items() if data[:4] in MACHO}
          == apps | set(system_execs), "unlisted executable")
    check(b1.verify_overlay(entries) == report["display"], "B1 display receipt mismatch")
    check(sha(entries["wifi-bin/sheng-selfcheck"][1]) == report["selfcheck_sha256"], "wrong diagnostic")
    check(b"-earlyu32v1-relshuf1-poster2" in entries[PLUGIN + "/NativeAdrenoMetal"][1],
          "unchanged AIR cache namespace")
    info = json.loads(entries[PLUGIN + "/gpu-build.json"][1])
    from sheng.sheng_refresh import ROTATION_MARKERS
    profile = verify_receipt(device, report["graphics"], info["driver_rev"])
    driver = entries[PLUGIN + "/NativeAdrenoMetal"][1]
    ui_probe = profile >= Profile.UI
    textures = profile >= Profile.TEXTURES
    interaction = profile >= Profile.INTERACTION
    portrait = profile >= Profile.PORTRAIT
    edge = profile >= Profile.TRANSITIONS
    for marker in (b"nmv2-sheng-fsmix-v1 ", b"nmv2-sheng-fsemit-v1 ", b"nmv2-sheng-rotcost-v1 ",
                   b"__nm_r26_no_", b"fixed_frag_lph_cph", b"simple_rim_lph"):
        check((marker in driver) == portrait, "mismatched R26D sampler")
    for marker in (b"nmv2-sheng-fsedge-v1 ", b"nmv2-sheng-fsdrop-v1 "):
        check((marker in driver) == edge, "mismatched R26E sampler")
    for marker in (b"nmv2-sheng-fsuv-v2 ", b"build-tag=dual-c26", b"build-tag=dual-b26", b"build-tag=dual-r26", b"__nm_r26_uv_"):
        check((marker in driver) == interaction, "mismatched R26 paired sampler")
    for marker in ROTATION_MARKERS:
        check(driver.count(marker) == int(textures), "mismatched texture observer")
    for marker in (b"nmv2-sheng-screen-v1 ", b"nmv2-sheng-blur-v1 ", b"CA_DISABLE_BACKDROP_COMPUTE",
                   b"build-tag=dual-b25"):
        check(driver.count(marker) == int(ui_probe), "mismatched graphics diagnostics")
    for marker in (b"nmv2-sheng-size-v1 ", b"nmv2-sheng-rt-v1 ", b"NATIVE_METAL_DISABLE_SHENG_VP",
                   b"nmv2-sheng-state-v1 ", b"nmv2-sheng-encode-v1 ", b"NATIVE_METAL_DISABLE_SHENG_STATE",
                   b"nmv2-sheng-compose-v1 ", b"NATIVE_METAL_DISABLE_SHENG_COMPOSE",
                   b"NATIVE_METAL_SHENG_TILE_TRIAL"):
        check(marker in driver, "compositor statistics or viewport switch missing")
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
        hashes = core["addon_hashes"](copy, extracted, system_executables=system_execs)
        check(len(hashes) >= len(apps) + 1, "non-unique or missing signed executable or job cache")
        subprocess.run(["codesign", "--verify", "--strict", extracted / PLUGIN], check=True)
        runpy.run_path(str(HERE / "checks/check-tablet-gpu.py"))["check_bundle"](extracted / PLUGIN, False)
        original = work / "original"
        combined = work / "verified"
        subprocess.run([sys.executable, tree / "scripts/bundle-ipsw-trust.py", original, *sources], check=True)
        subprocess.run([sys.executable, tree / "scripts/trust-append-module.py", original, combined, *hashes],
                       check=True)
        check(combined.read_bytes() == trust.read_bytes(), "unexpected, missing or stale trust entry")
    return dict(build="24A446", files=len(entries), verified_executables=len(apps),
                exact_apple_modules=len(sources), matching_owner_entries=len(hashes),
                account_services=report.get("account_services"),
                installer=report.get("installer"),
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
