#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the pinned encoder regions against a tile oracle and real A740 PM4 output."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from pm4 import FLAGS, run

HERE = Path(__file__).resolve().parent
MM = "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"
BEFORE = "00124768fa6a3086fac09ce4b86813bd004cfb6afec4928c71695585c7726279"
AFTER = "585ae32b093efdd69512629f0496cbdd312006a7ec5701d2e26fc543b83d1a11"
CACHE = "17d405cdf3325f2f2c32a19a779742f2c175a035e358211ff201bdfd9405d2fc"
STATE = "142bcaa6187c2a81343ea025be5c69826b259f94e3149573c291f76243e181ff"
VIEWPORT = "a7d49e7e6621f0626bfab15b55eb15e872628063ac4b3adcc07f4fbe3a371392"
SUITE = "ae4a38a88f73f632353c8dd3a7150d4d91b2ea49f5e60187db5ebf3d2b5c38ef"
EMITTER = "7dc31dbe107203fa6282121966cd197b8b4d6840cbc8bb6ded5cee2cbfcc5e6a"


def checked(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"unexpected input {path.name}")
    return path.read_text()


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start)]


def adapter(source, name):
    before = name == "Old"
    fields = section(source, "    BOOL _hasDrawnInPass;\n    // " +
                     ("Tile-aligned" if before else "Dirty rectangles"), "    BOOL _ended;")
    init = section(source, "    enc->_hasDrawnInPass = NO;", "    enc->_ended = NO;")
    test = section(source, "    // Compute 64x32 tile-aligned", "    if (drawTail &&")
    update = section(source, "    if (emittedFbBarrier) {" if before else "    if (readsDirty) regions.",
                     "    if (pipelineJustChanged) _pipelineStateDirty = NO;")
    return f"""
struct {name} : Base {{
    {fields}
    void begin(Mode options = {{}}) {{
        auto *enc = this;
        Settings(options);
        {init}
    }}
    bool draw(Step next) {{
        setup(next);
        Flags bnd{{}};
        {test}
        if (next.success) {{
            {update}
            _hasDrawnInPass = YES;
        }}
        return bnd.flags != 0;
    }}
}};
"""


def raw_pipeline(suite):
    # Use the checked upstream pass, shader and batch constructors unchanged.
    point = suite.index("void test_fb_fetch_fs_tex_load_follows_sp_update_cntl()")
    block = suite[point:]
    code = section(block, "    auto make_pso =", "    // 1. normal")
    code += section(block, "            const uint32_t stride =", "            bind(norm_off, norm_sds")
    tail = section(block, "            NmCommandRecord ep =", "            uint32_t expected_tiles")
    return code, tail


def main():
    pa = argparse.ArgumentParser(description=__doc__)
    pa.add_argument("control", type=Path, help="verified R20/R21Q NativeMetal export")
    pa.add_argument("candidate", type=Path, help="R22 NativeMetal export")
    args = pa.parse_args()
    if not __debug__:
        raise ValueError("enable Python assertions")
    left, right = args.control.resolve(), args.candidate.resolve()
    old = checked(left / MM, BEFORE)
    candidate = hashlib.sha256((right / MM).read_bytes()).hexdigest()
    if candidate not in (AFTER, CACHE, VIEWPORT, STATE):
        raise ValueError("expected a reviewed tablet compositor tree")
    new = checked(right / MM, candidate)
    cpp = right / "cpp/pm4-a740"
    test = cpp / "tests/pm4_a740_test.cpp"
    suite = checked(test, SUITE)
    checked(cpp / "src/emitter.cpp",
            "9cb3658e3a37533386e222ea5439d4674037ca7d73b8049741d727c6a9077654" if candidate == STATE else
            "c7eb8d3d2b63ee1abdf2787f440426d5bf2fbd1c44bf97ce2ee7be553e79ebd2"
            if candidate == VIEWPORT else EMITTER)
    header = "ShengFetchRegions.h"
    if (right / MM).with_name(header).read_bytes() != (HERE.parents[1] / "scripts/tablet-graphics" / header).read_bytes():
        raise ValueError("fixture differs from candidate header")
    a, b = raw_pipeline(suite)
    fixture = (HERE / "fetch_regions.inc").read_text()
    for key, code in (("ADAPTERS", adapter(old, "Old") + adapter(new, "New")),
                      ("PIPELINE", a), ("END_PASS", b)):
        assert fixture.count("/*" + key + "*/") == 1
        fixture = fixture.replace("/*" + key + "*/", code)
    with tempfile.TemporaryDirectory(prefix="sheng-regions-") as d:
        work = Path(d)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NM_", "NATIVE_METAL_"))}
        env.update(TMPDIR=d, UBSAN_OPTIONS="halt_on_error=1")
        (work / "fixture.cpp").write_text(fixture)
        (work / "target.cpp").write_text(
            '#if defined(__APPLE__)\n#include <TargetConditionals.h>\n#endif\n'
            '#undef TARGET_OS_IOS\n#define TARGET_OS_IOS 1\n#include "emitter.cpp"\n')
        sources = [cpp / "src" / (s + ".cpp") for s in
                   ("ib_writer", "sysmem_3d", "gmem_a740", "ubwc_a740", "descriptors_a740")]
        inc = [right / "schema/include", cpp / "include", cpp / "third_party/mesa-registers/generated",
               test.parent, cpp / "src", (right / MM).parent]
        command = ["clang++", *FLAGS, "-O1", *["-I" + str(p) for p in inc],
                   *sources, "fixture.cpp", "target.cpp", "-o", "check"]
        run(command, work, env)
        output = run(["./check"], work, env).splitlines()
        records = [json.loads(line) for line in output if line.startswith("{")]
        assert records and records[-1]["done"]
        print(json.dumps(dict(kind="host simulation and PM4 packet counts, no device execution",
                              control=BEFORE, candidate=candidate, cases=records[:-1],
                              totals=records[-1]), indent=2))


if __name__ == "__main__":
    main()
