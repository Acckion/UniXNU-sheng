#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build and re-read EFI for an existing dual installation. No device transport or partition writer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
from sheng import sheng_data_volume
from sheng.brightness import b1
from sheng_graphics import check_package
from sheng_addon import read as read_addon
from sheng import sheng_ui_policy
from sheng import sheng_refresh as refresh
from sheng import sheng_display_mount as mount
from sheng import sheng_ipad_features as features
import tempfile
import time
import tomllib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools/dual-menu"))
import menu_payload as menu


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(item):
    with item.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def read_adt(raw, *, stock_flags=False):
    """Return the small set of ADT nodes for a comparison in memory only."""
    check(8 <= len(raw) <= 2 << 20, "invalid board tree length")
    result = {}

    def node(cursor, parent):
        check(cursor + 8 <= len(raw) and len(parent) < 32, "truncated or nested board tree")
        count, children = struct.unpack_from("<II", raw, cursor)
        cursor += 8
        check(0 < count < 2048 and children < 2048, "invalid node dimensions")
        properties = {}
        for _ in range(count):
            check(cursor + 36 <= len(raw), "truncated property")
            name, size = struct.unpack_from("<32sI", raw, cursor)
            cursor += 36
            if stock_flags:
                # XNU DTProperty.length has an 8-bit flag field in stock firmware.
                # Never relax the size checks on our unflagged payloads.
                size &= 0xffffff
            label = name.rstrip(b"\0").decode("ascii")
            check(label and b"\0" not in label.encode() and label not in properties
                  and size <= len(raw) - cursor, "invalid or duplicate property")
            properties[label] = raw[cursor:cursor + size]
            cursor += (size + 3) & ~3
        path = (*parent, properties["name"].rstrip(b"\0").decode("ascii"))
        check(path not in result, "duplicate board tree path")
        result[path] = properties
        for _ in range(children):
            cursor = node(cursor, path)
        return cursor

    check(node(0, ()) == len(raw), "unexpected board tree suffix")
    return result


def chosen(tree):
    matches = [node for path, node in tree.items() if len(path) == 2 and path[-1] == "chosen"]
    check(len(matches) == 1, "expected one chosen node")
    return matches[0]


# Public marketing profile only. Never synthesize per-unit fields.
TABLET_MODEL = "A3360"
TABLET_NAME = "iPad Pro 13-inch (M5)"
TABLET_SOC = "Apple M5"
TABLET_DELTA = ["model", "model-number", "product-name", "product-soc-name", "regulatory-model-number"]


ROOT = ('device-tree',)
PRODUCT = ROOT + ('product',)
# Public, non-unique hardware class from the exact local 24A446 release.
STOCK_HASH = 'ffdbcd7481ed11069ee6cdb0f8322894c0ec7c49bdedae04b632752047015b90'
CLASS_HASH = '03487739cef9b7765a287c42ce75e15ac619a402726b0e6f82873298a65dd656'


def public_class(stock):
    check(stock.get(ROOT, {}).get('model') == b'iPad17,3\0', 'wrong OS family')
    props = stock.get(PRODUCT, {})
    check(props.get('unique-model') == b'J820AP\0' and props.get('sub-product-type') == b'iPad17,3\0',
            'wrong stock board')
    value = props.get('product-id', b'')
    check(len(value) == 20 and hashlib.sha256(value).hexdigest() == CLASS_HASH, 'wrong stock product class')
    return value


def read_class(path):
    check(path.stat().st_size == 65439 and sha(path) == STOCK_HASH, 'expected J820AP 24A446 dtre')
    from pyimg4 import IM4P
    stock = IM4P(data=path.read_bytes())
    check(stock.fourcc == 'dtre', 'not a stock tree')
    stock.payload.decompress()
    raw = stock.payload.data
    check(len(raw) == 363068, 'stock tree length')
    return public_class(read_adt(raw, stock_flags=True))


def select_motion_class(adt, stock):
    """Only copy the public class from the pinned tree before rendering the ADT."""
    check_tablet_model(adt)
    props = adt["product"]
    check(all("product-id" not in group for group in props.values() if isinstance(group, dict)),
          "duplicate product class")
    value = read_class(stock)
    props.setdefault("bytes", {})["product-id"] = value.hex()


