#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the actual HPMic selector code, including allocation failure paths."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def run(component, work):
    driver = runpy.run_path(str(HERE.parents[1] / 'scripts/sheng/sheng_tablet_drivers.py'))
    source = driver['stage'](component, driver['AUDIO'], work).read_text()

    def block(start, stop):
        at = source.index(start)
        return source[at:source.index(stop, at)]

    cpp = work / 'controls.cpp'
    cpp.write_text('#include "registry.inc"\n'
                   + block('enum class EndpointKind', 'static volatile uint32_t *initRow(')
                   + block('constexpr uint32_t kStreamID', 'struct EndpointActiveSlot')
                   + block('bool fixedShengMic()', '} // namespace\n\nstatic void armTickCall();')
                   + '#include "device.inc"\n'
                   + block('    void pathFlag(', '    void writeEngineStatusLocked')
                   + block('    IOReturn setControlValue(', '    IOReturn setStreamActive(')
                   + '#include "cases.inc"\n')
    subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-DPROBE=1',
                    '-Wno-unused-const-variable', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', str(HERE), str(cpp), '-o', str(work / 'controls')], check=True)
    subprocess.run([str(work / 'controls')], check=True)
    subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', str(HERE.parents[1] / 'package'), str(HERE / 'input-lanes.cpp'),
                    '-o', str(work / 'lanes')], check=True)
    subprocess.run([str(work / 'lanes')], check=True)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the assembled UniXNU tree')
    with tempfile.TemporaryDirectory(prefix='sheng-input-') as tmp:
        run(Path(sys.argv[1]).resolve() / 'drivers/NativeIOA2Audio', Path(tmp))
