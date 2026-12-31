#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the sheng 24A446 runtime addon, Data seed receipt and owner trust cache.

The builder owns the tablet layout directly. It stages NativeMetal, the B1
backlight adapter, wallpapers, Bluetooth, Wi-Fi, firmware, AppleAuthStore and
AppSync, then signs the merged launchd cache and appends every owner CDHash to
the original IPSW trust modules.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import zlib

from sheng import tablet_wallpaper as wall
from sheng.brightness import b1
from sheng_graphics import Profile, select
from sheng_graphics.recipe import RUNTIME_METAL, expand
from tablet_runtime import (
    CHECK, HERE, JOB, check, digest, layout_version, prepare_selfcheck, receipt, sign_owner_program,
    stage_display, temp_observer, type_observer, validate,
)

POSTERS = (
    "System/Library/ExtensionKit/Extensions/MercuryPosterExtension.appex",
    "System/Library/ExtensionKit/Extensions/GradientBackgroundPosterExtension.appex",
    "System/Library/ExtensionKit/Extensions/DynamicBackgroundPosterExtension.appex",
    "System/Library/PrivateFrameworks/HelloPosterFramework.framework",
)
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(*command, **kwargs):
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def tree_script(tree, name, *args, **kwargs):
    path = tree / "scripts" / name
    if not path.is_file():
        raise ValueError(f"missing core helper script: {path}")
    run(sys.executable, path, *args, **kwargs)


def resolve_tool(device, raw):
    if raw.startswith("device:"):
        raw = raw[len("device:"):]
    path = Path(raw)
    return path if path.is_absolute() else device / path


def unixnu_checkout_root(tree, device, request):
    raw = request.get("unixnu") or os.environ.get("UNIXNU_CHECKOUT")
    candidates = [Path(raw).resolve()] if raw else []
    for base in (device, tree):
        candidates.extend((base, *base.parents))
    candidates.extend((device.parent / "UniXNU", tree.parent / "UniXNU"))
    for candidate in candidates:
        if (candidate / "unixnu").is_file():
            return candidate
    for candidate in candidates:
        if (candidate / "scripts/appsync").is_dir() and (candidate / "components.toml").is_file():
            return candidate
    return tree


# --- NativeMetal ----------------------------------------------------------

