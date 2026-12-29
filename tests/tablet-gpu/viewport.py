#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare real PM4 streams from R22C and the compositor viewport candidate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from pm4 import FLAGS, run


def source(cpp, candidate):
    text = (cpp / 'tests/pm4_a740_test.cpp').read_text()
    start = text.index('        auto run_p21_case = ', text.index('void test_pr71_fastsync_a740_vsc_gate_and_etc2_astc()'))
    helper = text[start:text.index('        NmPm4PassEmitStats st{};', start)]
    helper = helper.replace('rp.render_mode = NM_RENDER_MODE_GMEM;',
                            'rp.render_mode = route ? NM_RENDER_MODE_GMEM : NM_RENDER_MODE_SYSMEM;')
    helper = helper.replace('            cmds.push_back(bind);', '''            cmds.push_back(bind);
            auto add_vp = [&](unsigned idx, bool clip) {
                NmViewportScissorPayload vp{};
                vp.viewport_index = idx;
                vp.viewport_count = idx + 1u;
                vp.width = float(W); vp.height = float(H); vp.zfar = 1;
                vp.scissor_w = W; vp.scissor_h = H;
                if (clip) { vp.scissor_w /= 2; vp.scissor_x = 2; }
                if (mode == 6) vp.scissor_w = 0;
                auto v = push_pod(vp);
                NmCommandRecord sc{};
                sc.opcode = NM_CMD_SET_VIEWPORT_SCISSOR;
                sc.flags = NM_CMD_FLAG_IN_UNSPLITTABLE_PASS;
                sc.pass_id = 1u;
                sc.payload_offset = v.first;
                sc.payload_bytes = v.second;
                cmds.push_back(sc);
            };
            if (mode && mode != 3) add_vp(mode == 4, mode == 2);
            if (mode == 5) add_vp(1, true);
            if (mode == 7) add_vp(0, true);
            if (mode == 8) {
                NmCommandRecord bar{};
                bar.opcode = NM_CMD_BARRIER;
                bar.flags = NM_CMD_FLAG_IN_UNSPLITTABLE_PASS; bar.pass_id = 1;
                cmds.push_back(bar);
            }''')
    helper = helper.replace('cmds.push_back(drw);', 'cmds.push_back(drw); if (mode == 3 && d == 0) add_vp(0, true);')
    helper = helper.replace('cfg.chip_id = NM_ADRENO740_CHIP_ID;',
                            'cfg.chip_id = a750 ? NM_ADRENO750_CHIP_ID : NM_ADRENO740_CHIP_ID;')
    return ('#define main upstream_main\n#include "pm4_a740_test.cpp"\n#undef main\n'
            + ('#include "pm4_a740/ShengPassStats.h"\n#define CANDIDATE 1\n' if candidate else '')
            + 'int main(int argc, char **argv) {\n'
            + '    if (argc > 1) return upstream_main(argc, argv);\n'
            + '    unsigned mode = 0, route = 0, a750 = 0;\n'
            + helper + Path(__file__).with_name('viewport.inc').read_text() + '\n}\n')


def compile_suite(tree, output, candidate):
    cpp = tree / 'cpp/pm4-a740'
    output.mkdir(exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NM_', 'NATIVE_METAL_'))}
    env.update(TMPDIR=str(output), UBSAN_OPTIONS='halt_on_error=1')
    src = output / 'vp.cpp'
    src.write_text(source(cpp, candidate))
    names = ['ib_writer', 'sysmem_3d', 'gmem_a740', 'ubwc_a740', 'descriptors_a740', 'emitter']
    cxx = ['clang++', *FLAGS, '-I', str(tree / 'schema/include'), '-I', str(cpp / 'include'),
           '-I', str(cpp / 'third_party/mesa-registers/generated'), '-I', str(cpp / 'tests')]
    binary = str(output / 'pm4')
    run(cxx + [str(cpp / 'src' / (n + '.cpp')) for n in names] + [str(src), '-o', binary], output, env)
    stream = run([binary], output, env)
    suite = run([binary, *[str(output / f'{i}.rd') for i in range(10)]], output, env)
    if 'PASS: pm4_a740_test' not in suite:
        raise ValueError('upstream test result missing')
    return [[int(i, 16) for i in row.split()] for row in stream.splitlines()]


def compare(base, new):
    if len(base) != len(new) or len(base) != 864:
        raise ValueError((len(base), len(new)))
    changed, saved, disabled, guarded = 0, 0, 0, 0
    for old, after in zip(base, new):
        if old[:6] != after[:6]:
            raise ValueError('changed case or route')
        mode, route, chip, gmem, fmt, layout = old[:6]
        a, b = old[6:], after[6:]
        if a == b:
            if not (chip or gmem or mode not in (1, 2, 7)):
                raise ValueError(('missed eligible viewport', old[:6]))
            disabled += bool(chip or gmem)
            guarded += not (chip or gmem)
            continue
        if chip or gmem or mode not in (1, 2, 7) or len(a) != len(b) + 30:
            raise ValueError(('unapproved delta', old[:6], len(a), len(b)))
        first = next((i for i, pair in enumerate(zip(a, b)) if pair[0] != pair[1]), len(b))
        # One CTX_REG_BUNCH with 13 register writes and a 2-value PKT4.
        # The very next packet can have an identical header, so check all
        # boundaries that could account for the first mismatching dword.
        def matches(i):
            if a[i+30:] != b[i:] or a[i] >> 28 != 7 or (a[i] & 0x3fff) != 26:
                return False
            if a[i+27] >> 28 != 4 or (a[i+27] & 0x7f) != 2:
                return False
            regs = a[i+1:i+27:2]
            return len(set(regs)) == 13 and any(
                a[j] == a[i] and a[j+27] == a[i+27] and a[j+1:j+27:2] == regs
                for j in range(i+30, len(a)-29))
        if not any(matches(i) for i in range(max(0, first-29), min(first+1, len(b)+1))):
            raise ValueError(('register oracle', old[:6], first))
        changed += 1
        saved += len(a) - len(b)
    if not changed or not guarded or not disabled:
        raise ValueError('insufficient branch coverage')
    return dict(upstream_suites=2, pairs=len(new), elisions=changed, saved_dwords=saved,
                ineligible_identical=guarded, chip_or_gmem_identical=disabled, hardware=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('r22c', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("enable host assertions")
    for tree, digest in [(args.r22c, "7dc31dbe107203fa6282121966cd197b8b4d6840cbc8bb6ded5cee2cbfcc5e6a"),
                         (args.candidate, ("c7eb8d3d2b63ee1abdf2787f440426d5bf2fbd1c44bf97ce2ee7be553e79ebd2",
                                           "9cb3658e3a37533386e222ea5439d4674037ca7d73b8049741d727c6a9077654"))]:
        allowed = digest if isinstance(digest, tuple) else (digest,)
        if hashlib.sha256((tree / "cpp/pm4-a740/src/emitter.cpp").read_bytes()).hexdigest() not in allowed:
            raise ValueError("unexpected PM4 implementation")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder).resolve()
        base = compile_suite(args.r22c.resolve(), path / 'base', False)
        changed = compile_suite(args.candidate.resolve(), path / 'candidate', True)
        print(json.dumps(compare(base, changed), indent=2))


if __name__ == '__main__':
    main()
