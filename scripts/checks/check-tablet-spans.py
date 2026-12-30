#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the staged 24A446 memory code with the pinned software SMMU and XNU host fixtures."""
from pathlib import Path
import argparse
import hashlib
import subprocess
import tempfile

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sheng import sheng_tablet_drivers as tablet


def check(tree, out, extra_client_check=None):
    kit = tree / 'drivers/Adreno740'
    smmu = tree / 'kits/ArmSmmu4K'
    pm4 = tree / 'kits/AdrenoPM4'
    staged = tablet.stage(kit, tablet.MEMORY, out)
    print('Private source', hashlib.sha256(staged.read_bytes()).hexdigest(), flush=True)
    include = out / 'host'
    for name in ['IOKit/IOTypes.h', 'IOKit/IOReturn.h', 'IOKit/IOBufferMemoryDescriptor.h',
                 'IOKit/IOLib.h', 'kern/task.h', 'sys/resource_private.h']:
        h = include / name
        h.parent.mkdir(parents=True, exist_ok=True)
        h.write_text('#define PRIO_DARWIN_GPU_BACKGROUND 3\n#define PRIO_DARWIN_GPU_UTILITY 4\n'
                     if name.startswith('sys/') else '#include "XnuMemoryFixture.h"\n')
    flags = ['-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
             '-fno-sanitize-recover=all', '-I', include, '-I', kit / 'tests',
             '-I', kit, '-I', smmu, '-I', pm4]

    def compile_one(src):
        obj = out / (src.stem + '.o')
        compiler = ['clang++', '-std=c++23'] if src.suffix == '.cpp' else ['clang', '-std=c11']
        subprocess.run([*compiler, *flags, '-c', src, '-o', obj], check=True, timeout=90)
        return obj

    base = [compile_one(staged), compile_one(kit / 'tests/HostKernelHooks.cpp')]

    def run(name, objects, source=None):
        binary = out / name
        main = compile_one(source or kit / 'tests' / ('test_' + name + '.cpp'))
        subprocess.run(['clang++', '-fsanitize=address,undefined', *objects, main, '-o', binary],
                       check=True, timeout=60)
        subprocess.run([binary], check=True, timeout=90)

    run('owned_spans', base, Path(__file__).resolve().parents[2] / 'package/tests/sheng_owned_spans.cpp')
    run('memory', base)
    run('system_memory', base)
    run('pool_memory', base + [compile_one(kit / 'NativeAdrenoPool.cpp')])
    vm = base + [compile_one(smmu / ('ArmSmmu4K' + part + '.c'))
                 for part in ('Context', 'Program', 'Live', 'Streams')]
    vm.append(compile_one(kit / 'NativeAdrenoSmmuMemory.cpp'))
    run('smmu_memory', vm)
    vm.append(compile_one(kit / 'NativeAdrenoVm.cpp'))
    run('vm', vm)
    client = vm + [compile_one(pm4 / 'AdrenoPM4.c')]
    client.extend(compile_one(kit / ('NativeAdreno' + name + '.cpp'))
                  for name in ('Ring', 'Preempt', 'Submit', 'UserClient', 'Timer'))
    run('hybrid_16k_4k', client)
    run('userclient', client)
    if extra_client_check is not None:
        extra_client_check(kit, out, client, compile_one, run)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix='sheng-a740-memory-') as scratch:
        check(parser.parse_args().tree.resolve(), Path(scratch))
