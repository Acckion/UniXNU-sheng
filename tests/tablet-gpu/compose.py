#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the real NativeMetal PM4 emitter and replay compositor and control passes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

import viewport
from pm4 import FLAGS, run
from state_replay import STEMS

HERE = Path(__file__).resolve().parent


def fixture(cpp, candidate):
    """Reuse upstream valid resources and programs, changing only the pass shape."""
    s = viewport.source(cpp, True).split('#ifdef CANDIDATE')[0]
    if not candidate:
        s = s.replace('#define CANDIDATE 1', '')

    def edit(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError(old)
        s = s.replace(old, new)

    src = (cpp / 'tests/pm4_a740_test.cpp').read_text()
    i = src.index('    auto count_events = ', src.index('void test_pr71_fastsync_a740_vsc_gate_and_etc2_astc()'))
    j = src.index('    };', src.index('    auto count_pkt7 = ', i)) + 6
    edit('    unsigned mode = 0,', src[i:j] + '''
    unsigned box_w=0, box_h=0, box_x=0, box_y=0, pattern=0, prims=1, tables=0;
    unsigned mode = 0,''')
    edit('0x000000019E000000ULL', '0x00000001A1000000ULL')
    edit('0x000000019E010000ULL', '0x00000001A1010000ULL')
    edit('uint64_t bo_sz = static_cast<uint64_t>(stride) * H;',
         '''stride = (stride + 255u) & ~255u;
            uint64_t bo_sz = static_cast<uint64_t>(stride) * H;''')
    edit('pso.mrt0_format = fmt;', '''pso.mrt0_format = fmt;
            if (pattern != 1) pso.fs_flags |= (1u << 8u);''')
    edit('cmds.push_back(bp);', '''if (pattern == 3) bp.inline_args[2] |= NM_BEGIN_PASS_FLAG_RASTER_ORDER_FEEDBACK;
            if (pattern == 4) bp.inline_args[2] |= NM_BEGIN_PASS_FLAG_HAS_UAV_WRITES;
            cmds.push_back(bp);''')
    edit('if (mode && mode != 3) add_vp(mode == 4, mode == 2);',
         'if (mode && mode != 3) add_vp(mode == 4, mode == 2);')
    edit('if (mode == 6) vp.scissor_w = 0;', '''if (box_w && box_h) {
                    vp.scissor_x = box_x; vp.scissor_y = box_y;
                    vp.scissor_w = box_w; vp.scissor_h = box_h;
                }
                if (pattern >= 6 && clip) {
                    vp.scissor_w = W/2;
                    vp.scissor_x = 17;
                    if (pattern == 7) vp.guardband_horz = 1;
                    if (pattern == 8) vp.origin_x = 1.25f;
                    if (pattern == 9) vp.zfar = 0.75f;
                    if (pattern == 10) vp.scissor_h = 0;
                    if (pattern == 11) vp.width = float(W-1);
                }
                if (mode == 6) vp.scissor_w = 0;''')
    edit('                NmCommandRecord drw{};', '''                if (pattern >= 6 && d > 0) add_vp(0, d % 2u != 0u);
                if (d && pattern != 2 && pattern != 1 && (pattern != 5 || d == 1)) {
                    NmCommandRecord b{};
                    b.opcode = NM_CMD_BARRIER;
                    b.flags = NM_CMD_FLAG_IN_UNSPLITTABLE_PASS;
                    b.pass_id = 1u;
                    b.inline_args[0] = 1ULL;
                    cmds.push_back(b);
                }
                NmCommandRecord drw{};''')
    edit('drw.inline_args[1] = (3ULL << 32u);', 'drw.inline_args[1] = ((3ULL * prims) << 32u);')
    edit('cfg.vsc_bo_va = 0x00000001C0000000ULL;',
         '''if (tables) cfg.flags &= ~NM_PM4_EMIT_FLAG_NO_RELOC_TABLES;
            cfg.vsc_bo_va = 0x00000001C0000000ULL;''')
    edit('assert(nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res) == NM_EMIT_OK);',
         '''auto rc = nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res);
            if (rc != NM_EMIT_OK) {
                std::fprintf(stderr,"emit=%u mode=%u pattern=%u draws=%u %ux%u layout=%u route=%u\\n",
                    unsigned(rc), mode, pattern, draws, W, H, layout, route);
                std::abort();
            }''')
    edit('            nm_pm4_a740_result_free(&res);', """            // Include replays of each referenced IB2 span. Keep the
            // primary packets for raw comparison as well.
            for (uint32_t i=0; i<res.ib2_patch_count; ++i) {
                const auto &p = res.ib2_patches[i];
                assert(p.ib2_word_offset <= res.ib2_word_count);
                assert(p.ib2_word_count <= res.ib2_word_count-p.ib2_word_offset);
                assert(p.segment_index < res.segment_count);
                auto b = res.ib2_words+p.ib2_word_offset;
                words.insert(words.end(), b, b+p.ib2_word_count);
            }
            nm_pm4_a740_result_free(&res);""")
    return s + (HERE / 'compose.inc').read_text() + '\n}\n'


def build(tree, folder, cand, mode, objects=None):
    cpp = tree / 'cpp/pm4-a740'
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NATIVE_METAL_', 'NM_'))}
    env.update(TMPDIR=str(folder), UBSAN_OPTIONS='halt_on_error=1')
    flags = FLAGS[:5] + (['-O2'] if mode == 'opt' else [
        '-O1', '-fsanitize=address,undefined' if mode == 'asan' else '-fsanitize=thread',
        '-fno-sanitize-recover=all', '-fno-omit-frame-pointer'])
    args = ['clang++', *flags, '-I', str(tree / 'schema/include'), '-I', str(cpp / 'include'),
            '-I', str(cpp / 'third_party/mesa-registers/generated'), '-I', str(cpp / 'tests')]
    if objects is None:
        objects = folder
        run(args + ['-c'] + [str(cpp / 'src' / (name + '.cpp')) for name in STEMS], folder, env)
    (folder / 'exercise.cpp').write_text(fixture(cpp, cand))
    run(args + ['exercise.cpp', *[str(objects / (x + '.o')) for x in STEMS], '-o', 'exercise'], folder, env)
    return folder / 'exercise', env


# Keep a compact corpus on disk. The fixture returns the primary stream and
# the body of each referenced IB2 in execution order.
def corpus():
    from itertools import product
    anchor = (3048, 2032, 16, 8, 1536, 320, 5, 1, 6, 1, 0, 0, 0, 0, 0, 0)
    cases = {anchor: None}
    for mode, pattern, route, a750 in product(range(9), range(12), range(2), range(2)):
        cases[anchor[:7] + (mode, pattern, 1, route, a750) + anchor[12:]] = None
    for w, h in [(512, 512), (1024, 1024), (1025, 1024), (1524, 1016), (2032, 3048),
                 (3048, 2032), (3056, 2048)]:
        for route, pattern, (tables, fmt, layout, clear) in product(
                (0, 1), (0, 1, 6), [(0, 0, 0, 0), (1, 0, 0, 0), (0, 1, 0, 0),
                                    (0, 0, 1, 0), (0, 0, 0, 1)]):
            cases[(w, h, 16, 8, min(w - 16, 1536), 320, 5, 1, pattern, 1, route,
                   0, tables, fmt, layout, clear)] = None
    for width, count, pattern, prims in product((128, 768, 1536, 2304, 3024), (1, 4, 5, 6, 10, 12, 13),
                                                (0, 5, 6), (1, 2)):
        cases[anchor[:4] + (width, 320, count, 1, pattern, prims, 1) + anchor[11:]] = None
    return list(cases)


def require(ok, *why):
    if not ok:
        raise ValueError(why)


def replay(executable, env, cases, enabled, **extra):
    text = ''.join(' '.join(map(str, (*row, enabled))) + '\n' for row in cases)
    p = subprocess.run([str(executable)], input=text, env={**env, **extra}, cwd=executable.parent,
                       text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(not p.returncode, executable, p.returncode, p.stderr[-1300:])
    rows = p.stdout.splitlines()
    require(len(rows) == len(cases), 'incomplete replay')
    for line in rows:
        fields = line.split()
        meta = list(map(int, fields[:17]))
        stream = [int(x, 16) for x in fields[17:]]
        require(len(stream) == meta[1], 'truncated packets')
        yield meta, stream


# The first 13 writes set viewport 0. Only the following PKT4 sets its
# screen scissor. Every other packet and all trailing table data must match.
REGS = [0x8010, 0x8011, 0x8012, 0x8013, 0x8014, 0x8015, 0x80d0,
        0x80d1, 0x8070, 0x8071, 0x88c0, 0x88c1, 0x8006]


def removal_oracle(old, new, meta, case):
    default, reduced = meta[15:17]
    if not (default or reduced):
        require(old == new, 'unexpected packet change', case)
        return
    require(not meta[0] and default in (0, 1) and not case[11], 'wrong chip or route', case)
    require(len(old) - len(new) == 30*default + 27*reduced, 'accounting', case)
    i, first_draw = 0, None
    viewports = []
    while i < len(old):
        h = old[i]
        typ = h >> 28
        if typ not in (4, 7):  # End of the packet span. Preserve trailing tables.
            break
        if typ == 7 and (h >> 16) & 0x7f == 56 and first_draw is None:
            first_draw = i
        if (h == 0x70dc001a and old[i+1:i+27:2] == REGS and
                i+27 < len(old) and old[i+27] == 0x4880b002):
            viewports.append(i)
        i += 1 + (h & (0x7f if typ == 4 else 0x7fff))
    require(first_draw is not None and len(viewports) > default, 'no active projection', case)
    if default:
        require(viewports[1] + 30 <= first_draw, 'no complete replacement before first draw', case)
    skip = []
    prev = None
    for pos in viewports:
        group = old[pos:pos+27]
        if default and pos == viewports[0]:
            skip.append((pos, 30))
            continue
        elif reduced and group == prev:
            skip.append((pos, 27))
        prev = group
    require(len(skip) == default + reduced, 'unmatched repeat', case)
    rebuilt = old.copy()
    for pos, count in reversed(skip):
        del rebuilt[pos:pos+count]
    require(rebuilt == new, 'unexpected register, draw, wait or flush change', case)


def sample(m):
    return dict(words=m[1], color_clean=m[2], wait_for_idle=m[3], draws=m[4],
                fetch_viewports=m[15], scissor_only=m[16])


def compare(base, test, mode):
    cases = corpus()
    summary = dict(mode=mode, cases=len(cases), suites=[], reference_equal=0, upstream_order=0, viewport=0,
                   scissor=0, inactive_equal=0, tile_offered=0, experimental=0,
                   controls_unchanged=0, device_tested=False)
    digest = hashlib.sha256()
    for name, (exe, env) in (('control', base), ('candidate', test)):
        with tempfile.TemporaryDirectory(dir=exe.parent) as t:
            folder = Path(t)
            lines = run([str(exe), *[str(folder / f"{i}.rd") for i in range(10)]], folder, env)
            require('PASS: pm4_a740_test' in lines, 'upstream', name)
            summary['suites'].append(name)
    # Bounded chunks keep peak memory independent of the number of passes.
    for offset in range(0, len(cases), 24):
        part = cases[offset:offset+24]
        off = list(replay(*test, part, 0))
        old = list(replay(*base, part, 0))
        hot = list(replay(*test, part, 1))
        trial = list(replay(*test, part, 1, NATIVE_METAL_SHENG_TILE_TRIAL='1'))
        offered = [c for c, (m, _) in zip(part, hot) if m[12]]
        comparison = iter(replay(*test, offered, 1, NM_DISABLE_PRE_VSC_FB_GUARD='1')) if offered else None
        for case, (b, before), (c, cold), (a, active), (t, experimental) in zip(part, old, off, hot, trial):
            require(b[:6] == c[:6], 'reference pass count drift', case, b, c)
            if c[0] and case[9] == 2 and not case[11] and case[8] != 1:
                # 1a15702 orders intra-draw reads in GMEM. Require exactly
                # the two ordering bits at the one-word 0x80a0 write.
                first = [i for i, (x, y) in enumerate(zip(before, cold)) if x != y]
                require(len(first) == 1 and first[0] > 0 and before[first[0]-1] == 0x4080a001
                        and before[first[0]] == 2 and cold[first[0]] == 0x1a,
                        'unexpected overlapping draw change', case)
                summary['upstream_order'] += 1
            else:
                require(before == cold, 'reference drift', case)
                summary['reference_equal'] += 1
            require(not any(c[12:]), 'changed before activation', case)
            summary['inactive_equal'] += 1
            require(c[0] == a[0] and c[2:5] == a[2:5] and not a[13], 'default routing', case)
            require(c[6:12] == a[6:12] and c[5] + a[15] == a[5], 'counter drift', case)
            removal_oracle(cold, active, a, case)
            summary['viewport'] += a[15]
            summary['scissor'] += a[16]
            digest.update((' '.join(map(str, (case, a, active))) + '\n').encode('ascii'))
            if offset == 0 and case == cases[0]:
                summary.update(illustration=dict(before=sample(c), after=sample(a)))
                require(a[15:17] == [1, 4], 'missing clipped presentation')
            if case[11] or case[13] or case[14] or case[15] or case[0]*case[1] <= 1048576:
                require(cold == active, 'control changed', case)
                summary['controls_unchanged'] += 1
            if case[8] in (7, 8, 9, 10, 11) and case[7] not in (2, 7):
                require(not a[16], 'non-scissor state dropped', case)
            if not a[12]:
                require(t == a and experimental == active, 'tile trial leaked', case)
                continue
            summary['tile_offered'] += 1
            f, forced = next(comparison)
            if t[13]:
                require(t[0] and t[14] in (2, 3) and f[:5] == t[:5] and forced == experimental,
                        'experimental tile stream', case, t, f)
                summary['experimental'] += 1
                summary.setdefault('tile_sample', dict(default=sample(a), trial=sample(t)))
            else:
                require(t == a and experimental == active, 'fallback', case)
    require(all(summary[k] for k in ('viewport', 'scissor', 'experimental', 'controls_unchanged', 'upstream_order')),
            'unexercised path')
    summary['stream_sha256'] = digest.hexdigest()
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('control', type=Path, help='fully staged NativeMetal for R24')
    parser.add_argument('candidate', type=Path, help='fully staged NativeMetal for R25')
    parser.add_argument('--mode', choices=('opt', 'asan', 'tsan'), default='opt')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='sheng-r25-') as root:
        drivers = []
        for new, tree in enumerate((args.control, args.candidate)):
            out = Path(root) / str(new)
            out.mkdir()
            drivers.append(build(tree.resolve(), out, bool(new), args.mode))
        print(json.dumps(compare(*drivers, args.mode), sort_keys=True))


if __name__ == '__main__':
    main()
