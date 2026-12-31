# SPDX-License-Identifier: GPL-3.0-only
"""Validate the invariant inputs for each controlled hardware or graphics change."""
import argparse
import hashlib
import json
import plistlib
import subprocess

from sheng import sheng_refresh as refresh, sheng_ui_policy as ui
from sheng.brightness import b1
from sheng_addon import require
from .common import hashfile, menu, pack, payload


def compare_r4(before, after):
    """Require the original menu's user-space files and radio-independent settings."""
    def settings(meta, tag):
        args = meta['kernel_args'].split()
        require([v for v in args if v.startswith('build-tag=')] == ['build-tag=' + tag],
                'wrong control build tag')
        epochs = [v.split('=', 1)[1] for v in args if v.startswith('epoch=')]
        require(len(epochs) == 1 and epochs[0].isdecimal(), 'unexpected epoch')
        return [v for v in args if not v.startswith(('epoch=', 'build-tag='))]

    require(settings(before, 'dual-r4') == settings(after, 'dual-r5'), 'boot options changed')
    keep = [payload.KERNEL + ext for ext in ('.gpuaddon', '.trustcache', '.vroot')] + [payload.SEED]
    require(all(before['firmware_files'][p] == after['firmware_files'][p] for p in keep),
            'reference runtime, trust, root or seed changed')
    require(before['payload_kernel_sha256'] != after['payload_kernel_sha256'], 'unchanged reference kernel')


def compare_r5(before, after):
    """Only opt into the two-layer path. Verify the same linked and packed kernel."""
    def args(meta, tag):
        values = meta['kernel_args'].split()
        keys = [item.partition('=')[0] for item in values]
        require(len(set(keys)) == len(keys) and 'build-tag=' + tag in values, 'duplicate option or wrong tag')
        epoch = [v[6:] for v in values if v.startswith('epoch=')]
        require(len(epoch) == 1 and epoch[0].isdecimal(), 'bad clock argument')
        return [v for v in values if not v.startswith(('epoch=', 'build-tag='))]

    first, second = args(before, 'dual-r5'), args(after, 'dual-r6')
    require(not any(v.split('=')[0] == 'dpu-layers' for v in first) and 'dpu-layers=2' in second,
            'expected one opt-in to two layers')
    second.remove('dpu-layers=2')
    require(first == second, 'unrelated option changed')
    for field in ('kernel_sha256', 'payload_kernel_sha256'):
        require(before[field] == after[field], 'R5 kernel changed')
    for name in payload.FILES - {payload.CONFIG, payload.KERNEL + '.adt'}:
        require(before['firmware_files'][name] == after['firmware_files'][name],
                'unexpected change to ' + name)


def compare_r6(before, after):
    """Pair R7's service change with R6, retaining the display and runtime."""
    def normalized(record, tag, log):
        args = record['kernel_args'].split()
        keys = [arg.partition('=')[0] for arg in args]
        require(len(keys) == len(set(keys)) and 'build-tag=' + tag in args, 'unexpected service control')
        epoch = [arg[6:] for arg in args if arg.startswith('epoch=')]
        require(len(epoch) == 1 and epoch[0].isdecimal(), 'service control clock')
        require('dpu-layers=2' in args and log in args and 'log=1' in args, 'display or diagnostic drift')
        require(len({'storage-probe', 'log-audio'}.intersection(keys)) == 1, 'mixed log options')
        return [arg for arg in args if arg != log and not arg.startswith(('epoch=', 'build-tag='))]

    require(normalized(before, 'dual-r6', 'storage-probe=1') == normalized(after, 'dual-r7', 'log-audio=1'),
            'unexpected change in R7 boot arguments')
    for field in ('kernel_sha256', 'payload_kernel_sha256'):
        require(before[field] != after[field], 'stale R6 kernel')
    for name in [payload.SEED] + [payload.KERNEL + suffix for suffix in ('.gpuaddon', '.trustcache', '.vroot')]:
        require(before['firmware_files'][name] == after['firmware_files'][name],
                'runtime changed versus R6 ' + name)


