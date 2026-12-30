#!/usr/bin/env python3
"""Build the sheng LaunchDaemon executable with the installed iPhoneOS SDK."""
import argparse
import hashlib
from pathlib import Path
import plistlib
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAME = 'sheng-selfcheck'
LABEL = 'org.unixnu.' + NAME
PLIST = LABEL + '.plist'


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def verify_plist(path):
    subprocess.run(['plutil', '-lint', str(path)], check=True)
    config = plistlib.loads(path.read_bytes())
    require(config == {
        'Label': LABEL, 'ProgramArguments': ['/usr/libexec/' + NAME, '--boot'],
        'RunAtLoad': True, 'KeepAlive': False, 'UserName': 'mobile', 'GroupName': 'mobile',
        'ProcessType': 'Background', 'LowPriorityIO': True,
    }, 'Unexpected launch configuration')


def verify_image(path):
    raw = path.read_bytes()
    magic, cpu, subtype, kind, ncmds, size, flags, _ = struct.unpack_from('<8I', raw)
    require(magic == 0xfeedfacf and cpu == 0x0100000c and subtype & 0xffffff == 2 and kind == 2,
            'Expected a thin arm64e Mach-O executable')
    require(flags & 0x200000, 'Expected a position-independent executable')
    segments = set()
    target = False
    off = 32
    for _ in range(ncmds):
        cmd, length = struct.unpack_from('<II', raw, off)
        require(length >= 8 and off + length <= 32 + size <= len(raw), 'Bad Mach-O command')
        if cmd == 0x19:  # LC_SEGMENT_64
            name, vm, _, fileoff, data = struct.unpack_from('<16sQQQQ', raw, off + 8)
            require(vm % 16384 == fileoff % 16384 == 0 and fileoff + data <= len(raw), 'Bad 16 KiB segment layout')
            segments.add(name.rstrip(b'\0'))
        elif cmd == 0x32:  # LC_BUILD_VERSION
            platform, minimum, sdk = struct.unpack_from('<III', raw, off + 8)
            require(platform == 2 and minimum == 27 << 16 and sdk >= minimum, 'Expected iOS 27.0')
            target = True
        off += length
    require(target and off == 32 + size and {b'__TEXT', b'__LINKEDIT'} <= segments, 'Missing image metadata')
    imports = set(subprocess.check_output(['xcrun', 'nm', '-u', str(path)], text=True).splitlines())
    require({'_IOServiceGetMatchingService', '_statfs', '_sysctlbyname', '_read', '_access', '_lstat',
             '_getuid', '_geteuid', '_getgid', '_getegid'} <= imports,
            'Missing read-only check imports')
    forbidden = {'_write', '_pwrite', '_fopen', '_creat', '_mkdir', '_system', '_posix_spawn', '_execve',
                 '_setuid', '_setgid', '_proc_listpids', '_getifaddrs', '_socket', '_connect'}
    forbidden.update({'_mkdirat', '_rmdir', '_unlink', '_unlinkat', '_rename', '_renameat',
                      '_openat', '_chmod', '_chown', '_fchmod', '_fchown', '_symlink', '_fprintf'})
    require(not imports.intersection(forbidden), 'Unexpected write, process or networking API')
    require({'_OBJC_CLASS_$_ACAccountStore', '_dispatch_semaphore_wait'} <= imports and
            b'accountTypeWithAccountTypeIdentifier:\0' in raw and
            b'types-v1 round=' in raw, 'Missing account type lookup')
    # No account enumeration, access prompt, sign-in, keychain or update.
    for name in (b'accounts', b'accountsWithAccountType:', b'accountWithIdentifier:',
                 b'requestAccessToAccountsWithType:options:completion:', b'saveAccount:withCompletionHandler:',
                 b'removeAccount:withCompletionHandler:', b'renewCredentialsForAccount:completion:',
                 b'credential', b'username', b'password'):
        require(b'\0' + name + b'\0' not in raw, 'Unexpected account selector')
    require(not any(s.startswith(('_SecItem', '_CFNetwork', '_OBJC_CLASS_$_NSURLSession')) for s in imports),
            'Unexpected credential or network import')


def run_replay():
    with tempfile.TemporaryDirectory(prefix='selfcheck-replay-') as tmp:
        exe = Path(tmp) / 'replay'
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-std=gnu11', '-O1',
                        '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-framework', 'Foundation', '-framework', 'CoreFoundation',
                        'replay.m', '-o', str(exe)], cwd=HERE, check=True)
        result = subprocess.run([str(exe)], check=True, text=True, stdout=subprocess.PIPE, timeout=30)
        print(result.stdout.splitlines()[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='New or empty staging directory')
    parser.add_argument('--test', action='store_true', help='Replay on a Mac with synthetic hardware and files')
    options = parser.parse_args()
    if options.test:
        run_replay()
    dest = options.out.resolve() if options.out else Path(tempfile.mkdtemp(prefix='sheng-selfcheck-'))
    dest.mkdir(parents=True, exist_ok=True)
    require(not any(dest.iterdir()), 'Use an empty output directory')
    verify_plist(HERE / PLIST)
    compiler = ['xcrun', '--sdk', 'iphoneos']
    sdk = subprocess.check_output(compiler + ['--show-sdk-path'], text=True).strip()
    tool = dest / NAME
    subprocess.run(compiler + ['clang', '-target', 'arm64e-apple-ios27.0', '-isysroot', sdk,
                               '-Os', '-std=gnu11', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                               '-framework', 'Foundation', '-framework', 'IOKit', '-framework', 'CoreFoundation',
                               '-framework', 'Metal', '-framework', 'Accounts', '-Wl,-segalign,0x4000',
                               NAME + '.m', '-o', str(tool)],
                   cwd=HERE, check=True)
    verify_image(tool)
    for item in (PLIST, 'LICENSE.txt'):
        (dest / item).write_bytes((HERE / item).read_bytes())
    for item in (tool, dest / PLIST):
        print(hashlib.sha256(item.read_bytes()).hexdigest(), item)


if __name__ == '__main__':
    main()
