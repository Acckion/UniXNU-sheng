#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile staged Objective-C++ gates against synthetic surfaces and packed boot arguments."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def read_code(root, out):
    source = root / 'objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm'
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    edge = digest == '12ab66ef7ef42aa1b33ad6bc2f8cfcae23d2ea15cd8909383d244a8d4d91e409'
    portrait = edge or digest == 'f2c3efbe2f0d9b70794a88588171ca604b2a148a06c793469813d3be2575ed8d'
    if not portrait and digest != 'a19464e29b9c47e72f416e6ad3e443d1c36cf8bfd9b5c88268a8130014d2d505':
        raise ValueError('expected the pinned R26 runtime source')
    text = data.decode()

    def extract(start, end=None):
        i = text.index(start)
        j = text.index(end, i) if end else text.index('\n}', i)+2
        return text[i:j]+'\n'

    runtime = (extract('static inline BOOL nm_v2_is_compositor_name(') +
               extract('static inline BOOL nm_v2_is_window_server_proc(') +
               extract('static const char *nm_v2_bootarg_token(') +
               extract('static bool nm_v2_bootarg_set(') +
               extract('static inline bool shengBlurProbeEnabled(') +
               extract('static inline void shengBlurIncrement(') +
               extract('static inline bool shengR3Enabled()', 'static inline unsigned shengUVTag(') +
               extract('static inline unsigned shengUVTag('))
    (out/'runtime.inc').write_text(runtime)
    (out/'frame.inc').write_text(extract('static inline bool shengBlurIsFrame('))
    head = 'static inline uint8_t shengUVFamily(' if portrait else 'static inline bool shengPairEligible('
    (out/'select.inc').write_text(extract(head,
                                          'static inline NMV2RenderPipelineState *shengPairChoose(')
                                  + extract('static inline NMV2RenderPipelineState *shengPairChoose('))
    return portrait, edge


def check(source, packed):
    with tempfile.TemporaryDirectory(prefix='r26-gate-') as name:
        out = Path(name)
        portrait, edge = read_code(source, out)
        tool = out/'gate'
        subprocess.run(['xcrun', 'clang++', '-std=c++20', '-O1', '-g', '-fobjc-arc',
                        '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-DSHENG_TEST_PORTRAIT='+str(int(portrait)),
                        '-DSHENG_TEST_EDGE='+str(int(edge)),
                        '-fno-sanitize-recover=all', '-framework', 'Foundation', '-I', out,
                        HERE/'r26_gate.mm', '-o', tool], check=True, timeout=90)
        cases = 0

        def verify(proc, text, mode):
            nonlocal cases
            test = subprocess.run([tool, proc, str(mode)], input=text.encode(), timeout=25,
                                  stdout=subprocess.PIPE, check=True)
            if not test.stdout.startswith(b'PASS Objective-C'):
                raise ValueError("missing paired draw verification")
            cases += 1

        expected = {'R26': ('dual-r26', 2), 'R26B': ('dual-b26', 1), 'R26C': ('dual-c26', 1)}
        if edge:
            expected = {'R26E': ('dual-r26', 2)}
        elif portrait:
            expected = {'R26D': ('dual-r26', 2)}
        for label, (tag, mode) in expected.items():
            token = 'build-tag='+tag
            args = json.loads((packed/('package-'+label)/'efi/payload/payload.json').read_bytes())['kernel_args']
            if [a for a in args.split() if a.startswith('build-tag=')] != [token]:
                raise ValueError('missing or repeated image tag')
            for proc in ('backboardd', 'WindowServer', 'SpringBoard', 'Preferences', 'backboardd2'):
                verify(proc, args, mode if proc in ('backboardd', 'WindowServer') else 0)
            verify('backboardd', args+' sheng-rotation=0', 0)
            verify('backboardd', args.replace(token, token+'0'), 0)
            verify('backboardd', args.replace(token, 'prefix'+token), 0)
            verify('backboardd', '\t'+token+'\t', mode)
            verify('backboardd', 'x'*2048+' '+token, 0)
            print('PASS', label, len(args.encode()), 'bytes, compositor mode', mode)
        for args in ('', 'build-tag=dual-t25', 'sheng-uv-pair=1', 'build-tag=dual-g25'):
            verify('backboardd', args, 0)
        print('PASS', cases, 'isolated processes with ASan/UBSan, 100 paired state transitions each')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('native_metal', type=Path)
    ap.add_argument('packages', type=Path)
    options = ap.parse_args()
    check(options.native_metal, options.packages)