def compare_tablet(before, after, old, new, options):
    """Require the previous build's options, runtime and data seed."""
    def normalized(record, tag):
        args = record['kernel_args'].split()
        keys = [arg.partition('=')[0] for arg in args]
        require(len(keys) == len(set(keys)) and 'build-tag=' + tag in args, 'unexpected key control')
        epochs = [arg[6:] for arg in args if arg.startswith('epoch=')]
        require(len(epochs) == 1 and epochs[0].isdecimal(), 'control clock')
        require({'buttons=1', 'sheng-tap-ms=175', 'dpu-layers=2', 'audio=4',
                 'log=1', 'log-audio=1'} <= set(args), 'input or audio settings')
        return [arg for arg in args if not arg.startswith(('epoch=', 'build-tag='))]

    require(normalized(before, old) == normalized(after, new)
            and set(options) <= set(after['kernel_args'].split()),
            'unexpected change in ' + new + ' boot arguments')
    for field in ('kernel_sha256', 'payload_kernel_sha256'):
        require(before[field] != after[field], 'stale kernel from ' + old)
    for name in [payload.SEED] + [payload.KERNEL + suffix for suffix in ('.gpuaddon', '.trustcache', '.vroot')]:
        # R10 changed self-check. R19/R20 change the Metal executable.
        # Each also updates its corresponding signed module.
        updated = (old, new) in (('dual-r9', 'dual-r10'), ('dual-r18', 'dual-r19'),
                                ('dual-r19', 'dual-r20')) and name in (
            payload.KERNEL + '.gpuaddon', payload.KERNEL + '.trustcache')
        require((before['firmware_files'][name] != after['firmware_files'][name]) == updated,
                'invalid runtime delta versus ' + old + ' ' + name)


def compare_r7(before, after):
    compare_tablet(before, after, 'dual-r7', 'dual-r8', ())


def compare_r8(before, after):
    compare_tablet(before, after, 'dual-r8', 'dual-r9', ('usb=1', 'backlight=1', 'touch=4'))


def compare_r9i(before, after):
    compare_tablet(before, after, 'dual-r9', 'dual-r10', (
        'usb=1', 'backlight=1', 'touch=4', 'log-power=1', 'log-display=1', 'lite=0',
        'gpu-addon=1', 'fb-half=2', 'dpu-ubwc=2', 'dpu-vblank=1'))


def compare_r10(before, after):
    compare_usb_control(before, after, 'dual-r10', 'dual-r11')


def compare_r11(before, after):
    compare_usb_control(before, after, 'dual-r11', 'dual-r12')


def compare_r12(before, after):
    # Only these two default-on IPI controls moved to the compiled policy.
    # Keep all other arguments ordered and compare the runtime byte for byte.
    original = ['armcpu-spi-ipi=1', 'armcpu-self-ipi=1']
    features = ['als=2', 'dp=1', 'platform-sleep=1']
    args = after['kernel_args'].split()
    require(len(after['kernel_args'].encode('ascii')) <= 1000, 'R13 command line overflow')
    require(args.count('smp=1') == 1, 'missing R13 SMP argument')
    pos = args.index('smp=1') + 1
    require(args[pos:pos + len(features)] == features, 'wrong R13 board opt-ins')
    require(not any(a.split('=')[0] in ('platform-sleep-psci', 'platform-sleep-wake-after',
                                      'dp-uor', 'qsh-ro', 'armcpu-spi-ipi', 'armcpu-self-ipi')
                    for a in args), 'R13 board override')
    args[pos:pos + len(features)] = original
    compare_usb_control(before, dict(after, kernel_args=' '.join(args)), 'dual-r12', 'dual-r13')


def compare_r13(before, after):
    """Enable AWDL and stop board ALS writes. Preserve the remaining arguments."""
    args = after['kernel_args'].split()
    require(len(after['kernel_args'].encode('ascii')) <= 1000, 'R14 command line overflow')
    require({'als=1', 'dp=1', 'platform-sleep=1', 'adsp=2'} <= set(args), 'R14 board profile')
    require([a for a in args if a.partition('=')[0] == 'awdl'] == ['awdl=1'], 'R14 AWDL setting')
    require(not any(a.partition('=')[0] in ('platform-sleep-psci', 'platform-sleep-wake-after',
                                            'dp-uor', 'qsh-ro', 'bt-awdl-coex', 'bt-pace')
                    for a in args), 'R14 board override')
    args[args.index('awdl=1')] = 'awdl=0'
    args[args.index('als=1')] = 'als=2'
    compare_usb_control(before, dict(after, kernel_args=' '.join(args)), 'dual-r13', 'dual-r14')


