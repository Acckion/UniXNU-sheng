#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile sheng's actual GLES selector, NativeMetal cache and a public EAGL test client.

All generated files stay in a temporary directory. No device or network access.
"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import plistlib
import re
import runpy
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
DEVICE = HERE.parents[1]
TESTS = DEVICE / "tests/tablet-graphics"
CACHE = runpy.run_path(str(HERE / "metal_cache.py"))
MM = CACHE["FILE"]
# Both pinned references have the same GPU contract checked below.
REFERENCE = runpy.run_path(str(DEVICE / "scripts/fuxi/alignment.py"))
GPU_REFERENCES = {REFERENCE["SOURCE"], REFERENCE["GPU_BASELINE"]}
BRIDGE = [
    'accelerator->setProperty("IOGLESBundleName", "AppleMetalGLRenderer");',
    'accelerator->setProperty("IOGLESMetalBundleName", "AppleMetalGLRenderer");',
    'accelerator->setProperty("IOGLESDefaultUseMetal", kOSBooleanTrue);',
]
LEGACY = 'accelerator->setProperty("IOGLBundleName", "AppleMetalOpenGLRenderer");'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(work, *args, stdin=None):
    result = subprocess.run(args, cwd=work, env=dict(os.environ, TMPDIR=str(work)), input=stdin,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode})\n{result.stderr[-2200:]}\n{result.stdout[-800:]}")
    return result.stdout


def check_gles(work, ref):
    probe = (DEVICE / "package/GpuPowerProbe.cpp").read_text()
    if ref:
        revision = run(work, "git", "-C", ref, "rev-parse", "HEAD").strip()
        require(revision in GPU_REFERENCES, "unexpected fuxi revision")
        reference = run(work, "git", "-C", ref, "show", "HEAD:package/GpuPowerProbe.cpp")
        for prop in BRIDGE:
            require(reference.count(prop) == 1, "fuxi GLES property changed")
    start = probe.index('accelerator->setProperty("MetalPluginClassName",')
    end = probe.index(LEGACY, start) + len(LEGACY)
    fragment = probe[start:end]
    for prop in BRIDGE:
        require(probe.count(prop) == 1, f"expected a single {prop}")
    for target, platform, enabled in [
            ("ios17.0", "IOS", False), ("ios26.0", "IOS", False), ("ios27.0", "IOS", True),
            ("ios27.3", "IOS", True), ("ios28.0", "IOS", False), ("macos27.3", "OSX", False)]:
        out = run(work, "clang++", "-E", "-P", "-nostdinc", "-isysroot", "/", "-x", "c++",
                  "--target=arm64e-apple-" + target, "-DXNU_TARGET_OS_" + platform + "=1",
                  "-", stdin=fragment)
        require(LEGACY in out, "original renderer property lost")
        require(all((prop in out) == enabled for prop in BRIDGE), f"wrong GLES properties for {target}")
    print("PASS: GLES properties confined to iPadOS 27. Legacy renderer retained on all six targets.")


def check_os(root):
    lib = root / "System/Library"
    version = plistlib.loads((lib / "CoreServices/SystemVersion.plist").read_bytes())
    require(version["ProductBuildVersion"] == "24A446", "expected 24A446")
    require((lib / "Frameworks/OpenGLES.framework").is_dir(), "missing OpenGLES framework")
    shader = lib / "Extensions/AppleMetalGLRenderer.bundle/default.metallib"
    require(shader.is_file() and shader.stat().st_size > 0, "no GLES renderer shader resource")
    print("PASS: 24A446 OpenGLES framework directory and AppleMetalGLRenderer default.metallib")
    for name in ("Frameworks/WebKit.framework", "PrivateFrameworks/WebGPU.framework"):
        entry = lib / name
        status = ("directory present" if entry.is_dir() else
                  "unresolved link on this mount" if entry.is_symlink() else "absent on this mount")
        print(f"INFO: {entry.name} {status}")


