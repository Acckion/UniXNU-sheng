#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host replay and independent, opt-in arm64e metadata client build."""
from pathlib import Path
import argparse
import os
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cache', type=Path, action='append', default=[])
    args = parser.parse_args()
    dest = args.out.absolute()
    dest.mkdir(mode=0o700, parents=True)
    flags = ['-Wall', '-Wextra', '-Werror']
    checks = flags + ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-omit-frame-pointer']
    cpp = ['-std=c++17','-fobjc-arc','-fblocks']
    run('xcrun','--sdk','macosx','clang',*checks,'tests/test_compat_policy.c','-o',dest/'policy')
    run(dest/'policy')
    run('xcrun','--sdk','macosx','clang++',*cpp,*checks,'tests/replay.mm','compat/StoreMetadata.mm',
        '-framework','Foundation','-o',dest/'replay')
    run(dest/'replay', *(p.resolve(strict=True) for p in args.cache))
    # Never put a client archive in the owner's executable directory.
    client = dest / 'client'
    client.mkdir()
    run('xcrun','--sdk','iphoneos','clang++','-target','arm64e-apple-ios27.0', *cpp,*flags,
        '-Os','-c','compat/StoreMetadata.mm','-o',dest/'StoreMetadata.o')
    run('xcrun','libtool','-static','-D','-o',client/'libShengStoreMetadata.a',dest/'StoreMetadata.o')
    shutil.copyfile(ROOT/'compat/StoreMetadata.h',client/'StoreMetadata.h')
    run('xcrun','lipo','-verify_arch','arm64e',client/'libShengStoreMetadata.a')


if __name__ == '__main__':
    os.umask(0o077)
    main()