def compare_r14(before, after):
    """Only the product capability table and the AWDL integration can change."""
    compare_tablet(before, after, 'dual-r14', 'dual-r15', (
        'usb=1', 'backlight=1', 'touch=4', 'als=1', 'awdl=1', 'diag=0', 'dp=1',
        'platform-sleep=1', 'lite=0', 'board-clock=8'))
    require(before.get('tablet_model') == after.get('tablet_model') == pack['TABLET_MODEL'],
            'R14 tablet class changed')


def compare_r15(before, after):
    """R16 adds the internal panel density and four interface fields."""
    compare_tablet(before, after, 'dual-r15', 'dual-r16', (
        'offline-legacy-unit-scale=2', 'usb=1', 'als=1', 'awdl=1', 'backlight=1',
        'touch=4', 'diag=0', 'dpu-ubwc=2', 'board-clock=8'))
    require(before.get('tablet_model') == after.get('tablet_model') == pack['TABLET_MODEL'],
            'R15 tablet class changed')
    changed = {name for name in payload.FILES if before['firmware_files'][name] != after['firmware_files'][name]}
    require(changed == {payload.CONFIG, payload.KERNEL, payload.KERNEL + '.adt',
                        payload.KERNEL + '.crypto-hmac.json'}, 'unexpected R16 file changes')


def compare_r16(before, after):
    """Keep R16's display, runtime and thermal controls. Only change the built-in HID tail."""
    compare_tablet(before, after, 'dual-r16', 'dual-r17', (
        'gpu-dcvs=1', 'gpu-dcvs-active-min=5', 'gpu-metal=1', 'vsync=120', 'cpufreq=4',
        'offline-legacy-unit-scale=2', 'dpu-ubwc=2', 'usb=1', 'backlight=1', 'touch=4'))
    require(before.get('tablet_model') == after.get('tablet_model') == pack['TABLET_MODEL'],
            'R16 tablet class changed')
    require(not any(v.partition('=')[0] == 'gpu-dcvs-boost-ms' for v in after['kernel_args'].split()),
            'loader masks built-in GPU vote')
    changed = {name for name in payload.FILES if before['firmware_files'][name] != after['firmware_files'][name]}
    require(changed == {payload.CONFIG, payload.KERNEL, payload.KERNEL + '.adt',
                        payload.KERNEL + '.crypto-hmac.json'}, 'unexpected R17 file changes')


def compare_r17(before, after):
    """R18 changes memory, firmware, diagnostics and an unsupported error path. Keep R17 GPU policy."""
    args = after['kernel_args'].split()
    require([s for s in args if s.startswith('window-auto=')] == ['window-auto=0'],
            'automatic high window expansion in R18')
    args.remove('window-auto=0')
    compare_tablet(before, dict(after, kernel_args=' '.join(args)), 'dual-r17', 'dual-r18', (
        'gpu-dcvs=1', 'gpu-dcvs-active-min=5', 'gpu-metal=1', 'vsync=120', 'cpufreq=4',
        'offline-legacy-unit-scale=2', 'dpu-ubwc=2', 'usb=1', 'backlight=1', 'touch=4',
        'log=1', 'log-display=1', 'log-power=1', 'log-sys=1', 'diag=0'))
    require(before.get('tablet_model') == after.get('tablet_model') == pack['TABLET_MODEL'],
            'R17 tablet class changed')
    changed = {name for name in payload.FILES if before['firmware_files'][name] != after['firmware_files'][name]}
    require(changed == {payload.CONFIG, payload.KERNEL, payload.KERNEL + '.adt',
                        payload.KERNEL + '.crypto-hmac.json'}, 'unexpected R18 file changes')


def compare_r18a(before, after):
    """Keep the R18A boot policy and 10 GiB handoff while replacing graphics and instrumentation."""
    compare_graphics(before, after, 'dual-r18', 'dual-r19')


def compare_graphics(before, after, previous, target):
    compare_tablet(before, after, previous, target, (
        'gpu-dcvs=1', 'gpu-dcvs-active-min=5', 'gpu-metal=1', 'vsync=120', 'cpufreq=4',
        'offline-legacy-unit-scale=2', 'dpu-ubwc=2', 'usb=1', 'backlight=1', 'touch=4',
        'log=1', 'log-display=1', 'log-power=1', 'log-sys=1', 'diag=0', 'window-auto=0'))
    require(before.get('tablet_model') == after.get('tablet_model') == pack['TABLET_MODEL'],
            'control tablet class changed')
    require(set(before['firmware_files']) == set(after['firmware_files']) == set(payload.FILES),
            'unexpected graphics firmware inventory')
    delta = {key for key in payload.FILES if before['firmware_files'][key] != after['firmware_files'][key]}
    require(delta == {payload.CONFIG, payload.KERNEL, payload.KERNEL + '.adt',
                      payload.KERNEL + '.crypto-hmac.json', payload.KERNEL + '.gpuaddon',
                      payload.KERNEL + '.trustcache'}, 'unexpected graphics file changes')