def cache_test(work, source):
    start = source.index("static NSString *nm_v2_msl_cache_path_and_digest(")
    end = source.index("static NSString *nm_v2_msl_cache_path(", start)
    (work / "cache.inc").write_text(source[start:end])
    start = source.index("        // If Clang failed while using a read-only shared -fmodules-cache-path")
    end = source.index("        if (metallib && metallib.length >= 4u)", start)
    (work / "retry.inc").write_text(source[start:end])
    binary = work / "cache"
    run(work, "clang++", "-std=c++20", "-fobjc-arc", "-Wall", "-Wextra", "-Werror",
        "-Wno-deprecated-declarations", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
        "-I", work, TESTS / "cache.mm", "-framework", "Foundation", "-o", binary)
    print(run(work, binary).strip())


def compile_ios(work, unixnu, native, source):
    sdk = run(work, "xcrun", "--sdk", "iphoneos", "--show-sdk-path").strip()
    flags = ["-target", "arm64e-apple-ios27.0", "-isysroot", sdk, "-fobjc-arc",
             "-Wno-deprecated-declarations", "-fmodules-cache-path=" + str(work / "modules")]
    run(work, "xcrun", "clang", *flags, "-Wall", "-Wextra", "-Werror",
        "-c", TESTS / "gles.m", "-o", work / "gles.o")
    print("PASS: iOS 27 EAGL ES 2/3 readback client compiled for arm64e")
    if unixnu:
        directory = native / MM.parent
        candidate = work / MM.name
        candidate.write_text(source)
        obj = work / "NativeAdrenoMetalV2.o"
        run(work, "xcrun", "clang++", *flags, "-std=c++20", "-O2", "-g",
            "-I", unixnu / "drivers/Adreno740", "-I", unixnu / "drivers/GopFramebuffer",
            "-I", native / "schema/include", "-I", directory, "-I", native / "cpp/air-to-nir/include",
            "-c", candidate, "-o", obj)
        symbols = run(work, "nm", obj)
        require("nm_v2_msl_mem_cache" in symbols and "NMV2MslMemCache5store" in symbols,
                "compiler did not include the cache in the plugin object")
        print("PASS: NativeAdrenoMetalV2.mm compiled with the actual MSL cache, arm64e iOS 27")


def check_web(work):
    html = (TESTS / "web.html").read_text()
    script = html.split("<script>")[1].split("</script>")[0]
    run(work, "node", "--check", "-", stdin=script)
    stages = re.findall(r"(vertex|fragment)[12]: `(.*?)`", script, re.S)
    require(len(stages) == 4, "missing WebGL shader fixture")
    for stage, glsl in stages:
        run(work, "glslangValidator", "--stdin", "-S", stage[:4], stdin=glsl)
    print("PASS: JavaScript syntax and four GLSL ES stages. WebGPU and draw calls require a browser.")


def check_cache(native):
    require(sha256(CACHE["PATCH"].read_bytes()).hexdigest() == CACHE["PATCH_HASH"],
            "unexpected NativeMetal patch")
    text = (native / MM).read_text()
    digest = sha256(text.encode()).hexdigest()
    if digest in CACHE["SOURCES"]:
        output = CACHE["apply"](text)
    else:
        require(digest in CACHE["SOURCES"].values(), "unexpected NativeMetal source")
        output = text
    for changed in (output, text + " "):
        try:
            CACHE["apply"](changed)
        except ValueError:
            continue
        raise ValueError("cache patch accepted an unexpected or already patched input")
    print("PASS: reviewed source, drift and duplicate patch checks. Output", sha256(output.encode()).hexdigest())
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-metal", type=Path, required=True, help="pinned NativeMetal or reviewed build copy")
    parser.add_argument("--unixnu", type=Path, help="also compile the complete driver translation unit")
    parser.add_argument("--fuxi", type=Path, help="compare the original property setters against this device checkout")
    parser.add_argument("--os-root", type=Path, help="inspect only the specified mounted OS resources and version")
    parser.add_argument("--web", action="store_true", help="check test page with Node and glslangValidator")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="sheng-graphics-") as tmp:
        work = Path(tmp)
        check_gles(work, args.fuxi.resolve() if args.fuxi else None)
        if args.os_root:
            check_os(args.os_root.resolve())
        if args.web:
            check_web(work)
        native = args.native_metal.resolve()
        source = check_cache(native)
        cache_test(work, source)
        compile_ios(work, args.unixnu.resolve() if args.unixnu else None, native, source)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as err:
        raise SystemExit(f"Graphics check failed: {err}")
