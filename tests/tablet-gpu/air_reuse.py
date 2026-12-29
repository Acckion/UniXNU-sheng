#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the R22C cache against the actual AIR pack. No device or Metal driver."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
AIR = Path("cpp/air-to-nir")
INPUTS = {
    AIR/"src/air_to_nir_cabi.cpp": "c92e868068aad01067287ac6d3f0e6be823f9897bee19b00b99aae83d5ad5161",
    AIR/"src/air_cache.cpp": "752b21a27ff96a9de80bf9371a4a43eb93db94af261aaa9c146d302d45ea971a",
    AIR/"src/mtlb_parser.cpp": "9e404fe89585c189deec06bb422d46b4490a3c332b219d37237dfd7299326216",
    AIR/"tests/test_air_cache.cpp": "f56b5d703051e5e23e0fc34b7e1241909f503064ea950c3a33c83110ba398011",
    Path("objc/NativeAdrenoMetalV2/ShengAirCache.h"):
        "23b66c77b0836108ce504827f8f94fe834cdf3c64c0e6196d70a0777d11a338e",
    Path("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"):
        "17d405cdf3325f2f2c32a19a779742f2c175a035e358211ff201bdfd9405d2fc",
}
PACK = "73d3fdbf1c331f98d08eef1d61a681748254236c84df98e655a801588ef123bf"


def cut(text, first, last):
    i = text.index(first)
    return text[i:text.index(last, i)]


def function(text, name):
    return cut(text, name, "\n}") + "\n}\n"


def source(tree):
    cabi = (tree/AIR/"src/air_to_nir_cabi.cpp").read_text()
    suite = (tree/AIR/"tests/test_air_cache.cpp").read_text()
    cpp = "".join("#include <" + h + ">\n" for h in
                  "array string cassert atomic thread mutex chrono algorithm".split())
    cpp += suite[:suite.index("namespace {")]
    cpp += function(suite, "bool compare_shaders_exact(")
    cpp += "namespace {\n" + cut(cabi, "bool alias_rt_disabled()", "char *dup_string") + "\n}\n"
    cpp += function(cabi, "const char *nm_air_compiler_revision(")
    cpp += cut(cabi, "NmAirStatus nm_air_shader_clone(", "NmAirStatus nm_air_link_vs_fs(")
    cpp += """
#ifdef SHENG_TEST_OOM
static bool failClone = false;
static NmAirStatus cloneOrFail(const NmAirCompiledShader *src, NmAirCompiledShader *dst) {
    return failClone ? NM_AIR_ERR_OUT_OF_MEMORY : nm_air_shader_clone(src, dst);
}
#define nm_air_shader_clone cloneOrFail
#endif
#include "ShengAirCache.h"
"""
    return cpp + (HERE/"air_reuse.inc").read_text()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tree", type=Path)
    ap.add_argument("pack", type=Path)
    ap.add_argument("--sanitize", choices=["address", "thread"])
    args = ap.parse_args()
    tree, pack = args.tree.resolve(), args.pack.resolve()
    for path, digest in [(tree/p, h) for p, h in INPUTS.items()] + [(pack, PACK)]:
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        if (path == tree / "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm" and
                observed in ("a7d49e7e6621f0626bfab15b55eb15e872628063ac4b3adcc07f4fbe3a371392",
                             "142bcaa6187c2a81343ea025be5c69826b259f94e3149573c291f76243e181ff")):
            continue
        if observed != digest:
            raise ValueError(f"Unexpected input {path.name}")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NM_", "NATIVE_METAL_"))}
    flags = ["-O3"]
    if args.sanitize:
        sanitizer = "address,undefined" if args.sanitize == "address" else "thread"
        flags = ["-O1", "-g", "-DSHENG_TEST_OOM", "-fsanitize="+sanitizer, "-fno-sanitize-recover=all"]
        env["TSAN_OPTIONS"] = "halt_on_error=1"
    with tempfile.TemporaryDirectory(prefix="sheng-air-") as work:
        Path(work, "check.cpp").write_text(source(tree))
        subprocess.run(["clang++", "-std=c++20", "-Werror", "-Wl,-dead_strip", *flags,
                        "-I", tree/AIR/"include", "-I", tree/"schema/include",
                        "-I", tree/AIR/"src", "-I", tree/"objc/NativeAdrenoMetalV2", "check.cpp",
                        tree/AIR/"src/air_cache.cpp", tree/AIR/"src/mtlb_parser.cpp", "-o", "check"],
                       cwd=work, env=env, check=True)
        rows = subprocess.check_output(["./check", pack, "0" if args.sanitize else "15"],
                                       cwd=work, env=env, text=True).splitlines()
    if rows[-1] != "ok":
        raise RuntimeError("incomplete run")
    seed, raw, charge = map(int, rows[0].split()[1:])
    hits, misses, purges = map(int, rows[-2].split()[1:])
    result = dict(kind="host A740 shader replay, no GPU execution", sanitizer=args.sanitize,
                  pack=PACK, copied=seed, ir3_bytes=raw, accounted_bytes=charge,
                  limits_checked=True, concurrent=dict(hits=hits, misses=misses, purges=purges))
    if not args.sanitize:
        records = [[int(r.split()[2]) for r in rows if r.startswith(f"time {i} ")] for i in range(3)]
        if any(len(r) != 15 for r in records):
            raise RuntimeError("missing benchmark block")
        names = ["pack", "hit", "pack_and_insert"]
        result["ns_per_load"] = {k: dict(median=statistics.median(v), blocks=v)
                                 for k, v in zip(names, records)}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