# Read-only identifiers of the two files in the archived R25T display overlay.
R25T_DISPLAY = {
    'sheng-b1/libexec/backboardd': 'e23b63bf05c68204ad0b14ab93a6be7b390411ae748e1f831abda9d2c3c21b1d',
    'sheng-b1/lib/UniXNUAppSync.dylib': 'a81e8c34006f85225c220b82693555d56896bd5b70ddeda4969a835475a74b4a',
}


def compare_metal(left, right, *, integrated=False):
    """Require an exact archive delta, including the display migration on integrated builds."""
    base = 'addons/NativeAdrenoMetal.bundle/'
    manifest = base + 'gpu-build.json'
    program = base + 'NativeAdrenoMetal'
    changed = {program, manifest, base + '_CodeSignature/CodeResources'}
    old_overlay = set(R25T_DISPLAY)
    new_overlay = {
        'sheng-backlight/lib/ShengBacklight.dylib', 'sheng-backlight/libexec/backboardd',
        'lib/libunixnu_apple_auth_store.dylib',
        'bin/unixnu-anisetted', 'bin/unixnu-nacd', 'bin/unixnu-sapd',
        'bin/unixnu-fp-engines/libCoreFP.so', 'bin/unixnu-fp-engines/libstoreapi.so',
        'bin/unixnu-fp-engines/AOSKit_x86_64.zlib',
        'daemons/org.unixnu.anisetted.plist', 'daemons/org.unixnu.nacd.plist',
        'daemons/org.unixnu.sapd.plist',
    }
    if integrated:
        changed.add('wifi-bin/sheng-selfcheck')
    if any(name.startswith('appsync/') for name in right):
        # The 24A446 runtime now carries the B1 backlight paths, AppleAuthStore and AppSync.
        require(len(left) == 68 and set(left) - set(right) == old_overlay, 'Metal runtime inventory')
        for path, digest in R25T_DISPLAY.items():
            mode, data = left[path]
            require(mode == 0o755 and hashlib.sha256(data).hexdigest() == digest, 'wrong R25T display file')
        b1.verify_overlay(right)
        added = set(right) - set(left)
        require(new_overlay <= added and all(name.startswith('appsync/') for name in added - new_overlay),
                'Metal runtime inventory')
        shared = set(left) - old_overlay
        require(all(left[k][0] == right[k][0] for k in shared), 'Metal file modes')
        changed |= {'wifi-bin/sheng-selfcheck', 'xpc/launchd.plist', 'xpc/launchd.plist.sig'}
        require({k for k in shared if left[k] != right[k]} == changed, 'unexpected Metal runtime change')
        old_cache = plistlib.loads(left['xpc/launchd.plist'][1])
        new_cache = plistlib.loads(right['xpc/launchd.plist'][1])
        old_jobs = old_cache['LaunchDaemons']
        new_jobs = new_cache['LaunchDaemons']
        added_jobs = set(new_jobs) - set(old_jobs)
        require(set(old_jobs) <= set(new_jobs) and
                added_jobs == {'/System/Library/LaunchDaemons/org.unixnu.anisetted.plist',
                               '/System/Library/LaunchDaemons/org.unixnu.nacd.plist',
                               '/System/Library/LaunchDaemons/org.unixnu.sapd.plist'} and
                all(new_jobs[k] == old_jobs[k] for k in old_jobs) and
                {k: v for k, v in old_cache.items() if k != 'LaunchDaemons'} ==
                {k: v for k, v in new_cache.items() if k != 'LaunchDaemons'}, 'owner launch jobs drift')
        common = left.keys() & right.keys()
    else:
        if integrated:
            require(len(left) == 68 and left.keys() - right.keys() == old_overlay and
                    right.keys() - left.keys() == b1.FILES, 'unexpected display migration')
            for path, digest in R25T_DISPLAY.items():
                mode, data = left[path]
                require(mode == 0o755 and hashlib.sha256(data).hexdigest() == digest, 'wrong R25T display file')
            b1.verify_overlay(right)
        else:
            require(len(left) == len(right) == 68 and left.keys() == right.keys(), 'Metal runtime inventory')
        common = left.keys() & right.keys()
        require(all(left[k][0] == right[k][0] for k in common), 'Metal file modes')
        require({k for k in common if left[k] != right[k]} == changed, 'unexpected Metal runtime change')
    before, after = (json.loads(entries[manifest][1]) for entries in (left, right))
    key = 'unsigned_executable_sha256'
    require(before.keys() == after.keys() and {k for k in before if before[k] != after[k]} == {key},
            'unexpected Metal compiler or asset metadata changes')
    for info in (before, after):
        value = info[key]
        require(isinstance(value, str) and len(value) == 64 and
                all(c in '0123456789abcdef' for c in value), 'invalid Metal digest')
    return dict(runtime_changed=sorted(changed | (right.keys() - common)), unchanged_files=len(common)-len(changed),
                plugin_sha256=hashlib.sha256(right[program][1]).hexdigest(), shader_pack_equal=True)