MOTION_FRAME = b'sheng-motion-usb-down-v1\0'


def verify_motion_kernel(kernel):
    """The integrated release uses only standard HID and the tablet display default."""
    check(MOTION_FRAME in kernel, "rebuild the motion kernel for USB-down portrait")
    check(all(item in kernel for item in (
        b'<key>CAEnableMedina</key><false/>', b'RF01N display mobile', b'RF01N display root',
        b'ShengMotionDisplay', b'ShengMotionDelivery', b'QcomQshSensorDevice', b'QcomQshCompassHidService',
        b'/private/var/mobile/Library/Preferences/com.apple.coreanimation.plist',
        b'/private/var/root/Library/Preferences/com.apple.coreanimation.plist')),
        "missing tablet display default or motion service")
    check(not any(item in kernel for item in (
        b'ShengOrientationClient', b'_sheng_orientation_open', b'[rf-abort]', b'_rf_abort_capture',
        b'RF01K undo mobile', b'RF01L undo mobile', b'_sheng_motion_replay')),
        "retired motion experiment in kernel")


def verify_audio_kernel(kernel, *, policy=False):
    """Reject a stale prelink or a missing paired audio path."""
    check(all(item in kernel for item in (
        b'ShengAudioInit', b'[audio-init] ep=', b'[audio-client] ep=', b'[audio-path] ep=',
        b'NativeIOA2Device', b'HPMic', b'input streams', b'output streams')),
        "missing sheng audio startup or stream properties")
    if policy:
        check(b"ShengAudioInput" in kernel, "missing four-lane input evidence")
        markers = (b"ShengAudioPolicy", b"RF01N audio default", b"RF01N audio remove",
                   b"/private/var/mobile/Library/Preferences/com.apple.audio.virtualaudio.plist",
                   b"<key>ProductIDOverride</key><integer>8010</integer>", b"rf01n-rm")
        check(all(item in kernel for item in markers), "missing reversible tablet route policy")


def check_integrated_payload(kernel, tree, tag):
    """Check actual payload bytes, including when building a menu from saved EFI."""
    if not (MOTION_FRAME in kernel or b"ShengMotionDisplay" in kernel or b"ShengAudioPolicy" in kernel
            or "product-id" in tree.get(PRODUCT, {})):
        return False
    check(tag == refresh.BALANCED, "motion and audio require the R26 balanced profile")
    public_class(tree)
    mount.verify_angles(tree, motion=True)
    verify_motion_kernel(kernel)
    verify_audio_kernel(kernel, policy=True)
    return True


def check_tablet_model(adt):
    root = adt["root"]["string"]
    product = adt["product"]["string"]
    check(root.get("model") == "iPad17,3" and root.get("compatible") == "J820AP" and
          product.get("model") == "J820AP" and product.get("product-name") == TABLET_NAME and
          product.get("product-soc-name") == TABLET_SOC, "wrong 24A446 display profile")
    check(all(root.get(k) == TABLET_MODEL for k in ("model-number", "regulatory-model-number")),
          "wrong public model number")


def check_model_delta(before, after, sku):
    check(sku == TABLET_MODEL, "unexpected display profile")
    root = ("device-tree",)
    product = ("device-tree", "product")
    check(after[root].get("compatible") == b"J820AP\0xiaomi,sheng\0qcom,sm8550\0" and
          after[root].get("model") == b"iPad17,3\0", "different compatibility board")
    check(before[product].get("model") in (b"J120AP\0", b"J820AP\0"), "unexpected previous board")
    code = sku.encode("ascii") + b"\0"
    fields = {(root, "model-number"): code, (root, "regulatory-model-number"): code,
              (product, "model"): b"J820AP\0", (product, "product-soc-name"): TABLET_SOC.encode("ascii") + b"\0",
              (product, "product-name"): TABLET_NAME.encode("ascii") + b"\0"}
    for (path, key), value in fields.items():
        check(after[path].get(key) == value, "incorrect public model field: " + key)
        if key not in ("model", "product-soc-name"):
            check(before[path].get(key, value) == value, "conflicting previous model field: " + key)
    return set(fields)


