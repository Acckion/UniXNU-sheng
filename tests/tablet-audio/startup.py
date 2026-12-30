#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay sheng's actual IOA2 preparation, open and buffer methods without IOKit."""
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]


def run(tree, work):
    overlay = runpy.run_path(str(BOARD / 'scripts/sheng/sheng_tablet_drivers.py'))
    source = overlay['stage'](tree / 'drivers/NativeIOA2Audio', overlay['AUDIO'], work).read_text()

    def part(start, end):
        pos = source.index(start)
        return source[pos:source.index(end, pos)]

    test = work / 'init.cpp'
    test.write_text(
        '#include "startup-mocks.inc"\n'
        + part('enum class EndpointKind', 'struct EndpointActiveSlot')
        + part('bool setU32(', '} // namespace\n\nstatic void armTickCall();')
        + '#include "startup-device.inc"\n'
        + part('    uint32_t publishProperties(', '    uint32_t endpointMask()')
        + part('    bool prepareEndpoint()', '    IOReturn startIOEngine()')
        + part('    IOReturn getIOBufferForStream(', '    IOReturn setControlValue(')
        + '};\n'
        + part('NativeIOA2Device *prepareShengEndpoint(', 'NativeIOA2Device *createEndpoint(')
        + '#include "startup-cases.inc"\n')
    subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-const-variable', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-I', str(BOARD / 'package'), '-I', str(HERE),
                    str(test), '-o', str(work / 'startup')], check=True)
    subprocess.run([str(work / 'startup')], check=True)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the assembled UniXNU tree')
    with tempfile.TemporaryDirectory(prefix='sheng-ioa2-') as tmp:
        run(Path(sys.argv[1]).resolve(), Path(tmp))