def verify_perf_schema(kernel, *, governor=False, interaction=False):
    """Match the linked format string to the host parser and replay a full row."""
    from sheng import sheng_perf as perf

    keys = ('seq us panic_us usb_fail events touch wdt mem logger_s unsupported idle irq cpu heat '
            'gpu dpu start_us pressure usb_link planes work buffers').split()
    keys.extend(perf.R20)
    layout = perf.LAYOUT | perf.EXTENSION | perf.V2 | perf.R20
    if governor:
        ui.kernel_tag(kernel)
        keys.extend(ui.LAYOUT)
        layout |= ui.LAYOUT
    if interaction:
        require(governor and kernel.count(ui.INTERACTION) == 1, "missing R26 controller")
        keys.extend(ui.ECO_LAYOUT)
        layout |= ui.ECO_LAYOUT
    require(set(keys) | {'lost'} == set(layout) and layout['lost'] == 3, 'unexpected telemetry columns')
    fields = [k + '=' + ','.join(perf.number_format(k, i) for i in range(layout[k])) for k in keys]
    expected = perf.LINE2 + ' '.join(fields).encode() + b' frames='
    require(kernel.count(perf.LINE2 + b'seq=') == 1 and expected + b'\0' in kernel
            and b' lost=%u,%u,%u\n\0' in kernel, 'linked telemetry format mismatch')
    widest = expected.replace(b'%llu', b'18446744073709551615').replace(b'%u', b'4294967295')
    require(len(widest.replace(b'%d', b'-2147483648')) < (2992 if interaction else 2900), 'telemetry prefix may be cut off')
    # A synthetic probe, never presented as a captured frame count.
    values = {k: [0]*layout[k] for k in keys}
    if governor:
        values['governor'][0] = ui.profile()
    values.update(us=[9_000_000], start_us=[1], events=[0, 1800],
                  mem=[10 << 30, 10 << 30, 10 << 30, 644640]+[0]*9)
    prefix = expected.replace(b'%llu', b'%d') % tuple(x for k in keys for x in values[k])
    frames = ''.join(f'{age:08x}0032001e0050' for age in range(360, 0, -1)).encode()
    sample = perf.parse(prefix + frames + b' lost=0,0,0\n')
    require(len(sample['frames']) == 360 and sample['stages'] == [[50, 30, 80]]*360 and
            perf.validate(sample) == sample, 'telemetry replay mismatch')
    return dict(format_sha256=hashlib.sha256(expected).hexdigest(), simulated_latches=360,
                numeric_fields=sum(layout.values()))


def verify_producer_wake(previous, current, *, retained=False):
    """Require the producer call at confirmed release in the linked arm64 binary."""
    from kc_image import Image, scan

    def calls(data):
        root = Image(data)
        kernel = Image(root.data, root.entries['com.apple.kernel'][1])
        symbols = kernel.symbols()
        def addr(key):
            hits = [p for p, group in symbols.items() if key in group]
            require(len(hits) == 1, 'missing or ambiguous display symbol ' + key)
            return hits[0]
        wake = addr('_native_adreno_scanout_released')
        def targets(key):
            start = addr('__ZN12_GLOBAL__N_1' + str(len(key)) + key +
                         ('EPv' if key == 'dpu9ScanoutReleased' else 'EPvPy'))
            size = min(p for p in symbols if p > start) - start
            require(0 < size <= 8192 and size % 4 == 0, 'invalid display function size')
            branches, _, _ = scan(kernel.read(start, size), start)
            return sum(target == wake for _, target, _ in branches)
        return dict(released=targets('dpu9ScanoutReleased'), early_poll=targets('dpu9PollLatched'))

    r19, r20 = calls(previous), calls(current)
    require(r19 == dict(released=int(retained), early_poll=0) and r20 == dict(released=1, early_poll=0),
            'unexpected direct wakeup edge in the packed display driver')
    return dict(r19=r19, r20=r20)