def check_memory(tree):
    """Only zeroed handoff records may enter the release. DarwinBoot owns their final values."""
    node = chosen(tree)
    expected = {
        "darwinboot-memory-size": struct.pack("<Q", 10 << 30),
        "darwinboot-memory-floor": struct.pack("<Q", 0x8C0000000),
        "darwinboot-memory-excluded": bytes(64 * 16),
        "darwinboot-memory-outside": bytes(64 * 16),
        "darwinboot-memory-outside-kept": struct.pack("<QQ", 0xD0000000, 0x70000),
        "darwinboot-loader-inputs": bytes(64),
    }
    for key, value in expected.items():
        check(node.get(key) == value, "wrong 16 GiB handoff property: " + key)
    return {(("device-tree", "chosen"), key) for key in expected}


def compare(before, after, tablet_model=None, *, ipad_features=None, memory=False, apt=False, mounted=False, motion=False):
    a, b = chosen(before), chosen(after)
    for key in ("unique-chip-id", "chip-id", "root-matching", "dram-base", "dram-size"):
        check(key in a and a[key] == b.get(key), "different device or volume: " + key)
    check(a["random-seed"] != b["random-seed"] and len(b["random-seed"]) == 256,
          "missing per-boot entropy")
    # Values never go to the build log, including when a check fails.
    audio = ("device-tree", "product", "audio")
    extra = {features.MAPS} if ipad_features else set()
    if apt:
        refresh.check_display(before, after)
        extra.add(refresh.DISPLAY)
    if mounted:
        check(apt and tablet_model == TABLET_MODEL, "unexpected display profile")
        mount.verify(before, after, motion=motion)
        extra.add(mount.PANEL)
    check(set(after) == set(before) | {audio} | extra, "board node set changed")
    check(after[audio] == {"name": b"audio\0", "acoustic-id": struct.pack("<I", 2029)},
          "missing or unexpected J820AP audio properties")
    if audio in before:
        check(before[audio] == after[audio], "conflicting previous audio node")
    allowed = {(("device-tree", "chosen"), "random-seed"),
               (("device-tree", "chosen"), "text-fixups"),
               (("device-tree", "defaults"), "kern.maxvnodes"),
               (("device-tree", "product"), "product-soc-name")}
    if motion:
        check(tablet_model == TABLET_MODEL, "motion requires the J820AP display profile")
        value = public_class(after)
        check(before[PRODUCT].get("product-id", value) == value, "conflicting previous product class")
        allowed.add((PRODUCT, "product-id"))
    if mounted:
        allowed.add((mount.CHOSEN, mount.BOOT_KEY))
    if memory:
        allowed.update(check_memory(after))
    if tablet_model is not None:
        allowed.update(check_model_delta(before, after, tablet_model))
    if ipad_features:
        check(tablet_model == TABLET_MODEL, "iPad capabilities require the selected model")
        allowed.update(features.changes(before, after, ipad_features))
    delta = {(path, k) for path in before for k in before[path].keys() | after[path].keys()
             if before[path].get(k) != after[path].get(k)}
    check(delta <= allowed, "unexpected changes to board properties")
    soc = TABLET_SOC if tablet_model is not None else "Snapdragon 8 Gen 2"
    check(after["device-tree", "defaults"].get("kern.maxvnodes") == struct.pack("<I", 32768)
          and after["device-tree", "product"].get("product-soc-name") == soc.encode("ascii") + b"\0",
          "unexpected tablet product or vnode limit")
    changes = sorted([k for _, k in delta] + ([] if audio in before else ["acoustic-id"]))
    if apt:
        changes = sorted(changes + ["disp0/" + refresh.APT])
    if mounted:
        changes = sorted(changes + ["product/display0"])
    if ipad_features and features.MAPS not in before:
        changes = sorted(changes + ["maps/adaptive-ui"])
    return {"nodes": len(after), "changed_properties": changes, "acoustic_id": 2029}


