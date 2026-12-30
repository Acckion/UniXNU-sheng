#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Native sheng adaptation of UniXNU/AppleAuthStore. See ../NOTICE.md.
"""
import argparse
import hashlib
import json
import plistlib
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = 'libunixnu_apple_auth_store_sheng.dylib'
PROGRAM = 'sheng-store-start'
LABEL = 'org.unixnu.sheng.store-start'
ABI = 'arm64e-apple-ios27.0'


def cdhash_of(binary: Path) -> str:
    detail = subprocess.run(
        ['codesign', '--display', '--verbose=4', str(binary)],
        check=True, capture_output=True, text=True,
    ).stderr
    match = re.search(r'^CDHash=([0-9a-f]{40})$', detail, re.M)
    if not match:
        raise SystemExit(f'signed binary has no CDHash: {binary}')
    return match.group(1)


def build(output, pagesize=16384, target=ABI):
    import runpy
    inputs = runpy.run_path(str(ROOT / 'scripts/source.py'))['fingerprint']
    signature = inputs()
    if target != ABI or pagesize != 16384:
        raise ValueError('require sheng arm64e iPadOS 27 and 16 KiB')
    out = output.absolute()
    out.mkdir(parents=True, mode=0o700)
    for folder in ('lib', 'bin', 'daemons'):
        (out / folder).mkdir(mode=0o700)
    dylib, program = out / 'lib' / LIB, out / 'bin' / PROGRAM
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True).strip()
    flags = ['-target', target, '-isysroot', sdk, '-Os', '-g0', '-Wall', '-Wextra', '-Werror',
             '-fvisibility=hidden', '-Wl,-segalign,0x4000']
    # Both files live under the existing sheng owner job mount at /usr/libexec.
    # No changes to executable search paths or third-party system processes.
    subprocess.run(['xcrun', 'clang++', *flags, '-std=c++17', '-dynamiclib', '-fobjc-arc',
                    '-Wl,-not_for_dyld_shared_cache', '-install_name', '/usr/libexec/' + LIB,
                    ROOT / 'compat/AppleAuthStoreCompat.mm', '-framework', 'Foundation',
                    '-framework', 'Network', '-framework', 'Accounts', '-framework', 'StoreKit',
                    '-o', dylib], check=True)
    subprocess.run(['xcrun', 'clang', *flags, ROOT / 'store-start.c', dylib, '-o', program], check=True)
    hashes, files = {}, {}
    for binary, identifier in ((dylib, LABEL + '.compat'), (program, LABEL)):
        binary.chmod(0o755)
        subprocess.run(['codesign', '--force', '--sign', '-', '--pagesize', str(pagesize),
                        '--digest-algorithm', 'sha256', '--identifier', identifier, binary], check=True)
        subprocess.run(['codesign', '--verify', '--strict', binary], check=True)
        hashes[binary.name] = cdhash_of(binary)
        files[str(binary.relative_to(out))] = hashlib.sha256(binary.read_bytes()).hexdigest()
    config = dict(Label=LABEL, UserName='mobile', GroupName='mobile', RunAtLoad=True,
                  KeepAlive=False, ProcessType='Background', LowPriorityIO=True,
                  ProgramArguments=['/usr/libexec/' + PROGRAM])
    (out / 'daemons' / (LABEL + '.plist')).write_bytes(plistlib.dumps(config))
    if signature != inputs():
        raise ValueError('source changed during build')
    report = dict(built=True, input_sha256=signature, target=target, pagesize=pagesize, cdhashes=hashes, files=files,
                  profile='sheng-native-v1', upstream='6721554e9f47249c95f2895f1f7b8e636168aee5')
    (out / 'report.json').write_text(json.dumps(report, sort_keys=True, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--target', default=ABI)
    parser.add_argument('--pagesize', type=int, choices=[16384], default=16384)
    args = parser.parse_args()
    build(args.output, args.pagesize, args.target)
