# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone AppleAuthStore native component for 24A446, selected by name.

The owner executable is the only consumer. It uses the same /usr/libexec
mount as sheng-selfcheck. No injection or stale generic overlays.
"""
from pathlib import Path
import hashlib
import json
import os
import plistlib
import re
import runpy
import shutil
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROFILE = 'sheng-native-v1'
SOURCE = '6721554e9f47249c95f2895f1f7b8e636168aee5'
FUXI = '46ca35c600e2392a7a3e7951ca114e97a0ecd23e'
LIB = 'libunixnu_apple_auth_store_sheng.dylib'
NAME = 'sheng-store-start'
LABEL = 'org.unixnu.sheng.store-start'
PLIST = LABEL + '.plist'
JOB = 'daemons/' + PLIST
CACHE_PATH = '/System/Library/LaunchDaemons/' + PLIST
EXE, DYLIB = 'wifi-bin/' + NAME, 'wifi-bin/' + LIB
INSTALL = '/usr/libexec/' + LIB
FILES = {EXE: 'bin/' + NAME, DYLIB: 'lib/' + LIB, JOB: JOB}
CONFIG = dict(Label=LABEL, ProgramArguments=['/usr/libexec/' + NAME],
              UserName='mobile', GroupName='mobile', ProcessType='Background',
              RunAtLoad=True, KeepAlive=False, LowPriorityIO=True)
SYSTEM = '/usr/lib/libSystem.B.dylib'
FRAMEWORKS = {'/System/Library/Frameworks/' + x + '.framework/' + x
              for x in ('Foundation', 'Network', 'Accounts', 'StoreKit', 'CoreFoundation')}
LIBRARIES = {SYSTEM, '/usr/lib/libobjc.A.dylib', '/usr/lib/libc++.1.dylib'} | FRAMEWORKS


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def selected(settings):
    profile = settings.get('apple_auth_store')
    require(profile in (None, PROFILE), 'unknown AppleAuthStore component')
    if profile:
        require(settings.get('apple_auth_compat') is False and settings.get('appsync') is False
                and settings.get('build') == '24A446' and settings.get('page_size') == 16384
                and settings.get('target') == 'ios27', 'conflicting Store runtime')
    return profile == PROFILE


def layout(raw, *, library):
    """Check the loader edges in the actual executable bytes."""
    require(len(raw) >= 32, 'short store binary')
    magic, cpu, subtype, kind, count, size, flags, _ = struct.unpack_from('<8I', raw)
    require(magic == 0xfeedfacf and cpu == 0x0100000c and subtype & 0xffffff == 2 and
            kind == (6 if library else 2) and (library or flags & 0x200000),
            'require thin arm64e and expected Mach-O type')
    require(0 < count <= 128 and 32 + size <= len(raw), 'bad store header')
    pos, loads, names, targets, segments = 32, [], [], [], set()
    for _ in range(count):
        require(pos + 8 <= 32 + size, 'short store load command')
        cmd, n = struct.unpack_from('<II', raw, pos)
        require(n >= 8 and not n % 8 and pos + n <= 32 + size, 'bad store load command')
        if cmd in (12, 13):
            require(n >= 24, 'short library command')
            start = struct.unpack_from('<I', raw, pos + 8)[0]
            require(24 <= start < n, 'bad library name')
            name, term, pad = raw[pos+start:pos+n].partition(b'\0')
            require(term and not any(pad), 'unterminated library name')
            (loads if cmd == 12 else names).append(name.decode('ascii'))
        elif cmd == 0x19:
            require(n >= 72, 'short segment')
            seg, va, _, offset, length = struct.unpack_from('<16sQQQQ', raw, pos + 8)
            require(va % 16384 == 0 and offset % 16384 == 0 and offset+length <= len(raw),
                    'bad store segment alignment')
            segments.add(seg.rstrip(b'\0'))
        elif cmd == 0x32:
            require(n >= 24, 'short platform')
            platform, minimum, sdk = struct.unpack_from('<III', raw, pos + 8)
            require(sdk >= minimum, 'old SDK')
            targets.append((platform, minimum))
        elif cmd in (0x80000018, 0x8000001c, 0x8000001f, 0x80000023, 0x20, 0x27):
            raise ValueError('unexpected external loader command')
        pos += n
    require(pos == 32 + size and targets == [(2, 27 << 16)] and
            {b'__TEXT', b'__LINKEDIT'} <= segments, 'store OS target or layout')
    required = LIBRARIES if library else {SYSTEM, INSTALL}
    require(set(loads) == required and len(loads) == len(required) and
            names == ([INSTALL] if library else []), 'store runtime dependency mismatch')
    require(b'_ShengStoreStart\0' in raw, 'missing native component entry point')


def inspect(file, library):
    data = file.read_bytes()
    layout(data, library=library)
    subprocess.run(['codesign', '--verify', '--strict', file], check=True)
    meta = subprocess.run(['codesign', '-d', '--verbose=4', file], check=True,
                          capture_output=True, text=True).stderr.splitlines()
    cdhashes = [row[7:] for row in meta if row.startswith('CDHash=')]
    require(len(cdhashes) == 1 and re.fullmatch('[0-9a-f]{40}', cdhashes[0]),
            'missing or ambiguous signature identity')
    require('Page size=16384' in meta and 'Identifier=' + LABEL + ('.compat' if library else '') in meta,
            'wrong signing identifier or pagesize')
    require(not subprocess.check_output(['codesign', '-d', '--entitlements', ':-', file],
                                        stderr=subprocess.DEVNULL), 'unexpected store privileges')
    imports = set(subprocess.check_output(['xcrun', 'nm', '-u', file], text=True).splitlines())
    if library:
        exports = {line.split()[-1] for line in subprocess.check_output(
            ['xcrun', 'nm', '-gU', file], text=True).splitlines()}
        require(exports == {'_ShengStoreStart'} and
                {'_OBJC_CLASS_$_ACAccountStore', '_OBJC_CLASS_$_SKPaymentQueue',
                 '_nw_path_monitor_start'} <= imports, 'incomplete native startup')
        require(all(marker in data for marker in (b'accountTypeWithAccountTypeIdentifier:\0',
                b'storefront\0', b'com.apple.account.', b'iTunesStore\0', b'AppleID\0')),
                'wrong native APIs')
    else:
        require(imports == {'_ShengStoreStart', '__Exit', '__os_log_default', '__os_log_impl',
                            '_dispatch_main', '_os_log_type_enabled'} and b'sheng-store L1 linked' in data,
                'unexpected store launcher imports')
    require(not any(re.search(r'(?:^_(?:SecItem|socket|connect|send|write|open|exec|dlopen|dlsym)|'
                              r'method_setImplementation|class_replaceMethod)', symbol)
                    for symbol in imports), 'unrelated runtime API')
    return sha(data), cdhashes[0]


def source_digest():
    return runpy.run_path(str(HERE.parent / 'drivers/AppleAuthStore/scripts/source.py'))['fingerprint']()


def describe(root):
    expected = {Path(relative) for relative in FILES.values()} | {Path('report.json')}
    require(root.is_dir() and not root.is_symlink() and all(not p.is_symlink() for p in root.rglob('*')),
            'invalid store stage')
    require({p.relative_to(root) for p in root.rglob('*') if p.is_file()} == expected,
            'unexpected store stage file')
    require((root / JOB).read_bytes() == plistlib.dumps(CONFIG), 'unexpected store job')
    values, cdhashes = {}, {}
    for key in (EXE, DYLIB):
        file = root / FILES[key]
        values[FILES[key]], cdhashes[file.name] = inspect(file, key == DYLIB)
    report = json.loads((root / 'report.json').read_text())
    signature = source_digest()
    require(report.get('input_sha256') == signature and
            report['files'] == values and report.get('cdhashes') == cdhashes and
            report['pagesize'] == 16384 and report['built'] is True
            and report['target'] == 'arm64e-apple-ios27.0' and report['profile'] == PROFILE
            and report['upstream'] == SOURCE, 'AppleAuthStore source receipt drift')
    return dict(profile=PROFILE, source=SOURCE, fuxi=FUXI, files=values, cdhashes=cdhashes,
                input_sha256=signature,
                label=LABEL, consumer=CONFIG['ProgramArguments'][0], library=INSTALL,
                authorization_provider='system', device_tested=False)


def build_apple_auth_store(work):
    root = work / 'apple-auth-store'
    # Adapted from fuxi build-fuxi-runtime.py, 273-287. Only local inputs.
    auth_dir = HERE.parent / 'drivers/AppleAuthStore'
    subprocess.run([sys.executable, '-IB', auth_dir / 'scripts/build-compat.py',
                    '--output', root, '--target', 'arm64e-apple-ios27.0',
                    '--pagesize', '16384'], check=True)
    return root, describe(root)


def owner_merge(before, root, output):
    # No arbitrary overrides go through the fuxi serializer. The standard
    # sheng builder has already applied its two hardware-specific settings.
    original = plistlib.loads(before.read_bytes())
    jobs = original['LaunchDaemons']
    require(CACHE_PATH not in jobs and all(j['Label'] != LABEL and
            j.get('Program') != CONFIG['ProgramArguments'][0] and
            (j.get('ProgramArguments') or [None])[0] != CONFIG['ProgramArguments'][0]
            for j in jobs.values()), 'duplicate native Store job')
    require((root / JOB).read_bytes() == plistlib.dumps(CONFIG) and
            [p.name for p in (root / 'daemons').iterdir()] == [PLIST], 'unexpected store plist')
    merger = runpy.run_path(str(HERE / 'fuxi/store.py'))['merge_launchd_cache']
    result = merger(before, root / 'daemons', output)
    after = plistlib.loads(output.read_bytes())
    require(result['added_jobs'] == [CACHE_PATH] and
            after == dict(original, LaunchDaemons={**jobs, CACHE_PATH:CONFIG}),
            'store merge must be additive')
    return result


def copy_files(root, paths):
    for key, relative in FILES.items():
        prefix, name = key.split('/')
        dest = paths[prefix] / name
        require(not os.path.lexists(dest), 'store file collision')
        shutil.copyfile(root / relative, dest)
        dest.chmod(0o644 if key == JOB else 0o755)


def check_entries(entries, receipt):
    if receipt is None:
        require(not set(FILES).intersection(entries), 'unexpected AppleAuthStore files')
        return
    require(receipt.get('device_tested') is False and receipt.get('profile') == PROFILE and
            receipt.get('input_sha256') == source_digest() and
            receipt.get('source') == SOURCE and receipt.get('fuxi') == FUXI and
            receipt.get('label') == LABEL and receipt.get('library') == INSTALL and
            receipt.get('consumer') == CONFIG['ProgramArguments'][0] and
            receipt.get('authorization_provider') == 'system' and
            set(receipt.get('files', {})) == {FILES[EXE], FILES[DYLIB]} and
            set(receipt.get('cdhashes', {})) == {NAME, LIB}, 'unexpected component receipt')
    require(entries.get(JOB) == (0o644, plistlib.dumps(CONFIG)), 'different startup plist')
    for name in (EXE, DYLIB):
        require(name in entries and entries[name][0] == 0o755, 'missing independent runtime')
        raw = entries[name][1]
        require(sha(raw) == receipt['files'][FILES[name]], 'wrong AppleAuthStore executable')
        layout(raw, library=name == DYLIB)
    require('xpc/launchd.plist' in entries and entries.get('xpc/launchd.plist.sig', (0,b''))[1],
            'unpublished launch cache')
    cache = plistlib.loads(entries['xpc/launchd.plist'][1])['LaunchDaemons']
    require([k for k, job in cache.items() if job['Label'] == LABEL] == [CACHE_PATH] and
            plistlib.dumps(cache[CACHE_PATH]) == plistlib.dumps(CONFIG),
            'independent runtime not selected in cache')