def verify_efi(image, original, records, kernel, root_hash, seed_hash, bootargs, tablet_model, text_fixups=b""):
    menu.fsck(image)
    meta = load(image.with_suffix(".json"))
    check(sha(image) == meta["payload_sha256"] and meta["payload_bytes"] == image.stat().st_size,
          "payload file differs from build report")
    check(meta["kernel_sha256"] == sha(kernel) and not meta["skip_setup"]
          and meta["panic_screen"] and not meta["hardware_tested"], "unexpected kernel or setup profile")
    check(meta["kernel_args"] == bootargs and meta["data_ramdisk_sha256"] == seed_hash,
          "boot line or Data drift")
    with tempfile.TemporaryDirectory(prefix="tablet-efi-") as tmp:
        subprocess.run(["mcopy", "-i", image, "-s", "::/EFI", tmp + "/"], check=True)
        files = {str(p.relative_to(tmp)): p.read_bytes() for p in Path(tmp).rglob("*") if p.is_file()}
    manifest = menu.validate_files(files, meta)
    check(manifest[menu.KERNEL + ".vroot"] == root_hash, "vroot mismatch")
    config = tomllib.loads(files[menu.CONFIG].decode())
    check(config["boot"] == {"default": "xnu", "timeout": 1}, "unexpected second menu")
    for name, key in (("trustcache", "trust_sha256"), ("gpuaddon", "addon_sha256")):
        check(manifest[menu.KERNEL + "." + name] == records[key], "wrong " + name)
    tree = read_adt(files[menu.KERNEL + ".adt"])
    check((chosen(tree).get("text-fixups") or b"") == text_fixups,
          "unexpected signed text fixups")
    tag = refresh.profile(bootargs.split())
    motion = check_integrated_payload(files[menu.KERNEL], tree, tag)
    if motion:
        meta["motion_class_sha256"] = CLASS_HASH
    summary = compare(original, tree, tablet_model, ipad_features=16, memory=True,
                      apt=True, mounted=tag in refresh.MOUNTED, motion=motion)
    meta["tablet_model"] = tablet_model
    meta.update(firmware_files=manifest, independent_storage_required="darwin", adt_comparison=summary)
    image.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def log_options(enabled, early=False):
    # A tagged kernel ring in the dedicated tail of darwin. No user-space
    # export, screen capture, filesystem reset or automatic reboot.
    check(enabled or not early, "--early-log requires --boot-log")
    if not enabled:
        return ["log=0"]
    return ["log=1", "diag=0", "log-sys=1", "log-display=1", "log-power=1",
            "log-gpu=1", "storage-probe=1" if early else "log-audio=1"]


def check_service_profile(records, addon, integrated):
    """Check the tablet self-check and runtime inventory."""
    counts = records["files"], records["verified_executables"], records["matching_owner_entries"]
    check(counts[1] >= 16 and counts[2] > counts[1], "unexpected runtime inventory")
    check(records.get("account_services") == "apple_auth_store" and
          records.get("installer") == "appsync", "unexpected account or installer runtime")
    if integrated:
        check(records.get("service_layout") == 2 and
              all(records.get(k) is True for k in ("temp_observer", "type_observer", "edge_probe",
                                                   "portrait_probe", "interaction_probe")),
              "missing integrated self-check or R26E graphics")
    entries = read_addon(addon)
    check(len(entries) == counts[0], "runtime report count mismatch")
    b1.verify_overlay(entries)


