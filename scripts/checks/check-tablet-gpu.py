#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the sheng GPU policy, component pins, optional staged tree and plugin metadata.

The default check is a host-only replay. --pm4 also tests the optional overlay
in a temporary directory. No download, hardware access or signing steps.
"""
import argparse
import json
import os
import re
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import tomllib

DEVICE = Path(__file__).resolve().parents[2]
TESTS = DEVICE / "tests/tablet-gpu"
PREP = runpy.run_path(str(DEVICE / "scripts/prepare/prepare-tablet-gpu-138.py"))
require, digest = PREP["require"], PREP["digest"]
METAL = PREP["BASE"]
RUNTIME = "19d7e705ad716b3659908a7bc2eb7536de0b65e0"
ADRENO = "9bf9160945029173f2c64a688f8caed8d74927c5"
CORE = "e839161d2405ef2fcb4bea26ba72e6203aabc1bf"
# Both pinned references have the same GPU contract checked below.
REFERENCE = runpy.run_path(str(DEVICE / "scripts/fuxi/alignment.py"))
GPU_REFERENCES = {REFERENCE["SOURCE"], REFERENCE["GPU_BASELINE"]}
FUXI_METAL = "13fdbead63070f54d7f0a95dfbbac80874fc1c81"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def section(path):
    with path.open("rb") as f:
        return tomllib.load(f)


def checkout(root, revision):
    require(git(root, "rev-parse", "HEAD") == revision, f"unexpected revision of {root.name}")
    require(not git(root, "diff", "--name-only", "HEAD", "--"), f"{root.name} has modified tracked files")


def verify_targets(probe):
    # Run the actual conditional source through Clang with the board target triples.
    selector = probe[probe.index("// Only the iPadOS 27 board uses"):probe.index("constexpr unsigned kGpuSpanMax =")]
    blocks = re.findall(r"^#if !?SHENG_IPADOS27_GPU_SPAN\n.*?^#endif$", probe, re.M | re.S)
    require(len(blocks) == 3, "missing a target guard on the GPU span")
    source = selector + "\n".join(blocks)
    for target, platform, expect in [
            ("ios17.0", "IOS", False), ("ios26.0", "IOS", False),
            ("ios27.0.0", "IOS", True), ("ios27.3", "IOS", True),
            ("ios28.0", "IOS", False), ("macos27.3", "OSX", False)]:
        args = ["clang++", "-E", "-P", "-nostdinc", "-isysroot", "/", "-x", "c++",
                "--target=arm64e-apple-" + target,
                "-DXNU_TARGET_OS_" + platform + "=1", "-"]
        out = subprocess.check_output(args, input=source, text=True)
        for name in ("span_init(", "span_reset(", "span_record("):
            require((name in out) == expect, f"unexpected {name} for {target}")
        require(("spanBusy[spanAt]" in out) != expect, f"wrong legacy path for {target}")
    print("PASS: iPadOS 27 span selected. iOS 17, 26, 28 and macOS 27 retain original arithmetic")


def policy(work):
    board = section(DEVICE / "board.toml")
    require(board["board"]["name"] == "sheng" and board["board"]["soc"] == "SM8550", "wrong tablet")
    rt = board["payload"]["runtime"]
    require((rt["gpu_backend"], rt["target"], rt["build"], board["arch"]["page_size"])
            == ("native", "ios27", "24A446", 16384), "unexpected iPadOS GPU backend, build or page size")
    components = board["components"]["include"]
    require(all(c in components for c in ("NativeMetal", "Adreno740")), "missing iPadOS GPU component")
    argv = board["payload"]["kernel_args"]
    for arg in ("gpu-power=9", "gpu-metal=1", "gpu-dcvs=1", "gpu-addon=1", "gpu-owned-coherent=1",
                "fb-gpu=1", "fb-bgra=1", "dpu-scanout=2", "vsync=120", "vsync-fixed=0", "dpu-vblank=1", "build-tag=dual-r25"):
        require([a for a in argv if a.partition("=")[0] == arg.partition("=")[0]] == [arg], f"check {arg}")
    require(not any(a.startswith(("fuxi-canvas=", "tu-cb=")) for a in argv), "incompatible GPU arguments")
    pins = section(DEVICE / "configs/companion-pins.toml")["companion"]
    require(pins["unixnu"]["commit"] == CORE and pins["nativemetal"]["commit"] == METAL, "companion pin changed")
    probe = (DEVICE / "package/GpuPowerProbe.cpp").read_text()
    verify_targets(probe)
    # A complete sleep and a brief quiesce have independent reset sites.
    reset = "sheng_gpu_dcvs_span_reset(&dcvsSpan);"
    wake = probe.index("if (wasSleeping) {", probe.index("sheng_gpu_dcvs_span_init(&dcvsSpan, span);"))
    wait = probe.index("(void)waitForGpuDemand(", wake)
    resync = probe.index("if (sheng_interaction::syncLevel(", wait)
    sample = probe.index("const uint64_t busy = gpuBusyTicks()", resync)
    require(probe.count(reset) == 2 and probe[wake:wait].count(reset) == 1
            and probe[resync:sample].count(reset) == 1,
            "expected one DCVS reset on wake and one in R26 level resync")
    for snippet in ("sheng_gpu_dcvs_span_init(&dcvsSpan, span);",
                    "sheng_gpu_dcvs_span_record(&dcvsSpan, busyNs, ns, kGpuMHz[cur], active);",
                    "const uint64_t need = spanSample.need_mhz;", "sheng_gpu_busy_pm, spanSample.busy_pm,"):
        require(probe.count(snippet) == 1, "check DCVS integration: " + snippet)
    out = work / "dcvs"
    subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", str(DEVICE / "package"), str(TESTS / "dcvs.cpp"),
                    "-o", str(out)], check=True, cwd=work, env=dict(os.environ, TMPDIR=str(work)))
    subprocess.run([str(out)], check=True, cwd=work)


def components(root):
    require(git(root, "rev-parse", "HEAD") == CORE, "unexpected UniXNU core")
    for name, revision in [("NativeMetal", METAL), ("Adreno740", ADRENO)]:
        require(git(root, "rev-parse", f"HEAD:drivers/{name}") == revision, f"wrong {name} gitlink")
        checkout(root / "drivers" / name, revision)
    base = root / "drivers/NativeMetal"
    require(digest(base / PREP["PATH"]) == PREP["PRE"], "unexpected PM4 source")
    selected = os.environ.get("NATIVE_METAL_DIR") or os.environ.get("UNIXNU_NATIVEMETAL_DIR")
    if selected:
        checkout(Path(selected), METAL)
        require(digest(Path(selected) / PREP["PATH"]) == PREP["PRE"], "different emitter selected by environment")
    print("PASS: UniXNU gitlinks, source revisions and default PM4 emitter")
    return base


def tree(stage):
    for name, revision in (("NativeMetal", METAL), ("Adreno740", ADRENO)):
        checkout(stage / "drivers" / name, revision)
    for name in ("GpuPowerProbe.cpp", "GpuDcvsPolicy.h"):
        require(digest(stage / "kits/sheng" / name) == digest(DEVICE / "package" / name), f"stale staged {name}")
    print("PASS: staged GPU sources and tablet DCVS inputs")


def upstream(fuxi):
    require(git(fuxi, "rev-parse", "HEAD") in GPU_REFERENCES, "unexpected fuxi revision")
    require(git(fuxi, "rev-parse", "HEAD:drivers/NativeMetal") == FUXI_METAL, "unexpected fuxi gitlink")
    source = git(fuxi, "show", "HEAD:package/GpuDcvsPolicy.h")
    first = source.index("typedef struct {\n    uint64_t busy[SHENG_GPU_SPAN_MAX]")
    last = source.index("static inline void sheng_gpu_dcvs_set_cpuss_thermal_cap", first)
    require(source[first:last] in (DEVICE / "package/GpuDcvsPolicy.h").read_text(), "fuxi span helper differs")
    print("PASS: fuxi pin and verbatim rolling-sample helper")


def check_bundle(folder, comparison):
    meta = json.loads((folder / "gpu-build.json").read_text())
    expected = {"driver_rev": PREP["VARIANT"] if comparison else RUNTIME, "backend": "native_adreno740",
                "driver": "NativeAdrenoMetalV2", "target": "ios27", "page_size": 16384,
                "m2v_runtime": False, "turnip_runtime": False}
    for k, v in expected.items():
        require(type(meta.get(k)) is type(v) and meta[k] == v, f"unexpected GPU metadata: {k}")
    binary = folder / "NativeAdrenoMetal"
    require(binary.is_file() and binary.stat().st_size > 0, "missing NativeAdrenoMetal")
    print("PASS: plugin metadata and binary presence. SHA-256", digest(binary))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--unixnu", type=Path, help="companion checkout including the two driver submodules")
    p.add_argument("--tree", type=Path, help="generated sheng_ipados27/tree")
    p.add_argument("--fuxi", type=Path, help="optional local reference checkout")
    p.add_argument("--pm4", action="store_true", help="also compile and compare the upstream PM4 host fixtures")
    p.add_argument("--bundle", type=Path, help="optional built iOS NativeAdrenoMetal.bundle")
    p.add_argument("--comparison-bundle", action="store_true", help="expect PR 138 in the supplied bundle only")
    args = p.parse_args()
    if args.pm4 and not args.unixnu:
        p.error("--pm4 needs --unixnu")
    if args.comparison_bundle and not args.bundle:
        p.error("--comparison-bundle needs --bundle")
    with TemporaryDirectory(prefix="tablet-gpu-") as td:
        work = Path(td)
        policy(work)
        if args.unixnu:
            metal = components(args.unixnu.resolve())
        if args.tree:
            tree(args.tree.resolve())
        if args.fuxi:
            upstream(args.fuxi.resolve())
        if args.bundle:
            check_bundle(args.bundle, args.comparison_bundle)
        if args.pm4:
            copy = work / "NativeMetal-138"
            PREP["prepare"](metal, copy)
            runpy.run_path(str(TESTS / "pm4.py"))["pm4"](metal, copy, work)
            print("PASS: both upstream PM4 suites and 5 x 60 paired routing cases")
            print("Default cases changed: 0. Isolated promotion: 6 UBWC CLEAR cases (12/16/32 draws).")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"GPU check failed: {error}")