def check_gpu_tail(previous, current, previous_ms=100):
    """Compare the complete policy strings extracted from both EFI kernels."""
    def policy(kernel, ms):
        key = b'gpu-dcvs-boost-ms='
        anchor = b'owner-staged-apps=1 owner-dataprotect=1 uefi-watchdog=1 '
        require(kernel.count(key) == 1 and kernel.count(anchor) == 1, 'ambiguous GPU policy')
        start = kernel.index(anchor)
        end = kernel.find(b'\0', start, start + 4096)
        line = kernel[start:end]
        value = key + str(ms).encode('ascii')
        require(end > start and value in line.split() and b'gpu-dcvs-hid-boost=1' in line.split(),
                'wrong GPU input boost')
        # The AppleAuthStore and AppSync runtime defaults live in the same built-in policy string.
        suffix = b' appsync=1 ios-auth-compat=1 ios-store-compat=1 unixnu-fp-pager=1'
        if line.endswith(suffix):
            line = line[:-len(suffix)]
        return line.replace(value, key)
    require(policy(previous, previous_ms) == policy(current, 200), 'other built-in settings changed')


def compare_usb_control(before, after, prior, current):
    compare_tablet(before, after, prior, current, (
        'usb=1', 'backlight=1', 'touch=4', 'log-sys=1', 'diag=0',
        'log-power=1', 'log-display=1', 'lite=0', 'gpu-addon=1', 'fb-half=2',
        'dpu-ubwc=2', 'dpu-vblank=1', 'awdl=0', 'board-clock=8'))


def compare_probe(before, after):
    name = 'wifi-bin/sheng-selfcheck'
    require(before.keys() == after.keys() and len(before) == 68 and
            {k for k in before if before[k] != after[k]} == {name}, 'unexpected file change')
    marker = b'usb-discovery-v1 ready='
    require(before[name][0] == after[name][0] == 0o755 and marker not in before[name][1]
            and marker in after[name][1], 'unexpected self-check revision')
    return name


def check_graph(root):
    # Validate the source format for the new adapter without copying any asset.
    base = root / 'Library/Audio/Tunings/AID2029'
    graph = plistlib.loads((base / 'VAD/graph_configurations.plist').read_bytes())
    for key in ('speaker_general', 'speaker_raw', 'speaker_local_systemsound'):
        require(graph['Configurations'][key]['busChannelCounts'] == [[2, 8]], 'unreviewed route ' + key)
    hal = (base / 'HAL/speaker_hal.dspg').read_text()
    require('format audioFormatInterleaved (48000 8i)' in hal and
            'wire AudioInterleaver out audioFormatInterleaved' in hal, 'unreviewed HAL rate or channel map')
    return dict(rate=48000, channels=8, physical_channels=2)


def verify_tablet(a, work, inputs, label):
    image, source = inputs
    require(image != a.image and image.stat().st_size == menu.SLOT, 'independent menu required for ' + label)
    reference = argparse.Namespace(**vars(a))
    reference.uefi_fd = a.uefi_fd if label in ("R18A", "R19", "R20", "R22", "R22C", "R23", "R23P", "R24", "R25T") else a.reference_uefi_fd
    reference.default_os = "ipados" if label in ("R9I", "R10", "R11", "R12", "R13", "R14", "R15", "R16", "R17", "R18A", "R19", "R20", "R22", "R22C", "R23", "R23P", "R24", "R25T") else "android"
    reference.image, reference.payload, reference.report = image, source, source.with_suffix('.json')
    work.mkdir()
    previous = json.loads(reference.report.read_text())
    receipt = menu.package(reference, work)
    require(receipt['efi_files_compared'] == 8 and receipt['payload_sha256'] == previous['payload_sha256']
            and hashfile(image) == receipt['file_sha256']
            and json.loads(reference.report.read_text()) == previous, label + ' control mismatch')
    tree = pack['read_adt'](subprocess.check_output(
        ['mtype', '-i', work / 'verify.fat', '::/' + payload.KERNEL + '.adt']))
    return previous, receipt, tree


