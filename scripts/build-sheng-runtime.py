#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use fuxi's NativeMetal packer within the regular sheng 24A446 runtime build."""
import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tarfile
import tempfile
import tomllib

from sheng_graphics import Profile, select
from sheng_graphics.recipe import RUNTIME_METAL, expand

HERE = Path(__file__).resolve().parent
POSTERS = (
    "System/Library/ExtensionKit/Extensions/MercuryPosterExtension.appex",
    "System/Library/ExtensionKit/Extensions/GradientBackgroundPosterExtension.appex",
    "System/Library/ExtensionKit/Extensions/DynamicBackgroundPosterExtension.appex",
    "System/Library/PrivateFrameworks/HelloPosterFramework.framework",
)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    receipt = expand(HERE.parent, source, profile, msl)
    (work / "sources.json").write_text(json.dumps(receipt, indent=2) + "\n")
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
    fuxi = load(HERE / "fuxi/metal.py", "fuxi_metal")
    fuxi.ROOT = work

    def compile_bundle(name, *args):
        if name != "build-native-metal-plugin.py":
            raise ValueError(f"unexpected compiler {name}")
        path = tree / "scripts" / name
        builder = load(path, "sheng_native_metal")
        if select() >= Profile.INTERACTION:
            original_run = builder.run

            def compile_unit(cmd, *pargs, **kwargs):
                return original_run(stable_pm4_command(cmd, source), *pargs, **kwargs)

            builder.run = compile_unit
        if os.environ.get("UNIXNU_IOS_AIR_CACHE", "1") == "1":
            for poster in POSTERS:
                if not any((root / poster).glob("*.metallib")):
                    raise ValueError("missing poster shaders in " + poster)
            builder.CORE_IOS_FRAMEWORK_RELPATHS = tuple(dict.fromkeys(
                (*builder.CORE_IOS_FRAMEWORK_RELPATHS, *POSTERS)))
        saved = sys.argv
        try:
            sys.argv = [str(path), *map(str, args), "--source", str(source)]
            builder.main()
        finally:
            sys.argv = saved

    fuxi.script = compile_bundle
    previous = os.environ.get("UNIXNU_NATIVEMETAL_DIR")
    os.environ["UNIXNU_NATIVEMETAL_DIR"] = str(source)
    try:
        result = fuxi.build_native_metal("ios27", 16384, HERE.parent, root)
    finally:
        if previous is None:
            os.environ.pop("UNIXNU_NATIVEMETAL_DIR", None)
        else:
            os.environ["UNIXNU_NATIVEMETAL_DIR"] = previous
    bundle = result / "NativeAdrenoMetal.bundle"
    if os.environ.get("UNIXNU_IOS_AIR_CACHE", "1") == "1":
        pack = bundle / "air-cache.nmpack"
        with pack.open("rb") as stream:
            if stream.read(8) != b"NMAIRPK1" or pack.stat().st_size <= 32:
                raise ValueError("empty or invalid packed AIR cache")
        if any(bundle.rglob("*.nmir3")):
            raise ValueError("unexpected loose shader files after packing")
    subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
    return result


def runtime(tree, request, os_root=None):
    from tablet_runtime import install, receipt
    settings = json.loads(request.read_text())
    if tree != Path(settings["tree"]).resolve(strict=True):
        raise ValueError("runtime request and assembled tree differ")
    core = load(tree / "scripts/build-boot-runtime.py", "sheng_boot_runtime")
    with tempfile.TemporaryDirectory(prefix="sheng-24A446-") as scratch:
        report = install(core, tree, settings, Path(scratch), plugin, os_root)
        saved = sys.argv
        try:
            sys.argv = [str(core.__file__), "--request", str(request)]
            core.main()
        finally:
            sys.argv = saved
        receipt(report, Path(settings["output"]))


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