def build(args):
    sys.path.insert(0, str(args.unixnu / "scripts"))
    from unixnu import cli, payload, devicetree
    from unixnu.config import Context
    records = load(args.runtime_check)
    proof = load(args.prelink)
    generated = {k: Path(v).resolve(strict=True) for k, v in load(args.runtime / "generated.json").items()}
    seed, trust, addon = (generated[k] for k in ("data_ramdisk", "trust_cache", "gpu_addon"))
    check(addon.parent == trust.parent == args.runtime and records["build"] == "24A446" and
          records["seed_bytes"] == 215 << 30 and records["exact_apple_modules"] == 3 and
          records["firmware_files"] == 7 and
          records["wallpaper_files"] == 42 and records["wallpaper_references"] == 612 and
          records["cache_entries"] == 384 and
          records["driver"] == "19d7e705ad716b3659908a7bc2eb7536de0b65e0", "unverified runtime")
    check(sha(seed) == sha(args.previous / "scratch-data.img") == records["seed_sha256"],
          "do not change the persistent Data seed")
    check(sha(addon) == records["addon_sha256"] and sha(trust) == records["trust_sha256"],
          "runtime changed after verification")
    old = read_adt((args.previous / "kernel.macho.adt").read_bytes())
    existing = chosen(old)["unique-chip-id"]
    check(len(existing) == 8 and any(existing), "expected same tablet's existing board tree")
    now = int(time.time())
    extra = [f"epoch={now}", *log_options(args.boot_log, args.early_log)]
    cmd = ["build", "payload", "-D", str(args.device), "--os", "ipados-27",
           "--owner-trust-cache", str(trust), "--data-ramdisk", str(seed), "--gpu-addon", str(addon),
           "--uefi", str(args.uefi)]
    for value in extra:
        cmd.extend(["--kernel-arg", value])
    ctx = Context(cli.parser().parse_args(cmd))
    check(ctx.schema_version == 2 and ctx.board["os"]["name"] == "ipados-27.0.1-24A446",
          "unsupported board or OS")
    check_tablet_model(ctx.board["adt"])
    check(ctx.board["firmware"]["defines"].get("SHENG_RAM_GB") == "16",
          "the R20 kernel requires the 16 GiB sheng firmware")
    kernel = ctx.work / "kernel/kernel.macho"
    check(proof["independent_prelink"] and sha(kernel) == proof["candidate_sha256"]
          and proof["map_sha256"] == sha(kernel.with_suffix(".map.json"))
          and proof["page_size"] == 16384 and proof["reviewed_symbols"] == 13
          and proof.get("audio") == dict(profile="J820AP-24A446", methods=197, thunks=46, targets=39)
          and proof["closure_count"] == 57 and proof["reviewed_data"] == 2
          and proof["mapping_complete"] is True and proof["missing"] == 0 and proof["stubbed"] <= 6,
          "kernel or map not reviewed")
    kernel_bytes = kernel.read_bytes()
    menu.check_kernel(kernel_bytes)
    sheng_data_volume.verify(ctx.tree, seed.read_bytes(), kernel_bytes)
    spec = ctx.board["payload"]
    spec["kernel_args"] = refresh.select(spec["kernel_args"], args.fixed_refresh, args.ui_review)
    check(records.get("ui_probe", False) is (args.ui_review is not None), "wrong R25 graphics plugin")
    interaction = refresh.profile(spec["kernel_args"]) in refresh.PAIRED
    check(records.get("interaction_probe", False) is interaction, "wrong R26 graphics plugin")
    check_package(os.environ, records)
    check((sheng_ui_policy.INTERACTION in kernel_bytes) == interaction, "wrong interaction kernel")
    check(records.get("texture_probe", False) is (args.ui_review == "textures" or interaction),
          "wrong R25 texture observer")
    check(not spec.get("install") and not spec.get("entry_probe_reset_delay")
          and spec["panic_screen"] and spec["adt"].get("persistent_data")
          and spec["adt"].get("packed_data_ramdisk"), "unsafe EFI profile")
    policy = Path(spec["root_policies"].format(tree=ctx.tree))
    root_hash = sha(policy)
    check(root_hash == sha(args.previous / "kernel.macho.vroot"), "different root policy bundle")
    keys = {item.split("=")[0] for item in extra}
    expected = extra + [value for value in spec["kernel_args"] if value.split("=")[0] not in keys]
    check(not any(v.lstrip("-").split("=")[0] in {"diag-export", "gpu-trace", "phase1-obs",
                  "live-frame", "autoreset", "data-reset", "ufsbench"} or
                  (v.startswith("diag=") and v != "diag=0") for v in expected), "unexpected capture or reset")
    line = payload.check_args(expected)
    service_checks = runpy.run_path(str(HERE / "check-apple-services.py"))
    service_checks["check_kernel"](kernel_bytes, expected)
    sheng_ui_policy.state_tag(kernel_bytes)  # no R23S/D forced cluster or bandwidth vote
    tag = refresh.profile(expected)
    integrated = b"ShengMotionDisplay" in kernel_bytes
    check_service_profile(records, addon.read_bytes(), integrated)
    check(integrated == bool(args.stock_tree), "supply --stock-tree only for the integrated kernel")
    if integrated:
        check(tag == refresh.BALANCED, "the tablet profile requires --ui-review balanced")
        verify_motion_kernel(kernel_bytes)
        select_motion_class(ctx.board["adt"], args.stock_tree)
    check((args.mount_tree is not None) == (tag in refresh.MOUNTED), "supply --mount-tree for the mounted display profiles")
    if tag in refresh.MOUNTED:
        mount.configure(ctx.board["adt"], args.mount_tree, motion=integrated)
    check({"build-tag=" + tag, "window-auto=0", "awdl=1", "als=1", "dp=1", "platform-sleep=1", "dpu-layers=2", "gpu-power=9", "gpu-dcvs=1",
           "gpu-owned-coherent=1", "dpu-scanout=2", "touch-hid=1", "buttons=1",
           "gpu-metal=1", "fb-gpu=1", "vsync=120", *log_options(args.boot_log, args.early_log)} <= set(expected),
          "unexpected hardware profile")
    ctx.uefi = args.uefi
    check((ctx.uefi / "Silicon/Silicium/SiliciumPkg/Library/FrameBufferSerialPortLib/Font.h").is_file(),
          "missing sheng panic font")
    # The version 2 core passes the tablet's existing value in memory to devicetree.generate.
    # Do not log it, generate one, or take it from a different device.
    ctx.args.unique_chip_id = existing[::-1].hex()
    spec.update(timeout=1, title="iPadOS 27.0.1")
    tree = ctx.tree
    args.out.mkdir(mode=0o700)
    ctx.work, ctx.tree, ctx.logs = args.out, tree, args.out / "logs"
    ctx.logs.mkdir()
    payload.begin_build(ctx)
    with refresh.display_node(devicetree):
        image = payload.build(ctx, kernel)
    text_fixups = b"".join(value.encode() + b"\0" for value in ctx.board["payload"].get("text_fixups", []))
    meta = verify_efi(image, old, records, kernel, root_hash, records["seed_sha256"], line, TABLET_MODEL,
                      text_fixups)
    sys.path[:0] = [str(tree / "kits/XnuPrelink"), str(HERE / "sheng-prelink")]
    from kc_image import Image
    from sheng_j820_layout import inspect
    final = subprocess.check_output(["mtype", "-i", image, "::/" + menu.KERNEL])
    check(hashlib.sha256(final).hexdigest() == meta["payload_kernel_sha256"],
          "final kernel changed during verification")
    service_checks["check_mount_probe"](final)
    sheng_data_volume.verify(tree, seed.read_bytes(), final)
    final_image = Image(final)
    from sheng import sheng_ioa2
    from sheng import sheng_software_aes
    check(sheng_ioa2.check_image(final_image, Image) == proof["audio"], "different IOAudio2 bindings")
    check(sheng_software_aes.check_image(final_image, Image) == proof["service"], "different platform service")
    record = load(kernel.with_suffix(".json"))
    layout = inspect(final_image, record["statistics"], Image)
    check(layout == proof["layout"], "final kernel no longer has the prelinked data layout")
    verify = runpy.run_path(str(HERE / "verify-sheng-prelink.py"))
    verify["strict_profile"](record)
    check(verify["verify_bindings"](final_image, Image, load(kernel.with_suffix(".map.json"))) == proof["reviewed_data"],
          "final kernel no longer has both reviewed data bindings")
    payload.finish_build(ctx)
    payload.require_complete(ctx)
    print("Verified the eight EFI files. ADT comparison:", meta["adt_comparison"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("unixnu", "device", "prelink", "runtime", "runtime-check", "uefi", "previous"):
        p.add_argument("--" + name, type=lambda v: Path(v).resolve(strict=True), required=True)
    p.add_argument("--out", type=lambda v: Path(v).absolute(), required=True)
    p.add_argument("--boot-log", action="store_true", help="Record kernel diagnostics in the reserved darwin ring")
    p.add_argument("--early-log", action="store_true", help="With --boot-log, trade audio rows for root startup checkpoints")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--fixed-refresh", action="store_true", help="R25F control, report only 120 Hz")
    mode.add_argument("--ui-review", choices=refresh.UI, help="R25 and R26 display comparisons")
    p.add_argument("--mount-tree", type=Path, help="stock J820AP tree JSON for display resource names only")
    p.add_argument("--stock-tree", type=lambda v: Path(v).resolve(strict=True),
                   help="stock J820AP 24A446 DeviceTree.im4p for integrated motion and audio")
    args = p.parse_args()
    check(not args.out.is_relative_to(args.device) and not args.out.resolve().is_relative_to(HERE.parent)
          and not args.out.exists(), "use a fresh private output outside the device repo")
    os.umask(0o077)
    build(args)


if __name__ == "__main__":
    main()
