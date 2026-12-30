#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the exact sheng selector against host Mesa. No tablet or private shader input."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("native_metal", type=Path)
    ap.add_argument("tree", type=Path, help="UniXNU tree with the Mesa host archives")
    args = ap.parse_args()
    source, tree = args.native_metal.resolve(), args.tree.resolve()
    air = source / "cpp/air-to-nir"
    mesa, build = tree / ".cache/mesa-work", tree / "build/mesa-compiler-host"
    cpp = (air / "src/air_to_nir.cpp").read_text()

    def block(start):
        i = cpp.index(start)
        return cpp[i:cpp.index("\n};", i)+3] + "\n"

    recipe = (tree / "scripts/build-native-metal-plugin.py").read_text()
    inputs = recipe.split("MESA_COMPILER_ARCHIVES = (", 1)[1].split("\n)", 1)[0]
    libs = [build / name for name in re.findall(r"'([^']+[.]a)'", inputs)]
    if not libs or not all(lib.is_file() and build in lib.resolve().parents for lib in libs):
        raise ValueError("missing local Mesa static libraries")
    with tempfile.TemporaryDirectory(prefix="r26-nir-") as tmp:
        out = Path(tmp)
        (out / "scratch").mkdir()
        (out / "scratch/models.inc").write_text("".join(
            block(x) for x in ("enum class PtrKind", "struct PointerRef {", "struct AirVal {")))
        (out / "nir.inc").write_text(block("struct ShengFSUV {"))
        common = ["xcrun", "--sdk", "macosx", "clang++", "-std=c++20", "-O1",
                  "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                  "-fno-sanitize-recover=all", "-DSHENG_TEST_RIM=1", "-DNM_AIR_HAS_MESA=1",
                  "-DHAVE_FUNC_ATTRIBUTE_PACKED=1", "-DUTIL_ARCH_LITTLE_ENDIAN=1",
                  "-DUTIL_ARCH_BIG_ENDIAN=0", "-DHAVE_PTHREAD=1", "-DHAVE_TIMESPEC_GET=1",
                  "-DHAVE_STRUCT_TIMESPEC=1", "-I", out, "-I", source / "schema/include",
                  "-I", air / "include", "-I", air / "src"]
        for base, paths in ((mesa, "include src src/compiler src/compiler/nir src/compiler/spirv "
                                  "src/freedreno src/freedreno/common src/freedreno/ir3"),
                            (build, "src src/compiler src/compiler/nir src/compiler/spirv src/freedreno/ir3 "
                                   "src/freedreno/isa")):
            for p in paths.split():
                common.extend(("-isystem", base / p))
        subprocess.run([*common, HERE / "nir_test.cpp", *libs, "-lpthread", "-lz", "-o", out / "test"],
                       timeout=100, check=True)
        subprocess.run([out / "test"], check=True, timeout=90)


if __name__ == "__main__":
    main()
