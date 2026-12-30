#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use fuxi's NativeMetal packer within the regular sheng 24A446 runtime build."""
import argparse
import hashlib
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

HERE = Path(__file__).resolve().parent
# Keep the core submodule at the core's own revision. Only this tablet
# runtime tracks the later upstream A740 fixes, including GMEM promotion.
RUNTIME_METAL = "19d7e705ad716b3659908a7bc2eb7536de0b65e0"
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
    patches = [HERE.parent / "patches/tablet-gpu" / name
               for name in ("sheng-functions.patch", "sheng-air.patch", "air-empty-blocks.patch")]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(source.parent.resolve())
    def apply_checked(patch):
        subprocess.run(["git", "apply", "--no-index", "--whitespace=error", patch],
                       cwd=source, env=env, check=True)
        subprocess.run(["git", "apply", "--no-index", "--reverse", "--check", patch],
                       cwd=source, env=env, check=True)
    for patch in patches:
        apply_checked(patch)
    msl = load(HERE / "tablet-graphics/metal_cache.py", "sheng_msl")
    implementation = source / msl.FILE
    implementation.write_text(msl.apply(implementation.read_text()))
    patches.append(msl.PATCH)
    # Narrow A740 specializations of #134 and #147. Keep CPU-visible surfaces
    # and the full display on the tablet layout. Apply to this archive only.
    for name, checksum in (
        ("optional-a740-single-tile.patch", "42cfd54c876a762774899d1897574d8ed304bc8149351a28857cc9f1ee56974f"),
        ("a740-private-sampling.patch", "a95a2d373555c06287a849a4f67faa1d71586d98181b87c4cff32f772a173e31"),
    ):
        patch = HERE.parent / "patches/tablet-gpu" / name
        if hashlib.sha256(patch.read_bytes()).hexdigest() != checksum:
            raise ValueError("unreviewed A740 change: " + name)
        apply_checked(patch)
        patches.append(patch)
    if hashlib.sha256(implementation.read_bytes()).hexdigest() != \
            "65090eff346419b79f8395e2dd25ddb225aff90117904b59d28ea959e1c33642":
        raise ValueError("unexpected A740 private texture implementation")
    # This only changes temporary columns passed to synchronous retirement.
    # The Rust eligibility, fence and generation checks are untouched.
    scratch = HERE / "tablet-graphics/ShengRetireScratch.h"
    retire = HERE.parent / "patches/tablet-gpu/a740-retire-scratch.patch"
    if (hashlib.sha256(scratch.read_bytes()).hexdigest() !=
            "0aa20f0ab34867c1a9b6f73fb1644f8fab7e66517152211200ae4ee2cfaeaa76" or
            hashlib.sha256(retire.read_bytes()).hexdigest() !=
            "5e9f89eaf81da563f6ec2755eec8a1311948c64ce1e92c6b71658bbd194c2dbd"):
        raise ValueError("unreviewed batch retirement change")
    apply_checked(retire)
    with (implementation.parent / scratch.name).open("xb") as out:
        out.write(scratch.read_bytes())
    if hashlib.sha256(implementation.read_bytes()).hexdigest() != \
            "00124768fa6a3086fac09ce4b86813bd004cfb6afec4928c71695585c7726279":
        raise ValueError("unexpected retirement implementation")
    patches.extend((scratch, retire))
    # Kerfand/NativeMetal e682eb81, fuxi/perf-ultimate. Retain the exact
    # collision path. This changes the planner only, not synchronization
    # policy, AIR compatibility, memory ownership or compiler flags.
    first = HERE.parent / "patches/tablet-gpu/fuxi-first-slot.patch"
    batch = source / "rust/metal-plan/src/batch_builder.rs"
    if (hashlib.sha256(first.read_bytes()).hexdigest() !=
            "7d30523b8004622577bcb562d04d514d9fccaeb4adcec7f20c7a5ddc3161f72d" or
            hashlib.sha256(batch.read_bytes()).hexdigest() !=
            "d6501a7f62f137eb8a97304e0f62c7c739d2a962c5c651a6d4336f505cdc4176"):
        raise ValueError("unreviewed pass planner input")
    apply_checked(first)
    if hashlib.sha256(batch.read_bytes()).hexdigest() != \
            "819cdebbe45caa658a4f8584e5d855cfabd831a81cf5a41332d5881eb6480f6c":
        raise ValueError("unexpected pass planner result")
    folded = HERE.parent / "patches/tablet-gpu/sheng-pass-index.patch"
    if hashlib.sha256(folded.read_bytes()).hexdigest() != \
            "3eca5179fd8a46d0adc871dc58f8abeaa79a066085a2b812b13cae0527aade60":
        raise ValueError("unreviewed token indexing change")
    apply_checked(folded)
    if hashlib.sha256(batch.read_bytes()).hexdigest() != \
            "9cadae2e53fa887fc9c467f6562dac84e0dc77a555210895e56d89a7b470cd28":
        raise ValueError("unexpected tablet planner result")
    patches.extend((first, folded))
    # The compositor tracks the same aligned scissors in reusable storage.
    # Check both the extra header and the post-retirement Objective-C++.
    regions = HERE / "tablet-graphics/ShengFetchRegions.h"
    coverage = HERE.parent / "patches/tablet-gpu/sheng-compositor-coverage.patch"
    if (hashlib.sha256(regions.read_bytes()).hexdigest() !=
            "8caf78cd5416eb248be197ffcf9082a5c2765a62d328be22e93b6eca275f2abe" or
            hashlib.sha256(coverage.read_bytes()).hexdigest() !=
            "01a3ab7882c7eeb08481a63d200c74fa385e2c683ee4931a7b76aca34699f13f"):
        raise ValueError("unreviewed compositor region change")
    apply_checked(coverage)
    with (implementation.parent / regions.name).open("xb") as out:
        out.write(regions.read_bytes())
    if hashlib.sha256(implementation.read_bytes()).hexdigest() != \
            "585ae32b093efdd69512629f0496cbdd312006a7ec5701d2e26fc543b83d1a11":
        raise ValueError("unexpected compositor region implementation")
    patches.extend((regions, coverage))
    # The optional AIR cache builds on the exact R22 compositor implementation.
    air = HERE / "tablet-graphics/ShengAirCache.h"
    lru = HERE.parent / "patches/tablet-gpu/fuxi-air-cache.patch"
    if (hashlib.sha256(air.read_bytes()).hexdigest() !=
            "23b66c77b0836108ce504827f8f94fe834cdf3c64c0e6196d70a0777d11a338e" or
            hashlib.sha256(lru.read_bytes()).hexdigest() !=
            "5c6c3906ec41d8948e43ce60b3f7b194102d9cf61647cafe5ba7c8452e4876af"):
        raise ValueError("unreviewed AIR cache change")
    apply_checked(lru)
    with (implementation.parent / air.name).open("xb") as out:
        out.write(air.read_bytes())
    if hashlib.sha256(implementation.read_bytes()).hexdigest() != \
            "17d405cdf3325f2f2c32a19a779742f2c175a035e358211ff201bdfd9405d2fc":
        raise ValueError("unexpected AIR cache implementation")
    patches.extend((air, lru))
    # The compositor uses a private PM4 header and the existing C++ ABI.
    stats = HERE / "tablet-graphics/ShengPassStats.h"
    viewport = HERE.parent / "patches/tablet-gpu/sheng-viewport.patch"
    if (hashlib.sha256(stats.read_bytes()).hexdigest() !=
            "8f3647eedbe80191c80103762d7d51a5f7ad5e832681337c60523b90e2a745e1" or
            hashlib.sha256(viewport.read_bytes()).hexdigest() !=
            "b5505b21c46bbe74ea6f8d4ede39fdd724a50d47666ac2c999f9586a7f2539d0"):
        raise ValueError("unreviewed compositor viewport change")
    apply_checked(viewport)
    with (source / "cpp/pm4-a740/include/pm4_a740" / stats.name).open("xb") as out:
        out.write(stats.read_bytes())
    for name, expected in (
            ("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm",
             "a7d49e7e6621f0626bfab15b55eb15e872628063ac4b3adcc07f4fbe3a371392"),
            ("cpp/pm4-a740/include/pm4_a740/ib_writer.hpp",
             "637e458d00639c4463230304753cf453beef04ae4f58961eafc3cb90e6cadefd"),
            ("cpp/pm4-a740/src/sysmem_3d.cpp",
             "55e92d127daa5624cdd87c6a4a761bdebdfa1ef87c2d1abcf65946e81da4ea6d"),
            ("cpp/pm4-a740/src/emitter.cpp",
             "c7eb8d3d2b63ee1abdf2787f440426d5bf2fbd1c44bf97ce2ee7be553e79ebd2"),
    ):
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != expected:
            raise ValueError("unexpected compositor source: " + name)
    patches.extend((stats, viewport))
    state = HERE.parent / "patches/tablet-gpu/sheng-state.patch"
    if hashlib.sha256(state.read_bytes()).hexdigest() != \
            "a876b120a6fc8f39fce334bd9a276a861f521dcfdeca07de9d6674ca4a5f86bd":
        raise ValueError("unreviewed A740 default state replay")
    apply_checked(state)
    for name, expected in (
            ("cpp/pm4-a740/include/pm4_a740/ib_writer.hpp",
             "2545d0f9924e67efd35586160e66ff0aabc59d89a6fbeb603555d079eda37fb3"),
            ("cpp/pm4-a740/src/sysmem_3d.cpp",
             "7e726f47bb4a11c54701890a4e5cb9c9c61a594cc62f50b13e4c359927cd3c16"),
            ("cpp/pm4-a740/include/pm4_a740/ShengPassStats.h",
             "f8fc35a6be687c9b3f71604852957571a45e37357458791d15fa2ad477923e82"),
            ("cpp/pm4-a740/src/emitter.cpp",
             "9cb3658e3a37533386e222ea5439d4674037ca7d73b8049741d727c6a9077654"),
            ("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm",
             "142bcaa6187c2a81343ea025be5c69826b259f94e3149573c291f76243e181ff"),
    ):
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != expected:
            raise ValueError("unexpected state replay input " + name)
    patches.append(state)
    # A740 overlap ordering (NativeMetal 1a15702d6), then tablet-only
    # compositor packet elision. Keep separate patch and output digests.
    current = HERE.parent / "patches/tablet-gpu/a740-overlap-1a15702.patch"
    if hashlib.sha256(current.read_bytes()).hexdigest() != \
            "656750541ba493a87b84b63866b96e380d5abf567d27e7fa568ee0d3aafcd70d":
        raise ValueError("unexpected patch " + current.name)
    apply_checked(current)
    for name, expected in (
            ("cpp/pm4-a740/src/emitter.cpp",
             "c8c2e8cc4b80b617d46cb6511093b2ee66c5379cb43d96d681ada2d8f4d42357"),
            ("cpp/pm4-a740/tests/pm4_a740_test.cpp",
             "2f9bca928877f32871140ec9ba8c5663a3aeb904fbafb48e81d345530966e46c"),
    ):
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != expected:
            raise ValueError("different R25 compositor source " + name)
    patches.append(current)
    current = HERE.parent / "patches/tablet-gpu/sheng-compose.patch"
    if hashlib.sha256(current.read_bytes()).hexdigest() != \
            "d000c2997ee7349a037f3c7a8e636074b17007914f11d805d72ade7a397742d9":
        raise ValueError("unexpected patch " + current.name)
    apply_checked(current)
    for name, expected in (
            ("cpp/pm4-a740/include/pm4_a740/ShengPassStats.h",
             "21d2790993ae16125315aa7a7ec9c1ae96abcacfb41eb08aa1e928ee889fc98e"),
            ("cpp/pm4-a740/include/pm4_a740/ib_writer.hpp",
             "c3c1b1c0f4760761afe110036f548e756d85e9a7f9c735edc829e49d1c7444cf"),
            ("cpp/pm4-a740/src/emitter.cpp",
             "9a3600e712956d38dadbe19c8b38d755b429cd6a6441221ba5afad0f99c46137"),
            ("cpp/pm4-a740/src/sysmem_3d.cpp",
             "5f1d0f66c0c495ae7aa9a142aaa02552570f0cc124955e599d05279a003e384e"),
            ("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm",
             "b739dd8e79295dfb683f77e00ef15d3ea9152735e9b7c2113b58a3adfcc827be"),
    ):
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != expected:
            raise ValueError("different R25 compositor source " + name)
    patches.append(current)
    ui = os.environ.get("SHENG_R25_UI", "0")
    if ui not in ("0", "1"):
        raise ValueError("SHENG_R25_UI must be 0 or 1")
    rotation = os.environ.get("SHENG_R25_TEXTURES", "0")
    if rotation not in ("0", "1") or (rotation == "1" and ui != "1"):
        raise ValueError("the texture observer requires the UI variant")
    if ui == "1":
        # Optional, offline geometry instrumentation. Keep the performance
        # build byte-for-byte free of UIKit sampling and backdrop switches.
        current = HERE.parent / "patches/tablet-gpu/sheng-ui-geometry.patch"
        if hashlib.sha256(current.read_bytes()).hexdigest() != \
                "ac6cfd88913039c8afe8950cfcaff0b6e34458e3bfc64d732d9fd0561d1b7270":
            raise ValueError("unexpected patch " + current.name)
        apply_checked(current)
        plugin = source / "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"
        if hashlib.sha256(plugin.read_bytes()).hexdigest() != \
                "1b6259c9801e0b65d46a903179ad98f40da313b513ecd319f18323e8aad76173":
            raise ValueError("different UI measurement code")
        patches.append(current)
    if rotation == "1":
        current = HERE.parent / "patches/tablet-gpu/sheng-rotation-g3.patch"
        if hashlib.sha256(current.read_bytes()).hexdigest() != "e2ea65c0a437dd6e237447d801104225be2f8c4192740b51d9f0d1914f17acb4":
            raise ValueError("unexpected patch " + current.name)
        apply_checked(current)
        if hashlib.sha256(plugin.read_bytes()).hexdigest() != "6ad22dc1559b40844e01e174a1f34220d2f519a1d82f89f48182c5b1b2be4b45":
            raise ValueError("different rotated texture observation code")
        patches.append(current)
    use_interaction = os.environ.get("SHENG_R26", "0")
    if use_interaction not in ("0", "1") or (use_interaction == "1" and rotation != "1"):
        raise ValueError("the R26 compositor requires the mounted UI and rotation probes")
    if use_interaction == "1":
        # One implementation shared by the motion and scheduling controls.
        # The original and rotated AIR programs use independent cache keys.
        for name, signature in (
            ("sheng-fs-uv-paired.patch", "0014690b700b7d58e2674c5cf11460dee2d1005f1f6da677952f294a5ccf6b0d"),
            ("a740-barriers.patch", "531889bf4944fcc8c4c792bd08b12956a86bd7f05ac6367619e85bb8358c604b"),
            ("sheng-retained-scissor.patch", "7d603eae09f83750b5615d6b577d1218fd87f2e5f5970865f23065931894a5c3"),
            ("sheng-paired-clone.patch", "de1217ec018e2dfd0673d6c80bd2f434162a2ab4ec662a3d2103b7e304bece7f"),
        ):
            patch = HERE.parent / "patches/tablet-gpu" / name
            if hashlib.sha256(patch.read_bytes()).hexdigest() != signature:
                raise ValueError("unreviewed R26 patch " + name)
            apply_checked(patch)
            patches.append(patch)
        for relative, signature in (
            ("cpp/air-to-nir/include/air_to_nir/air_to_nir.hpp", "667cdb5a0a1c173ac14f474408b281675166b43cf8d0497ab4baf0913f8f26c6"),
            ("cpp/air-to-nir/include/air_to_nir/air_to_nir_cabi.h", "89bff516896e0fcc4653dfea080604ffdb80ae6f4c49bad1add05fcf445ad455"),
            ("cpp/air-to-nir/src/air_cache.cpp", "8956d64ff564c84a976e75b561a01cff5888c68d4e15ef09445967e416a46981"),
            ("cpp/air-to-nir/src/air_to_nir.cpp", "3b40d106a324fa474c9724b75923fee581634f765a40a2228d3dc5490c19fd6f"),
            ("cpp/air-to-nir/src/air_to_nir_cabi.cpp", "d4a7b64cb5f717dd313d6e8ee7c0fcd83deb01647068c11018a62d837a8e7130"),
            ("cpp/pm4-a740/src/ib_writer.cpp", "bbdc700dbc235dc1e4af86cb1d2343f7b2e41631b5a037dc80809eef7414a163"),
            ("cpp/pm4-a740/src/sysmem_3d.cpp", "ae4cd9112742990297af84d8bb2370d26c3b0397c6f062ebb0e2976237fb3645"),
            ("cpp/pm4-a740/tests/pm4_a740_test.cpp", "4ea29cf099fdb7f7580f49c9622744bd538758918db5aef7d1afe9305e9eb51b"),
            ("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm", "a19464e29b9c47e72f416e6ad3e443d1c36cf8bfd9b5c88268a8130014d2d505"),
            ("objc/NativeAdrenoMetalV2/tests/nmv2_objc_runtime_test.mm", "8d86fb0bbf6d2c1d495c51e41329aa1c2f84cbece96c4065f59327b14375494d"),
        ):
            if hashlib.sha256((source / relative).read_bytes()).hexdigest() != signature:
                raise ValueError("different R26 source " + relative)
    use_portrait = os.environ.get("SHENG_R26D", "0")
    if use_portrait not in ("0", "1") or (use_portrait == "1" and use_interaction != "1"):
        raise ValueError("R26D requires the R26 compositor")
    if use_portrait == "1":
        # Keep the original R26 byte-for-byte reproducible. Never apply a
        # later stage directly to upstream or to a locally edited compiler.
        for name, signature in (
            ("sheng-fs-uv-r26mix.patch", "dd76eff3bbdd9ca333e0833aa28ab59136f2567daf8f0b9528f9938375add609"),
            ("sheng-fs-uv-r26query.patch", "83f765f907dab8c538fecc8af55298d6f2a3c305b71aa83afc8e0e1b6f2096af"),
            ("sheng-fs-uv-r26rim.patch", "20011236175935dcc0ff8dfb8df7c5c41c5f4607dfafd127556407fd22ceb160"),
            ("sheng-fs-uv-r26fixed.patch", "12513385a7fdb0df40a16e417e4ddf4fa635fc78f39757d13576c9b54f193911"),
            ("sheng-fs-uv-r26emit.patch", "09af5417619ceccb394caa8ac16d24ab0ea88b46b745c6fea27f0b02af797ea5"),
        ):
            patch = HERE.parent / "patches/tablet-gpu" / name
            if hashlib.sha256(patch.read_bytes()).hexdigest() != signature:
                raise ValueError("unreviewed R26D patch " + name)
            apply_checked(patch)
            patches.append(patch)
        for relative, signature in (
            ("cpp/air-to-nir/include/air_to_nir/air_to_nir_cabi.h", "69a2495365c85ad81e5b1790e9eb05c75c8e1ff6c1e37053d5e1422a90e4e00a"),
            ("cpp/air-to-nir/src/air_to_nir.cpp", "14294048ed33c8c3302417268d1ae74a55088fb2c8b334435723956dc0ae7349"),
            ("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm", "f2c3efbe2f0d9b70794a88588171ca604b2a148a06c793469813d3be2575ed8d"),
        ):
            if hashlib.sha256((source / relative).read_bytes()).hexdigest() != signature:
                raise ValueError("different R26D source " + relative)
    edge = os.environ.get("SHENG_R26E", "0")
    if edge not in ("0", "1") or (edge == "1" and use_portrait != "1"):
        raise ValueError("R26E requires R26D")
    if edge == "1":
        patch = HERE.parent / "patches/tablet-gpu/sheng-fs-uv-r26edge.patch"
        if hashlib.sha256(patch.read_bytes()).hexdigest() != "e6734a14ab8d0c0913cbb6b0c6731ee8a7a7550b80a370eccc7e109f2662e891":
            raise ValueError("unreviewed R26E transition patch")
        apply_checked(patch)
        patches.append(patch)
        unit = source / "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"
        if hashlib.sha256(unit.read_bytes()).hexdigest() != "12ab66ef7ef42aa1b33ad6bc2f8cfcae23d2ea15cd8909383d244a8d4d91e409":
            raise ValueError("different R26E source")
    (source / ".driver-rev").write_text(pin + "\n")
    receipt = dict(original=pin, patches={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                          for p in patches})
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
        if os.environ.get("SHENG_R26") == "1":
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
    settings = json.loads(request.read_text())
    if tree != Path(settings["tree"]).resolve(strict=True):
        raise ValueError("runtime request and assembled tree differ")

    # The core builder changes sys.path. Keep the board modules together,
    # including when this entry point is loaded with runpy or isolated Python.
    saved_path, saved_argv = sys.path[:], sys.argv
    try:
        core = load(tree / "scripts/build-boot-runtime.py", "sheng_boot_runtime")
        sys.path.insert(0, str(HERE))
        import tablet_runtime as tablet

        for name in ("tablet_runtime", "tablet_validation", "tablet_display", "tablet_appinst",
                     "appinst_policy", "tablet_wallpaper"):
            module = sys.modules.get(name)
            if module is None or Path(module.__file__).resolve() != (HERE / (name + ".py")).resolve():
                raise ImportError(f"Expected sheng module {name} from {HERE}")

        with tempfile.TemporaryDirectory(prefix="sheng-24A446-") as scratch:
            report = tablet.install(core, tree, settings, Path(scratch), plugin, os_root)
            sys.argv = [str(core.__file__), "--request", str(request)]
            core.main()
            tablet.receipt(report, Path(settings["output"]))
    finally:
        sys.argv = saved_argv
        sys.path[:] = saved_path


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
