#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Probe sheng's full-panel PM4 routes on the host. No GPU or device I/O."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from pm4 import FLAGS, run

TEST_SHA = "ae4a38a88f73f632353c8dd3a7150d4d91b2ea49f5e60187db5ebf3d2b5c38ef"
SOURCE_SHA = "7dc31dbe107203fa6282121966cd197b8b4d6840cbc8bb6ded5cee2cbfcc5e6a"
CASES = r"""
    for (unsigned W : {3048u, 2032u}) {
        unsigned H = W == 3048u ? 2032u : 3048u;
        for (unsigned draws : {1u, 6u, 8u, 11u, 12u, 16u, 32u, 64u, 128u, 256u}) {
            for (unsigned m = 0; m < 8; ++m) {
                NmPm4PassEmitStats stats{};
                const auto fmt = (m & 4) ? NM_FMT_RGBA16_FLOAT : NM_FMT_BGRA8_UNORM;
                const auto layout = (m & 2) ? NM_LAYOUT_UBWC_4 : NM_LAYOUT_LINEAR;
                const auto load = (m & 1) ? NM_LOAD_ACTION_LOAD : NM_LOAD_ACTION_CLEAR;
                const auto words = run_p21_case(W, H, fmt, layout, load, draws, override_gmem, stats);
                const auto starts = count_events(words, static_cast<unsigned>(VSC_BINNING_START));
                assert(stats.gmem_emitted + stats.sysmem_emitted == 1);
                std::printf("%u %u %u %u %u\n", W, draws, m, unsigned(stats.gmem_emitted), unsigned(starts));
            }
        }
    }
}
"""


def fixture(suite):
    start = suite.index("    auto count_events = ", suite.index("void test_pr71_fastsync_a740_vsc_gate_and_etc2_astc()"))
    helper = suite[start:suite.index("    auto count_pkt7 = ", start)]
    start = suite.index("        auto run_p21_case = ", start)
    helper += suite[start:suite.index("        NmPm4PassEmitStats st{};", start)]
    # Give FP16 at 3048 x 2032 a full 64 MiB before the synthetic shader BOs.
    assert helper.count("000000019E0") == 2
    helper = helper.replace("000000019E0", "00000001A00")
    # NativeMetal rejects a tight 3048 x 4 stride. Match the full-panel
    # case in pm4_a740_test.cpp and keep UBWC's computed pitch unchanged.
    anchor = "uint64_t bo_sz = static_cast<uint64_t>(stride) * H;"
    assert helper.count(anchor) == 1
    helper = helper.replace(anchor, "stride = (stride + 63u) & ~63u;\n            " + anchor)
    assertion = "assert(nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res) == NM_EMIT_OK);"
    assert helper.count(assertion) == 1
    helper = helper.replace(assertion, r"""
            auto status = nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res);
            if (status != NM_EMIT_OK)
                std::fprintf(stderr, "emit %d w=%u d=%u f=%u l=%u load=%u pitch=%u detail=%s\n",
                             int(status), W, draws, unsigned(fmt), layout, load_act, stride,
                             nm_pm4_a740_last_error_detail());
            assert(status == NM_EMIT_OK);""")
    return ('extern "C" const char *nm_pm4_a740_last_error_detail(void);\n#define main upstream_main\n#include "pm4_a740_test.cpp"\n#undef main\n'
            'int main(int argc, char **) {\n    int override_gmem = argc > 1 ? 1 : -1;\n' + helper + CASES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staged_metal", type=Path, help="private post-patch R19 or R20 NativeMetal source")
    root = parser.parse_args().staged_metal.resolve()
    pm4 = root / "cpp/pm4-a740"
    test = pm4 / "tests/pm4_a740_test.cpp"
    emitter = pm4 / "src/emitter.cpp"
    if __debug__ is False or hashlib.sha256(test.read_bytes()).hexdigest() != TEST_SHA or (
            hashlib.sha256(emitter.read_bytes()).hexdigest() != SOURCE_SHA):
        raise ValueError("expected the checked R19/R20 emitter and test harness with assertions")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NM_", "NATIVE_METAL_"))}
        env.update(TMPDIR=tmp, UBSAN_OPTIONS="halt_on_error=1")
        source = work / "panel.cpp"
        source.write_text(fixture(test.read_text()))
        # Override only the emitter's sysmem default, after Apple's host SDK headers.
        # Check against the equivalent preference exposed by the driver itself.
        wrapper = work / "target.cpp"
        wrapper.write_text('#if defined(__APPLE__)\n#include <TargetConditionals.h>\n#endif\n'
                           '#undef TARGET_OS_IOS\n#define TARGET_OS_IOS 1\n#include "emitter.cpp"\n'
                           '#if !TARGET_OS_IOS\n#error unexpected target\n#endif\n')
        files = [str(pm4 / "src" / (n + ".cpp"))
                 for n in ("ib_writer", "sysmem_3d", "gmem_a740", "ubwc_a740", "descriptors_a740")]
        exe = work / "panel"
        run(["clang++", *FLAGS, "-I", str(root / "schema/include"), "-I", str(pm4 / "include"),
             "-I", str(pm4 / "third_party/mesa-registers/generated"), "-I", str(test.parent),
             "-I", str(emitter.parent), *files, str(source), str(wrapper), "-o", str(exe)], work, env)
        result, control = {}, None
        for name, overrides in (("ios", {}), ("explicit", {"PREFER_SYSMEM_1X": "1"}),
                                ("vsc", {"DISABLE_HW_VSC": "0"}), ("clear_ubwc", {}),
                                ("prefer_tiled", {"PREFER_SYSMEM_1X": "0"})):
            args = [str(exe)] + (["broad"] if name == "clear_ubwc" else [])
            out = run(args, work, {**env, **{"NATIVE_METAL_"+k: v for k, v in overrides.items()}})
            rows = {}
            for row in out.splitlines():
                w, draws, mode, gmem, vsc = map(int, row.split())
                key = (w, draws, mode)
                assert key not in rows and gmem in (0, 1)
                rows[key] = (gmem, vsc)
            assert len(rows) == 160
            if control is None:
                control = rows
            assert control.keys() == rows.keys()
            delta = [k for k in rows if rows[k] != control[k]]
            if name == "explicit":
                assert rows == control
            result[name] = dict(cases=len(rows), gmem=sum(g for g, _ in rows.values()),
                                with_vsc=sum(bool(v) for _, v in rows.values()), route_changes=len(delta),
                                linear_changes=sum(not k[2] & 2 for k in delta),
                                bgra_changes=sum(not k[2] & 4 for k in delta),
                                output_sha256=hashlib.sha256(out.encode()).hexdigest())
        print(json.dumps(dict(kind="host synthetic A740 routes, no GPU execution",
                              emitter_sha256=SOURCE_SHA, trials=result), indent=2))


if __name__ == "__main__":
    main()