def compare_r22(before, after, *, cache=False, viewport=False, state=False, pacing=False):
    """R22 is a Metal-only update of the production R20 kernel."""
    def unchanged_args(record, tag):
        tokens = record['kernel_args'].split()
        keys = [x.partition('=')[0] for x in tokens]
        require(len(set(keys)) == len(keys) and 'build-tag=' + tag in tokens and
                any(x.startswith('epoch=') and x[6:].isdecimal() for x in tokens),
                'wrong release tag, clock or duplicated argument')
        return [x for x in tokens if not x.startswith(('epoch=', 'build-tag='))]
    require(sum((cache, viewport, state, pacing)) <= 1, 'choose a single graphics update')
    pair = ('dual-p23', ui.STATE_TAG) if state else ('dual-c22', 'dual-r23') if viewport else (
        ('dual-r22', 'dual-c22') if cache else ('dual-r20', 'dual-r22'))
    if pacing:
        pair = (ui.STATE_TAG, refresh.profile(after['kernel_args'].split()))
    old_args, new_args = unchanged_args(before, pair[0]), unchanged_args(after, pair[1])
    if pacing:
        require('vsync-fixed=1' in old_args, 'unexpected R24 pacing')
        new_args = ['vsync-fixed=1' if v == 'vsync-fixed=0' else v for v in new_args]
    require(old_args == new_args, 'unexpected graphics kernel options')
    for key in ('kernel_sha256', 'payload_kernel_sha256', 'tablet_model'):
        require(before[key] == after[key], 'R22 baseline changed: ' + key)
    old, new = before['firmware_files'], after['firmware_files']
    require(set(old) == set(new) == set(payload.FILES), 'changed EFI file set')
    require({k for k in old if old[k] != new[k]} ==
            {payload.CONFIG, payload.KERNEL + '.adt', payload.KERNEL + '.gpuaddon',
             payload.KERNEL + '.trustcache'}, 'unexpected R22 EFI changes')


def compare_policy(before, after, target):
    """Only the kernel, its integrity metadata, epoch, seed and build label may differ."""
    def stable(record, tag):
        tokens = record['kernel_args'].split()
        require(len({x.partition('=')[0] for x in tokens}) == len(tokens)
                and 'build-tag=' + tag in tokens and any(
                    x.startswith('epoch=') and x[6:].isdecimal() for x in tokens),
                'policy trial tag, epoch or duplicate option')
        return [x for x in tokens if not x.startswith(('epoch=', 'build-tag='))]
    require(stable(before, 'dual-r23') == stable(after, target) and
            before['tablet_model'] == after['tablet_model'], 'unexpected policy board change')
    require(all(before[k] != after[k] for k in ('kernel_sha256', 'payload_kernel_sha256')),
            'expected a new kernel')
    old, new = before['firmware_files'], after['firmware_files']
    require(set(old) == set(new) == set(payload.FILES) and {k for k in old if old[k] != new[k]} ==
            {payload.CONFIG, payload.KERNEL, payload.KERNEL + '.adt',
             payload.KERNEL + '.crypto-hmac.json'}, 'unexpected policy EFI change')


def compare_interaction(before, after):
    """R26 and its controls preserve the R25T display, memory and storage contract."""
    def args(record, base):
        tokens = record['kernel_args'].split()
        tag = refresh.profile(tokens)
        require(tag == refresh.TEXTURES if base else tag in refresh.PAIRED, 'incorrect interaction profile')
        require(len({v.partition('=')[0] for v in tokens}) == len(tokens)
                and any(x.startswith('epoch=') and x[6:].isdecimal() for x in tokens)
                and len(record['kernel_args'].encode('ascii')) <= 1000, 'invalid interaction arguments')
        return [x for x in tokens if not x.startswith(('epoch=', 'build-tag='))]
    require(args(before, True) == args(after, False) and
            before['tablet_model'] == after['tablet_model'], 'different R26 board or binding')
    old, new = before['firmware_files'], after['firmware_files']
    require(set(old) == set(new) == set(payload.FILES) and
            {k for k in old if old[k] == new[k]} == {payload.SEED, payload.KERNEL + '.vroot'},
            'unexpected R26 EFI changes')