def metal_sources(tree, work):
    """Apply the tablet AIR and function-cache fixes in a private archive export."""
    profile = select()
    repo = (tree / "drivers/NativeMetal").resolve(strict=True)
    pins = tomllib.loads((HERE.parent / "configs/companion-pins.toml").read_text())
    pin = pins["companion"]["nativemetal"]["commit"]
    git = ["git", "-C", str(repo)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != pin:
        raise ValueError("assemble the pinned NativeMetal component first")
    pin = RUNTIME_METAL
    location = os.environ.get("SHENG_NATIVE_METAL_SOURCE")
    if location:
        git = ["git", "-C", str(Path(location).resolve(strict=True))]
    else:
        checkout = work / "upstream"
        subprocess.run(["git", "init", "--quiet", checkout], check=True)
        git = ["git", "-C", str(checkout)]
        subprocess.run([*git, "fetch", "--quiet", "--no-tags", "--depth", "1",
                        "https://github.com/UniXNU/NativeMetal.git", pin], check=True)
    if subprocess.check_output([*git, "rev-parse", pin + "^{commit}"], text=True).strip() != pin:
        raise ValueError("unexpected 24A446 NativeMetal revision")
    source = work / "NativeMetal"
    source.mkdir()
    stream = subprocess.check_output([*git, "archive", "--format=tar", pin])
    with tarfile.open(fileobj=io.BytesIO(stream)) as archive:
        archive.extractall(source, filter="data")
    msl = load(HERE / "tablet-graphics/metal_cache.py", "sheng_msl")
    receipt_data = expand(HERE.parent, source, profile, msl)
    (work / "sources.json").write_text(json.dumps(receipt_data, indent=2) + "\n")
    return source


def stable_pm4_command(cmd, source):
    """Drop the random staging prefix from A740 diagnostic __FILE__ literals."""
    if not cmd or Path(cmd[0]).name != "clang++" or "-c" not in cmd:
        return cmd
    index = cmd.index("-c") + 1
    if index == len(cmd):
        return cmd
    unit = Path(cmd[index])
    prefix = source.resolve()
    if unit.suffix != ".cpp" or not unit.is_relative_to(prefix / "cpp/pm4-a740/src"):
        return cmd
    return [cmd[0], f"-fmacro-prefix-map={prefix}=NativeMetal", *cmd[1:]]


def plugin(tree, root, work):
    info = plistlib.loads((root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
    if info.get("ProductBuildVersion") != "24A446":
        raise ValueError("expected iPadOS 27.0.1 (24A446)")
    if work.exists() or work.is_symlink():
        raise ValueError("choose a new plugin output directory")
    work.mkdir(parents=True)
    source = metal_sources(tree, work)
    path = tree / "scripts/build-native-metal-plugin.py"
    builder = load(path, "sheng_native_metal")
    if select() >= Profile.INTERACTION:
        original_run = builder.run

        def compile_unit(cmd, *pargs, **kwargs):
            return original_run(stable_pm4_command(cmd, source), *pargs, **kwargs)

        builder.run = compile_unit
    ios_air_cache = os.environ.get("UNIXNU_IOS_AIR_CACHE", "1") == "1"
    if ios_air_cache:
        for poster in POSTERS:
            if not any((root / poster).glob("*.metallib")):
                raise ValueError("missing poster shaders in " + poster)
        builder.CORE_IOS_FRAMEWORK_RELPATHS = tuple(dict.fromkeys(
            (*builder.CORE_IOS_FRAMEWORK_RELPATHS, *POSTERS)))
    result = work / "build/native-metal-plugin-ios27"
    bundle = result / "NativeAdrenoMetal.bundle"
    tcfg = builder.TARGET_CONFIG["ios27"]
    previous = os.environ.get("UNIXNU_NATIVEMETAL_DIR")
    os.environ["UNIXNU_NATIVEMETAL_DIR"] = str(source)
    try:
        builder.build_bundle(
            source,
            bundle,
            tcfg["default_mesa"],
            builder.DEFAULT_MESA_SRC,
            "native-metal-v2-ffi",
            tcfg["default_work"],
            False,
            None,
            debug=False,
            os_root=root,
            no_seed_cache=False,
            mesa_host=builder.DEFAULT_MESA_HOST,
            pagesize=16384,
            target="ios27",
            ios_air_cache=ios_air_cache,
        )
    finally:
        if previous is None:
            os.environ.pop("UNIXNU_NATIVEMETAL_DIR", None)
        else:
            os.environ["UNIXNU_NATIVEMETAL_DIR"] = previous
    air_cache_dir = next(
        (p for p in (bundle / "air-cache", bundle / "Contents/Resources/air-cache") if p.is_dir()),
        None,
    )
    if air_cache_dir is not None and any(air_cache_dir.rglob("*.nmir3")):
        pack_tool = source / "cpp/air-to-nir/tools/pack_air_cache.py"
        if not pack_tool.is_file():
            raise SystemExit(f"Missing NativeMetal pack_air_cache.py at {pack_tool}")
        pack_out = air_cache_dir.parent / "air-cache.nmpack"
        run(sys.executable, pack_tool, "--stage-dir", air_cache_dir, "--out", pack_out)
        shutil.rmtree(air_cache_dir)
        run("codesign", "--force", "--sign", "-", "--pagesize", "16384",
            "--identifier", "org.blu-sharky.NativeAdrenoMetal", bundle)
        run("codesign", "--verify", "--strict", bundle)
    if ios_air_cache:
        pack = bundle / "air-cache.nmpack"
        with pack.open("rb") as stream:
            if stream.read(8) != b"NMAIRPK1" or pack.stat().st_size <= 32:
                raise ValueError("empty or invalid packed AIR cache")
        if any(bundle.rglob("*.nmir3")):
            raise ValueError("unexpected loose shader files after packing")
    subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
    return result


# --- OS image and launchd helpers ----------------------------------------

@contextlib.contextmanager
def os_mount(image, work, os_root=None):
    if os_root is not None:
        root = Path(os_root).resolve(strict=True)
        if not os.statvfs(root).f_flag & os.ST_RDONLY:
            raise ValueError("use a read-only OS mount")
        yield root
        return
    image = Path(image).resolve(strict=True)
    info = plistlib.loads(subprocess.check_output(["hdiutil", "info", "-plist"]))
    for entry in info.get("images", []):
        if Path(entry.get("image-path", "")).resolve() != image:
            continue
        if entry.get("writeable", True):
            raise SystemExit("The IPSW OS image is already attached writable; require an unchanged read-only input")
        mounts = [
            Path(item["mount-point"])
            for item in entry.get("system-entities", [])
            if item.get("mount-point") and (Path(item["mount-point"]) / "sbin/launchd").is_file()
        ]
        if len(mounts) == 1:
            yield mounts[0]
            return
    mount = work / "os-mount"
    mount.mkdir(parents=True, exist_ok=True)
    last_exc = None
    attached = None
    for attempt in range(1, 6):
        try:
            attached = plistlib.loads(subprocess.check_output([
                "hdiutil", "attach", "-readonly", "-nobrowse", "-noverify", "-noautofsck",
                "-mountpoint", str(mount), "-plist", str(image),
            ], stderr=subprocess.STDOUT))
            break
        except subprocess.CalledProcessError as exc:
            last_exc = exc
            out_txt = exc.output.decode("utf-8", "replace") if isinstance(exc.output, bytes) else str(exc.output)
            if attempt == 5 or ("busy" not in out_txt.lower() and "temporarily unavailable" not in out_txt.lower()):
                raise SystemExit(f"hdiutil attach failed (attempt {attempt}): {out_txt}") from exc
            time.sleep(attempt)
    if attached is None:
        raise last_exc
    entities = attached.get("system-entities", [])
    device = next((e["dev-entry"] for e in entities if re.fullmatch(r"/dev/disk\d+", e.get("dev-entry", ""))),
                  entities[0]["dev-entry"])
    actual = mount
    if not (actual / "sbin/launchd").is_file():
        for item in entities:
            mp = item.get("mount-point")
            if mp and (Path(mp) / "sbin/launchd").is_file():
                actual = Path(mp)
                break
    try:
        yield actual
    finally:
        run("hdiutil", "detach", device)


def bundle_cdhash(path, options=()):
    detail = subprocess.run(
        ["codesign", "--display", "--verbose=4", *options, str(path)],
        check=True, capture_output=True, text=True,
    ).stderr
    match = re.search(r"^CDHash=([0-9a-f]{40})$", detail, re.M)
    if not match:
        raise SystemExit(f"no CDHash for {path}")
    return match[1]


def verified_cdhash(path, detached=None):
    options = ["--detached", str(detached)] if detached else []
    run("codesign", "--verify", "--strict", *options, path)
    return bundle_cdhash(path, options)


def addon_hashes(path, work, system_bundles=(), system_executables=None):
    data = path.read_bytes()
    if data[:8] != b"NGPUADD2" or len(data) < 24 or struct.unpack_from("<Q", data, 16)[0] != len(data):
        raise SystemExit("invalid GPU addon")
    at, executables, system = 24, [], []
    system_prefixes = tuple(f"audio/{name}/" for name in system_bundles)
    for _ in range(struct.unpack_from("<I", data, 8)[0]):
        length, mode, size, packed = struct.unpack_from("<IIQQ", data, at)
        at += 24
        name = data[at:at + length - 1].decode()
        if not 1 < length <= 160 or name.startswith("/") or ".." in Path(name).parts:
            raise SystemExit("invalid addon path")
        at += (length + 7) & ~7
        body = zlib.decompress(data[at:at + packed])
        at += (packed + 7) & ~7
        if len(body) != size:
            raise SystemExit("invalid addon entry size")
        output = work / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(body)
        output.chmod(mode & 0o777)
        if body[:4] in MACHO:
            unchanged = (system_executables or {}).get(name)
            if unchanged and hashlib.sha256(body).hexdigest() != unchanged:
                raise ValueError("original system executable changed in addon: " + name)
            (system if unchanged or name.startswith(system_prefixes) else executables).append(output)
    if at != len(data) or not executables:
        raise SystemExit("invalid addon length or no executables")
    hashes = [verified_cdhash(executable) for executable in executables]
    hashes += [bundle_cdhash(executable) for executable in system]
    cache = work / "xpc/launchd.plist"
    if cache.is_file():
        signature = cache.with_suffix(".plist.sig")
        if not signature.is_file():
            raise SystemExit("owner launchd cache requires its detached signature")
        hashes.append(verified_cdhash(cache, signature))
    return sorted(set(hashes))


def merge_launchd_cache(source, daemons, destination, job_environment=None, job_overrides=None):
    """Add owner jobs and board-selected environment values to the OS launchd cache."""
    original = plistlib.loads(source.read_bytes())
    merged = plistlib.loads(source.read_bytes())
    jobs = merged["LaunchDaemons"]
    added = []
    for path in sorted(daemons.glob("*.plist")):
        job = plistlib.loads(path.read_bytes())
        if not job["Label"].startswith("org.unixnu."):
            raise ValueError("owner service label required: " + str(path))
        key = "/System/Library/LaunchDaemons/" + path.name
        if key in jobs:
            raise ValueError("OS launchd cache already owns " + key)
        jobs[key] = job
        added.append(key)
    if not added and not job_environment and not job_overrides:
        raise ValueError("no owner launchd jobs or selected OS job changes")
    assert all(merged[key] == value for key, value in original.items() if key != "LaunchDaemons")
    assert all(jobs[key] == value for key, value in original["LaunchDaemons"].items())
    for label, environment in (job_environment or {}).items():
        matches = [jobs[key] for key, job in original["LaunchDaemons"].items() if job.get("Label") == label]
        if len(matches) != 1:
            raise ValueError(f"expected one OS launchd job for {label}, found {len(matches)}")
        if not isinstance(environment, dict) or not all(isinstance(value, str) for value in environment.values()):
            raise ValueError(f"launchd environment values for {label} must be strings")
        matches[0].setdefault("EnvironmentVariables", {}).update(environment)
    fields = {"UserName": str, "EnableTransactions": bool, "EnablePressuredExit": bool,
              "ThrottleInterval": int}
    for label, changes in (job_overrides or {}).items():
        matches = [jobs[key] for key, job in original["LaunchDaemons"].items() if job.get("Label") == label]
        if len(matches) != 1:
            raise ValueError(f"expected one OS launchd job for {label}, found {len(matches)}")
        if not changes or not isinstance(changes, dict) or not set(changes) <= fields.keys():
            raise ValueError("unsupported OS launchd job override: " + label)
        for key, value in changes.items():
            if type(value) is not fields[key] or (key == "ThrottleInterval" and value < 0):
                raise ValueError(f"invalid {key} for OS launchd job {label}")
            if key == "UserName" and not re.fullmatch("[a-z_][a-z0-9_-]*", value):
                raise ValueError("invalid launchd user for " + label)
        matches[0].update(changes)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(plistlib.dumps(merged, fmt=plistlib.FMT_XML, sort_keys=False))
    run("plutil", "-convert", "binary1", destination)
    assert plistlib.loads(destination.read_bytes()) == merged
    return dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                output_sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
                original_jobs=len(original["LaunchDaemons"]), added_jobs=added,
                original_entries_preserved=not job_environment and not job_overrides,
                job_environment=job_environment or {}, job_overrides=job_overrides or {},
                serializer="Apple plutil binary1")


def sign_launchd_cache(path, pagesize=16384):
    signature = path.with_suffix(".plist.sig")
    run("codesign", "--force", "--sign", "-", "--pagesize", str(pagesize),
        "--digest-algorithm", "sha256", "--identifier", "org.unixnu.wifi.launchd-cache",
        "--detached", signature, path)
    return dict(cdhash=verified_cdhash(path, signature),
                detached_signature_sha256=hashlib.sha256(signature.read_bytes()).hexdigest())


# --- Device builders ------------------------------------------------------

def build_apple_auth_store(device, work, pagesize, deps_cache):
    auth_dir = device / "drivers/AppleAuthStore"
    if not (auth_dir / "scripts/build-compat.py").is_file():
        raise SystemExit(f"Missing drivers/AppleAuthStore submodule at {auth_dir}")
    stage = work / "apple-auth-store"
    source = stage / "source"
    compat_out = stage / "compat"
    bin_dir = stage / "bin"
    daemons_dir = stage / "daemons"
    bin_dir.mkdir(parents=True, exist_ok=True)
    daemons_dir.mkdir(parents=True, exist_ok=True)
    deps_cache.mkdir(parents=True, exist_ok=True)

    shutil.copytree(auth_dir, source, symlinks=True,
                    ignore=shutil.ignore_patterns(".git"))
    for patch_name in ("sheng-native-ios.patch", "sheng-store-guid-align.patch", "sheng-absinthe.patch"):
        patch = (device / "patches/apple-auth-store" / patch_name).resolve(strict=True)
        check(patch.is_file(), "missing sheng AppleAuthStore patch " + patch_name)
        run("git", "-C", source.resolve(), "apply", "--whitespace=nowarn", patch)
    run(sys.executable, source / "scripts/build-compat.py",
        "--output", compat_out,
        "--target", "arm64e-apple-ios27.0",
        "--pagesize", str(pagesize))

    anisetted_bin = bin_dir / "unixnu-anisetted"
    run(sys.executable, source / "scripts/build-anisetted.py",
        "--cache-dir", deps_cache,
        "--output", anisetted_bin,
        "--target", "arm64e-apple-ios27.0",
        "--pagesize", str(pagesize),
        "--sign")
    shutil.copy2(source / "anisetted/org.unixnu.anisetted.plist",
                 daemons_dir / "org.unixnu.anisetted.plist")

    built_bins = ["unixnu-anisetted"]
    if os.environ.get("UNIXNU_ENABLE_NACD", "1") == "1":
        nacd_bin = bin_dir / "unixnu-nacd"
        run(sys.executable, source / "nacd/scripts/build-nacd.py",
            "--cache-dir", deps_cache / "nacd",
            "--unicorn-cache-dir", deps_cache / "unicorn-ios",
            "--output", nacd_bin,
            "--pagesize", str(pagesize),
            "--sign")
        shutil.copy2(source / "nacd/org.unixnu.nacd.plist",
                     daemons_dir / "org.unixnu.nacd.plist")
        built_bins.append("unixnu-nacd")
    if os.environ.get("UNIXNU_ENABLE_SAPD", "1") == "1":
        sapd_bin = bin_dir / "unixnu-sapd"
        fp_engines_dir = bin_dir / "unixnu-fp-engines"
        fp_engines_dir.mkdir(parents=True, exist_ok=True)
        run(sys.executable, source / "sapd/scripts/build-sapd.py",
            "--cache-dir", deps_cache / "unicorn-ios",
            "--output", sapd_bin,
            "--pagesize", str(pagesize),
            "--sign")
        run(sys.executable, source / "sapd/scripts/fetch-fp-engines.py",
            "--cache-dir", deps_cache / "fp-engines",
            "--output", fp_engines_dir)
        run(sys.executable, source / "sapd/scripts/fetch-aoskit.py",
            "--cache-dir", deps_cache / "aoskit",
            "--output", fp_engines_dir)
        shutil.copy2(source / "sapd/org.unixnu.sapd.plist",
                     daemons_dir / "org.unixnu.sapd.plist")
        built_bins.append("unixnu-sapd")

    compat = json.loads((compat_out / "report.json").read_text())
    return {
        "lib_dir": compat_out / "lib",
        "bin_dir": bin_dir,
        "daemons_dir": daemons_dir,
        "binaries": built_bins,
        "compat": compat,
    }


def addon_add(tree, addon, candidate, *directories):
    tree_script(tree, "addon-add-dir.py", addon, candidate, *directories)
    candidate.replace(addon)


def safe_directory(prefix, relative):
    if (not prefix or Path(prefix).is_absolute() or ".." in Path(prefix).parts or
            Path(relative).is_absolute() or ".." in Path(relative).parts):
        raise ValueError(f"invalid runtime stage directory: {prefix} / {relative}")
    return [prefix, relative]


# --- Runtime build --------------------------------------------------------

def runtime(tree, request_path, os_root=None):
    settings = json.loads(request_path.read_text())
    validate(settings)
    if tree != Path(settings["tree"]).resolve(strict=True):
        raise ValueError("runtime request and assembled tree differ")
    device = Path(settings["device"]).resolve(strict=True)
    out = Path(settings["output"]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    seed = Path(settings["data_ramdisk"]).resolve(strict=True)
    pagesize = int(settings["page_size"])
    os.environ["UNIXNU_PAGE_SIZE"] = str(pagesize)
    core_root = unixnu_checkout_root(tree, device, settings)
    deps_cache = core_root / ".cache/apple-auth-deps"

    with tempfile.TemporaryDirectory(prefix="sheng-24A446-", dir=out) as scratch:
        work = Path(scratch)
        checkdir, selfcheck_sha = prepare_selfcheck(work)
        selfcheck = (checkdir / CHECK).read_bytes()
        report = dict(
            wallpapers={},
            selfcheck_sha256=selfcheck_sha,
            service_layout=layout_version(selfcheck),
            temp_observer=temp_observer(selfcheck),
            type_observer=type_observer(selfcheck),
            build=settings["build"],
            account_services="stock",
            installer="stock",
        )
        endpoint = os.environ.get("SHENG_B1_ENDPOINT")
        check(endpoint, "supply the existing sheng B1 display endpoint via SHENG_B1_ENDPOINT")
        extra = work / "extra"
        extra.mkdir()
        display_dir = extra / b1.OVERLAY
        overlays = []
        control_entries = None
        control = settings.get("hardware_runtime")
        if control:
            import sheng_addon
            base = Path(control["root"]).resolve(strict=True)
            paths = json.loads((base / "generated.json").read_text())
            control_addon = Path(paths["gpu_addon"]).resolve(strict=True)
            check(control_addon.parent == base and control_addon.stat().st_size <= 192 << 20,
                  "control runtime path")
            raw = control_addon.read_bytes()
            check(hashlib.sha256(raw).hexdigest() == control["sha256"], "hardware control drift")
            control_entries = sheng_addon.read(raw)
            report["hardware_runtime_sha256"] = control["sha256"]

        with os_mount(settings.get("os_image"), work, os_root) as root:
            version = plistlib.loads(
                (root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
            check(version.get("ProductBuildVersion") == "24A446", "unexpected OS build")
            report["display"] = stage_display(root, Path(endpoint), display_dir)
            plugin_dir = plugin(tree, root, work / "plugin")
            report["graphics"] = json.loads((work / "plugin/sources.json").read_text())

            gpu_extra = []
            for profile in settings["wallpapers"]:
                standard = work / profile
                tree_script(tree, "make-wallpaper-overlay.py", root, standard, profile)
                prefix = wall.SETS[profile] + "-834"
                small = extra / prefix
                report["wallpapers"].update(wall.make_layout(tree, root, profile, standard, small))
                overlays.extend((prefix, small))
                flag = "--wallpaper-floating" if profile.endswith("-floating") else "--wallpaper"
                gpu_extra += [flag, standard]
            candidate = work / "gpuaddon.bin"
            run(sys.executable, tree / "scripts/make-gpu-addon.py", "--publish", "--no-daemon",
                *gpu_extra, candidate, env=dict(os.environ, ADRENO_PLUGIN_DIR=str(plugin_dir)))
            addon = out / "gpuaddon.bin"
            candidate.replace(addon)

            bluetooth_report = None
            if settings.get("bluetooth_tool"):
                bluetooth = work / "bluetooth"
                tool = resolve_tool(device, settings["bluetooth_tool"])
                args = [sys.executable, tool, bluetooth, settings["bluetooth_target"], "--os-root", root]
                if settings.get("bluetooth_component"):
                    args += ["--component", settings["bluetooth_component"]]
                run(*args)
                bluetooth_report = json.loads((bluetooth / "report.json").read_text())
                dirs = []
                for prefix, relative in bluetooth_report["directories"].items():
                    dirs += safe_directory(prefix, relative)
                    dirs[-1] = bluetooth / dirs[-1]
                addon_add(tree, addon, work / "bluetooth-addon.bin", *dirs)
                (out / "bluetooth-service.json").write_bytes((bluetooth / "report.json").read_bytes())

            auth = None
            if settings.get("apple_auth_compat", True):
                auth = build_apple_auth_store(device, work, pagesize, deps_cache)
                addon_add(tree, addon, work / "apple-auth-store-addon.bin",
                          "lib", auth["lib_dir"], "bin", auth["bin_dir"])
                summary = {"binaries": auth["binaries"], "compat": auth["compat"]}
                report["apple_auth_store"] = summary
                report["account_services"] = "apple_auth_store"
                (out / "apple-auth-store.json").write_text(json.dumps(summary, indent=2) + "\n")

            appsync_report = None
            if settings.get("appsync"):
                if (settings.get("target"), settings.get("build")) != ("ios27", "24A446"):
                    raise ValueError("AppSync requires iPadOS 27 build 24A446")
                appsync = work / "appsync"
                run(sys.executable, device / "scripts/build-appsync.py",
                    "--unixnu", core_root,
                    "--os-root", root,
                    "--output", appsync,
                    "--pagesize", str(pagesize))
                appsync_report = json.loads((appsync / "report.json").read_text())
                dirs = [arg for prefix, directory in appsync_report["directories"].items()
                        for arg in safe_directory(prefix, directory)]
                for index in range(1, len(dirs), 2):
                    dirs[index] = appsync / dirs[index]
                addon_add(tree, addon, work / "appsync-addon.bin", *dirs)
                (out / "appsync-service.json").write_bytes((appsync / "report.json").read_bytes())
                report["appsync"] = {
                    "target": appsync_report["target"],
                    "build": appsync_report["build"],
                    "scope": appsync_report["scope"],
                    "dynamic_user_trust": appsync_report["dynamic_user_trust"],
                    "signature_repair": appsync_report["signature_repair"],
                    "files": len(appsync_report["files"]),
                    "system_executables": len(appsync_report["system_executables"]),
                }
                report["installer"] = "appsync"

            check(settings.get("wifi_tool"), "the sheng runtime requires the Wi-Fi builder")
            wifi = work / "wifi"
            run(sys.executable, resolve_tool(device, settings["wifi_tool"]),
                wifi, settings["wifi_target"])
            wifi_report = json.loads((wifi / "report.json").read_text())
            if control_entries is not None:
                mode, data = control_entries["wifi-bin/unixnu-wpa_supplicant"]
                program = wifi / "bin/unixnu-wpa_supplicant"
                check(mode == 0o755 and program.is_file() and not program.is_symlink(),
                      "control Wi-Fi tool")
                program.write_bytes(data)
                program.chmod(mode)
                run("codesign", "--verify", "--strict", program)
            selfcheck_program = wifi / "bin" / CHECK
            check(not selfcheck_program.exists(), "self-check file collision")
            shutil.copyfile(checkdir / CHECK, selfcheck_program)
            selfcheck_program.chmod(0o755)

            merged = work / "merged-daemons"
            merged.mkdir()
            for directory in (wifi / "daemons", auth["daemons_dir"] if auth else None):
                if directory is not None and directory.is_dir():
                    for plist_file in sorted(directory.glob("*.plist")):
                        shutil.copy2(plist_file, merged / plist_file.name)
            check(not (merged / JOB).exists(), "duplicate self-check")
            shutil.copyfile(checkdir / JOB, merged / JOB)

            cache_report = merge_launchd_cache(
                root / "System/Library/xpc/launchd.plist",
                merged,
                wifi / "xpc/launchd.plist",
                settings.get("launchd_job_environment"),
                bluetooth_report.get("launchd_job_overrides") if bluetooth_report else None,
            )
            cache_report.update(sign_launchd_cache(wifi / "xpc/launchd.plist", pagesize=pagesize))
            (out / "wifi-launchd-cache.json").write_text(json.dumps(cache_report, indent=2) + "\n")
            report["jobs"] = cache_report["added_jobs"]

            dirs = [settings.get("wifi_bin_prefix", "wifi-bin"), wifi / "bin",
                    "etc/wifi", wifi / "etc/wifi",
                    wifi_report.get("daemons_prefix", "daemons"), merged,
                    "xpc", wifi / "xpc"]
            if wifi_report.get("firmware_prefix"):
                dirs += [wifi_report["firmware_prefix"], wifi / "firmware"]
            dirs += [b1.OVERLAY, display_dir, *overlays]
            addon_add(tree, addon, work / "wifi-addon.bin", *dirs)
            (out / "wifi-service.json").write_bytes((wifi / "report.json").read_bytes())
            report["staged"] = True

        for tool in settings.get("firmware_tools", []):
            stem = Path(tool).stem
            stage = work / ("firmware-" + stem)
            run(sys.executable, resolve_tool(device, tool), stage)
            staged = json.loads((stage / "report.json").read_text())
            prefix, directory = staged["firmware_prefix"], staged["directory"]
            if (Path(prefix).parts[:1] != ("firmware",) or ".." in Path(prefix).parts or
                    Path(directory).is_absolute() or ".." in Path(directory).parts):
                raise ValueError(f"invalid firmware directory from {tool}")
            addon_add(tree, addon, work / ("firmware-" + stem + "-addon.bin"),
                      prefix, stage / directory)
            (out / ("firmware-" + stem + ".json")).write_bytes((stage / "report.json").read_bytes())

        hashes = addon_hashes(
            addon, work / "addon-verify",
            system_executables=appsync_report["system_executables"] if appsync_report else None,
        ) if addon else []
        original = work / "apple-trust.bundle"
        tree_script(tree, "bundle-ipsw-trust.py", original, *settings["trust_modules"])
        candidate = work / "owner-trust.bundle"
        if hashes:
            tree_script(tree, "trust-append-module.py", original, candidate, *hashes)
        else:
            original.replace(candidate)
        trust = out / "owner-trust.bundle"
        candidate.replace(trust)
        (out / "generated.json").write_text(json.dumps(dict(
            data_ramdisk=str(seed),
            gpu_addon=str(addon),
            trust_cache=str(trust),
        ), indent=2) + "\n")
        receipt(report, out)
        print(f"PASS: sheng runtime ready ({addon.stat().st_size} B addon, {len(hashes)} owner CDHashes, pagesize={pagesize})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", type=Path, default=Path.cwd())
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--request", type=Path)
    mode.add_argument("--os-root", type=Path, help="build only graphics from a mounted 24A446 OS")
    parser.add_argument("--out", type=Path, help="new temporary directory for the standalone build")
    parser.add_argument("--mounted-os", type=Path,
                        help="use a verified read-only J820AP system on a local OS build")
    args = parser.parse_args()
    if args.mounted_os and (not args.request or not os.statvfs(args.mounted_os).f_flag & os.ST_RDONLY):
        parser.error("--mounted-os needs --request and a read-only system mount")
    tree = args.tree.resolve(strict=True)
    if args.request:
        if args.out:
            parser.error("the runtime request already specifies the output directory")
        runtime(tree, args.request.resolve(strict=True), args.mounted_os)
    else:
        if not args.out:
            parser.error("--os-root requires --out")
        print(plugin(tree, args.os_root.resolve(strict=True), args.out.absolute()))


if __name__ == "__main__":
    main()
