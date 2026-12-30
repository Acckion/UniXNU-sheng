#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Cross-check a private sheng release from the two operating systems down to the archive entries."""
import argparse
import hashlib
import json
import os
import plistlib
from pathlib import Path
import runpy
import subprocess
import sys
import sheng_data_volume
import sheng_store
import sheng_refresh as refresh
import sheng_ui_policy as ui
import tempfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
TOOLS = BASE / 'tools/dual-menu'
sys.path.insert(0, str(TOOLS))
import menu_payload as payload
import menu
from sheng_addon import read as read_addon, require

pack = runpy.run_path(str(HERE / 'pack-sheng-dual.py'))


def hashfile(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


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


def compare_metal(left, right, *, service=None):
    """Identify the changed binary and require the same shader pack, ABI and non-GPU bytes."""
    base = 'addons/NativeAdrenoMetal.bundle/'
    manifest = base + 'gpu-build.json'
    program = base + 'NativeAdrenoMetal'
    changed = {program, manifest, base + '_CodeSignature/CodeResources'}
    extra = set()
    if service is not None:
        extra = set(sheng_store.FILES)
        sheng_store.check_entries(right, service)
        require(extra.isdisjoint(left), 'RF service already in graphics reference')
        changed.update(('wifi-bin/sheng-selfcheck', 'xpc/launchd.plist', 'xpc/launchd.plist.sig'))
        cache = 'xpc/launchd.plist'
        prior = plistlib.loads(left[cache][1])
        jobs = prior['LaunchDaemons']
        require(sheng_store.CACHE_PATH not in jobs and
                plistlib.loads(right[cache][1]) == dict(prior, LaunchDaemons={
                    **jobs, sheng_store.CACHE_PATH: sheng_store.CONFIG}), 'RF launch jobs drift')
    require(len(left) == 68 and left.keys() | extra == right.keys(), 'Metal runtime inventory')
    require(all(left[k][0] == right[k][0] for k in left), 'Metal file modes')
    require({k for k in left if left[k] != right[k]} == changed, 'unexpected Metal runtime change')
    before, after = (json.loads(entries[manifest][1]) for entries in (left, right))
    key = 'unsigned_executable_sha256'
    require(before.keys() == after.keys() and {k for k in before if before[k] != after[k]} == {key},
            'unexpected Metal compiler or asset metadata changes')
    for info in (before, after):
        value = info[key]
        require(isinstance(value, str) and len(value) == 64 and
                all(c in '0123456789abcdef' for c in value), 'invalid Metal digest')
    return dict(runtime_changed=sorted(changed | extra), unchanged_files=len(left)-len(changed),
                plugin_sha256=hashlib.sha256(right[program][1]).hexdigest(), shader_pack_equal=True)


def verify_perf_schema(kernel, *, governor=False, interaction=False):
    """Match the linked format string to the host parser and replay a full row."""
    import sheng_perf as perf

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


def verify_r25t(a, meta, work, new, actual, receipt, *, service=None):
    """Re-extract both images, anchoring the check at the per-unit R25T archive."""
    import sheng_display_mount as mount

    image, source, report, repeated = a.reference_r25t
    prior = json.loads(report.read_bytes())
    require(report != repeated and not report.samefile(repeated)
            and prior == json.loads(repeated.read_bytes()), 'R25T check receipts differ')
    previous, verified, old = verify_tablet(a, work, (image, source), 'R25T')
    require(verified == prior['image'] and prior['reference_r24']['tag'] == refresh.TEXTURES
            and prior['reference_r24']['texture_probe']
            and previous['kernel_sha256'] == prior['prelink']['candidate_sha256']
            and prior['prelink']['independent_prelink']
            and prior['storage']['required_partition'] == 'darwin'
            and prior['storage']['compiled_data_volume_matches_seed']
            and prior['storage']['previous_root_policy_equal'], 'unqualified R25T control')
    compare_interaction(previous, meta)
    for field in ('uefi_sha256', 'runtime_sha256', 'firmware_fd_sha256', 'bootshim_sha256',
                  'qualified_driver_sha256', 'entries', 'timeout_ms', 'default', 'stock_kernel_equal'):
        require(receipt[field] == verified[field], 'different menu input ' + field)
    for tree in (old, new):
        refresh.check_display({}, tree)
        pack['check_memory'](tree)
        chosen = pack['chosen'](tree)
        require(len(chosen['random-seed']) == 256 and mount.ROTATION not in chosen and
                int.from_bytes(chosen[mount.BOOT_KEY], 'little') == mount.BOOT and
                int.from_bytes(tree[mount.PANEL][mount.ROTATION], 'little') == mount.NATIVE,
                'unexpected R26 mounted orientation')
    integrated = service is not None
    if integrated:
        require(pack["PRODUCT"] in old and "product-id" not in old[pack["PRODUCT"]], 'unexpected baseline class')
        pack["public_class"](new)
    def normalized(tree):
        skip = {(("device-tree", "chosen"), "random-seed")}
        if integrated:
            skip.add((pack["PRODUCT"], "product-id"))
        return {p: {k: v for k, v in obj.items() if (p, k) not in skip} for p, obj in tree.items()}
    require(normalized(old) == normalized(new) and pack['chosen'](old)['random-seed'] !=
            pack['chosen'](new)['random-seed'], 'R26 device tree drift or reused seed')
    def entry(name):
        data = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
        require(hashlib.sha256(data).hexdigest() == previous['firmware_files'][name], 'R25T entry mismatch')
        return data
    addon = payload.KERNEL + '.gpuaddon'
    before, after = read_addon(entry(addon)), read_addon(actual[addon])
    metal = compare_metal(before, after, service=service)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    left, right = before[path][1], after[path][1]
    require(hashlib.sha256(left).hexdigest() == prior['reference_r24']['plugin_sha256'], 'R25T Metal')
    for marker in (*refresh.ROTATION_MARKERS, b'nmv2-sheng-compose-v1 ', b'nmv2-sheng-state-v1 ',
                   b'nmv2-sheng-encode-v1 ', b'nmv2-sheng-screen-v1 ', b'nmv2-sheng-blur-v1 '):
        require(left.count(marker) == right.count(marker) == 1, 'lost compositor signal')
    for marker in (b'nmv2-sheng-fsuv-v2 ', b'build-tag=dual-c26', b'build-tag=dual-b26', b'build-tag=dual-r26', b'__nm_r26_uv_'):
        require(marker in right and marker not in left, 'R26 compositor unavailable')
    portrait_probe = b'nmv2-sheng-fsemit-v1 ' in right
    for marker in (b'nmv2-sheng-fsmix-v1 ', b'nmv2-sheng-rotcost-v1 ', b'__nm_r26_no_'):
        require((marker in right) == portrait_probe and marker not in left, 'partial R26D compositor')
    edge_probe = b'nmv2-sheng-fsedge-v1 ' in right
    require(not edge_probe or portrait_probe, 'R26E requires R26D')
    for marker in (b'nmv2-sheng-fsedge-v1 ', b'nmv2-sheng-fsdrop-v1 '):
        require((marker in right) == edge_probe and marker not in left, 'partial R26E compositor')
    prior_kernel, kernel = entry(payload.KERNEL), actual[payload.KERNEL]
    require(ui.INTERACTION not in prior_kernel and b'dual-r26\0' in kernel and b'dual-c26\0' in kernel,
            'missing R26 scheduler selection')
    check_gpu_tail(prior_kernel, kernel, 200)
    verify_producer_wake(prior_kernel, kernel, retained=True)
    schema = verify_perf_schema(kernel, governor=True, interaction=True)
    tag = refresh.profile(meta['kernel_args'].split())
    return dict(image=verified['file_sha256'], tag=tag, **metal, schema=schema,
                controls={'adaptive': tag != refresh.BASELINE, 'correct_uv': tag == refresh.BALANCED},
                portrait_probe=portrait_probe,
                **({"edge_probe": True} if edge_probe else {}),
                display_degrees=[mount.NATIVE, mount.BOOT], supports_apt=True, vsync_hz=120,
                gpu_input_ms=200, common_tree_except_seed=not integrated, window_gib=10,
                **({"verified_tablet_class": True} if integrated else {}),
                performance='needs-device', portrait='needs-device', temperature='needs-device')



def verify_r24(a, meta, work, new, actual):
    """Unpack the measured control separately. Verify both pacing presets against it."""
    image, source, report = a.reference_r24
    prior = json.loads(report.read_text())
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R24')
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r23p']['image'] == hashfile(a.reference_r23p[0]) and
            prior['prelink']['candidate_sha256'] == previous['kernel_sha256'] and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'unexpected R24 control')
    compare_r22(previous, meta, pacing=True)
    tag = refresh.profile(meta['kernel_args'].split())
    mounted = tag in refresh.MOUNTED
    changes = pack['compare'](old, new, meta['tablet_model'], apt=True, mounted=mounted)['changed_properties']
    expected = ['disp0/supports-apt', 'random-seed']
    if mounted:
        expected += ['display-boot-rotation', 'product/display0']
    require(changes == sorted(expected), 'unexpected R25 display properties')
    addon = payload.KERNEL + '.gpuaddon'
    files = {}
    for key in (payload.KERNEL, addon):
        raw = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + key])
        require(hashlib.sha256(raw).hexdigest() == previous['firmware_files'][key], 'wrong R24 input')
        files[key] = raw
    require(files[payload.KERNEL] == actual[payload.KERNEL], 'R25 kernel change')
    before, after = read_addon(files[addon]), read_addon(actual[addon])
    metal = compare_metal(before, after)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    left, right = before[path][1], after[path][1]
    for marker in (b'nmv2-sheng-state-v1 ', b'nmv2-sheng-encode-v1 ', b'NATIVE_METAL_DISABLE_SHENG_STATE'):
        require(left.count(marker) == right.count(marker) == 1, 'missing R24 instrumentation')
    for marker in (b'nmv2-sheng-compose-v1 ', b'NATIVE_METAL_DISABLE_SHENG_COMPOSE',
                   b'NATIVE_METAL_SHENG_TILE_TRIAL'):
        require(marker not in left and right.count(marker) == 1, 'wrong R25 compositor')
    ui_probe = tag in refresh.UI.values()
    for marker in refresh.ROTATION_MARKERS:
        require(marker not in left and right.count(marker) == int(tag == refresh.TEXTURES),
                'wrong rotated texture telemetry')
    for marker in (b'nmv2-sheng-screen-v1 ', b'nmv2-sheng-blur-v1 ', b'CA_DISABLE_BACKDROP_COMPUTE',
                   b'build-tag=dual-b25'):
        require(marker not in left and right.count(marker) == int(ui_probe), 'wrong UI variant')
    return previous, old, files, dict(image=receipt['file_sha256'], **metal, kernel_equal=True, tag=tag,
        vsync_fixed=refresh.MODES[tag], vsync_hz=120, supports_apt=1, changed_properties=changes,
        ui_probe=ui_probe, texture_probe=tag == refresh.TEXTURES,
        request_backdrop_render=tag == refresh.RENDER,
        telemetry='nmv2-sheng-compose-v1', performance='needs-device')


def verify_r23p(a, meta, work, new, actual):
    """Compare the candidate to a separately unpacked R23P, then verify R23P against R23."""
    image, source, report = a.reference_r23p
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R23P')
    prior = json.loads(report.read_text())
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r23']['image'] == hashfile(a.reference_r23[0]) and
            prior['reference_r23']['profile'] == 'R23P' and
            prior['prelink']['candidate_sha256'] == previous['kernel_sha256'] and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'unexpected R23P control')
    compare_r22(previous, meta, state=True)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R24 board change')
    addon = payload.KERNEL + '.gpuaddon'
    files = {}
    for key in (payload.KERNEL, addon):
        raw = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + key])
        require(hashlib.sha256(raw).hexdigest() == previous['firmware_files'][key], 'wrong R23P input')
        files[key] = raw
    require(files[payload.KERNEL] == actual[payload.KERNEL] and
            ui.state_tag(files[payload.KERNEL]) == 'dual-r24', 'changed passive kernel')
    before, after = read_addon(files[addon]), read_addon(actual[addon])
    changes = compare_metal(before, after)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    left, right = before[path][1], after[path][1]
    for marker in (b'nmv2-sheng-air-v1 ', b'nmv2-sheng-region-v1 ', b'nmv2-sheng-size-v1 ',
                   b'nmv2-sheng-rt-v1 ', b'NATIVE_METAL_DISABLE_SHENG_VP'):
        require(left.count(marker) == right.count(marker) == 1, 'missing R23P instrumentation')
    for marker in (b'nmv2-sheng-state-v1 ', b'nmv2-sheng-encode-v1 ', b'NATIVE_METAL_DISABLE_SHENG_STATE'):
        require(marker not in left and right.count(marker) == 1, 'wrong state reuse implementation')
    require(b'nmv2-sheng-fp16-v1 ' not in right, 'unexpected R23F routing in R24')
    return previous, old, files, dict(image=receipt['file_sha256'], **changes, kernel_equal=True,
        tag='dual-r24', boot_arguments=['epoch', 'build-tag'], telemetry='nmv2-sheng-state-v1, nmv2-sheng-encode-v1',
        performance='needs-device')


def verify_r23(a, meta, work, new, actual):
    image, source, report = a.reference_r23
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R23')
    prior = json.loads(report.read_text())
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r22c']['image'] == hashfile(a.reference_r22c[0]) and
            previous['kernel_sha256'] == hashfile(a.tree.parent / 'kernel/kernel.macho') and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'unexpected R23 control')
    tag = ui.kernel_tag(actual[payload.KERNEL])
    compare_policy(previous, meta, tag)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected policy device-tree change')
    ctrl = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + payload.KERNEL])
    require(hashlib.sha256(ctrl).hexdigest() == previous['firmware_files'][payload.KERNEL] and
            ui.MARKER not in ctrl, 'unexpected R23 kernel')
    verify_perf_schema(ctrl)
    addon = payload.KERNEL + '.gpuaddon'
    require(hashlib.sha256(actual[addon]).hexdigest() == previous['firmware_files'][addon],
            'policy trial changed R23 runtime')
    return previous, old, {payload.KERNEL: ctrl, addon: actual[addon]}, dict(
        image=receipt['file_sha256'], profile=ui.PROFILES[ui.profile()][2], tag=tag,
        addon_equal=True, boot_arguments=['epoch', 'build-tag'], performance='needs-device')


def verify_r22c(a, meta, work, new, actual):
    image, source, report = a.reference_r22c
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R22C')
    prior = json.loads(report.read_text())
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r22']['image'] == hashfile(a.reference_r22[0]) and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'expected R22C on the region-only R22 baseline')
    compare_r22(previous, meta, viewport=True)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R23 board property change')
    addon = payload.KERNEL + '.gpuaddon'
    raw = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + addon])
    require(hashlib.sha256(raw).hexdigest() == previous['firmware_files'][addon], 'wrong R22C runtime')
    before, after = read_addon(raw), read_addon(actual[addon])
    changes = compare_metal(before, after)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    left, right = before[path][1], after[path][1]
    for key in (b'nmv2-sheng-air-v1 ', b'nmv2-sheng-region-v1 '):
        require(left.count(key) == right.count(key) == 1, 'missing R22C instrumentation')
    for key in (b'nmv2-sheng-size-v1 ', b'nmv2-sheng-rt-v1 ', b'NATIVE_METAL_DISABLE_SHENG_VP'):
        require(key not in left and right.count(key) == 1, 'wrong R23 viewport control')
    require(prior['reference_r22']['plugin_sha256'] == hashlib.sha256(left).hexdigest(),
            'unexpected R22C plugin')
    files = {payload.KERNEL: actual[payload.KERNEL], addon: raw}
    return previous, old, files, dict(image=receipt['file_sha256'], **changes,
        kernel_equal=True, seed_equal=True, boot_arguments=['epoch', 'build-tag'],
        telemetry='nmv2-sheng-size-v1, nmv2-sheng-rt-v1', performance='needs-device')


def verify_r22(a, meta, work, new, actual):
    image, source, report = a.reference_r22
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R22')
    prior = json.loads(report.read_text())
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r20']['image'] == hashfile(a.reference_r20[0]) and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'expected R22 on the same production R20 baseline')
    compare_r22(previous, meta, cache=True)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R22C board property change')
    addon = payload.KERNEL + '.gpuaddon'
    raw = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + addon])
    require(hashlib.sha256(raw).hexdigest() == previous['firmware_files'][addon], 'wrong R22 runtime')
    before, after = read_addon(raw), read_addon(actual[addon])
    changes = compare_metal(before, after)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    left, right = before[path][1], after[path][1]
    marker, base = b'nmv2-sheng-air-v1 ', b'nmv2-sheng-region-v1 '
    require(marker not in left and right.count(marker) == 1 and
            left.count(base) == right.count(base) == 1 and
            prior['reference_r20']['plugin_sha256'] == hashlib.sha256(left).hexdigest(),
            'unexpected R22C cache or compositor control')
    files = {payload.KERNEL: actual[payload.KERNEL], addon: raw}
    return previous, old, files, dict(image=receipt['file_sha256'], **changes,
        kernel_equal=True, seed_equal=True, boot_arguments=['epoch', 'build-tag'],
        telemetry='nmv2-sheng-region-v1, nmv2-sheng-air-v1', performance='needs-device')


def verify_r20(a, meta, work, new, actual):
    image, source, report = a.reference_r20
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R20')
    prior = json.loads(report.read_text())
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000 and
            prior['reference_r19']['telemetry'] == 'ShengPerfV2+phases' and
            previous['kernel_sha256'] == 'a97dfa94e0658599ae512d6bce421b48e3d1572a32498803acc66a4563cd2024',
            'expected the production R20 control')
    compare_r22(previous, meta)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R22 board property change')
    addon = payload.KERNEL + '.gpuaddon'
    raw = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + addon])
    require(hashlib.sha256(raw).hexdigest() == previous['firmware_files'][addon], 'wrong R20 runtime')
    before, after = read_addon(raw), read_addon(actual[addon])
    changes = compare_metal(before, after)
    path = 'addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal'
    old_binary, new_binary = before[path][1], after[path][1]
    marker = b'nmv2-sheng-region-v1 '
    require(marker not in old_binary and new_binary.count(marker) == 1 and
            b'_fbDirtyRects' in old_binary and b'_fbDirtyRects' not in new_binary and
            b'_fbDirtyMask' in new_binary, 'missing R22 encoder or incorrect control')
    files = {payload.KERNEL: actual[payload.KERNEL], addon: raw}
    return previous, old, files, dict(image=receipt['file_sha256'], **changes, kernel_equal=True,
        seed_equal=True, boot_arguments=['epoch', 'build-tag'], region_history=[16, 64],
        telemetry='ShengPerfV2+phases, nmv2-sheng-region-v1', performance='needs-device')


def verify_r19(a, meta, work, new, actual):
    image, source, receipt_path = a.reference_r19
    prior = json.loads(receipt_path.read_text())
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R19')
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r18a']['telemetry'] == 'ShengPerfV2' and
            prior['reference_r18a']['unsupported_proposal'] == 'ENOTSUP' and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'expected the qualified R19 control')
    compare_graphics(previous, meta, 'dual-r19', 'dual-r20')
    for tree in (old, new):
        pack['check_memory'](tree)
        pack['features'].verify(tree, 16)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R19 board property change')
    files = {}
    for name in (payload.KERNEL, payload.KERNEL + '.gpuaddon'):
        data = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
        require(hashlib.sha256(data).hexdigest() == previous['firmware_files'][name], 'wrong R19 ' + name)
        files[name] = data
    check_gpu_tail(files[payload.KERNEL], actual[payload.KERNEL], 200)
    wake = verify_producer_wake(files[payload.KERNEL], actual[payload.KERNEL])
    addon = payload.KERNEL + '.gpuaddon'
    diff = compare_metal(read_addon(files[addon]), read_addon(actual[addon]))
    return previous, old, files, dict(image=receipt['file_sha256'], **diff, telemetry='ShengPerfV2+phases', producer_calls=wake,
        guest_window_bytes=10 << 30, seed_equal=True, stock_menu_preserved=True, gpu_input_ms=200,
        firmware_gib=16, performance='needs-device', boot_arguments=['epoch', 'build-tag'])


def verify_r18a(a, meta, work, new, actual):
    image, source, receipt_path = a.reference_r18a
    prior = json.loads(receipt_path.read_text())
    previous, receipt, old = verify_tablet(a, work, (image, source), 'R18A')
    require(prior['image']['file_sha256'] == receipt['file_sha256'] and
            prior['image']['payload_sha256'] == receipt['payload_sha256'] and
            prior['reference_r17']['telemetry'] == 'ShengPerfV1' and
            prior['reference_r17']['unsupported_proposal'] == 'ENOTSUP' and
            receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'expected the qualified R18A control')
    compare_r18a(previous, meta)
    for tree in (old, new):
        pack['check_memory'](tree)
        pack['features'].verify(tree, 16)
    require(pack['compare'](old, new, meta['tablet_model'])['changed_properties'] == ['random-seed'],
            'unexpected R18A board property change')

    def control(name):
        data = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
        require(hashlib.sha256(data).hexdigest() == previous['firmware_files'][name], 'wrong R18A ' + name)
        return data

    kernel = control(payload.KERNEL)
    check_gpu_tail(kernel, actual[payload.KERNEL], 200)
    addon = control(payload.KERNEL + '.gpuaddon')
    diff = compare_metal(read_addon(addon), read_addon(actual[payload.KERNEL + '.gpuaddon']))
    return previous, old, kernel, addon, dict(image=receipt['file_sha256'], **diff,
        telemetry='ShengPerfV2', seed_equal=True, stock_menu_preserved=True, cpu_interrupts=True,
        guest_window_bytes=10 << 30, firmware_gib=16, gpu_input_ms=200, boot_arguments=['epoch', 'build-tag'],
        outside_use='handoff-only', unsupported_proposal='ENOTSUP', performance='needs-device')


def verify_usb_control(a, meta, work, new, addon, inputs, label, compare):
    previous, receipt, old = verify_tablet(a, work, inputs, label)
    require(receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            label + ' menu mismatch')
    compare(previous, meta)
    expected = ['random-seed']
    sku = None
    if label == 'R13':
        sku = meta.get('tablet_model')
        require(sku == pack['TABLET_MODEL'], 'missing tablet model')
        expected = sorted(expected + pack['TABLET_DELTA'])
    if label == 'R17':
        sku = meta['tablet_model']
        pack['features'].verify(old, 16)
        expected = sorted(expected + [k for _, k in pack['check_memory'](new)])
        import struct
        prior = pack['chosen'](old)
        require(prior.get('darwinboot-memory-size') == struct.pack('<Q', 0x130000000)
                and all(k not in prior for _, k in pack['check_memory'](new)
                        if k != 'darwinboot-memory-size'), 'unexpected R17 handoff')
    if label == 'R16':
        sku = meta['tablet_model']
        pack['features'].verify(old, 16)
    revision = {'R14': 15, 'R15': 16}.get(label)
    if revision:
        sku = meta['tablet_model']
        features = pack['features']
        if revision == 16:
            features.verify(old, 15)
            expected = sorted(expected + list(features.R16_PROPERTIES))
        else:
            expected = sorted(expected + features.R15_CHANGES)
    require(pack['compare'](old, new, sku, ipad_features=revision, memory=label == 'R17')['changed_properties'] == expected,
            'different device tree versus ' + label)
    name = payload.KERNEL + '.gpuaddon'
    control = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
    require(hashlib.sha256(control).hexdigest() == previous['firmware_files'][name]
            and control == addon and len(read_addon(control)) == 68, label + ' runtime mismatch')
    return previous, old, dict(image=receipt['file_sha256'], runtime_changed=[],
                               unchanged_files=68, seed_equal=True, stock_menu_preserved=True,
                               metadata=['epoch', 'build-tag'])


def check_usb_exclusions(before, after):
    # Compare the built-in argument, not a name also found in the optional lite list.
    key = b'owner-staged-apps=1 owner-dataprotect=1 uefi-watchdog=1 disable-jobs='
    old = b'com.apple.cameracaptured,com.apple.CommCenter,com.apple.ReportMemoryException'
    for kernel, expected in ((before, old), (after, old + b',com.apple.fairplayd.A2')):
        require(kernel.count(key) == 1 and key + expected + b' ' in kernel, 'unexpected board job policy')


def verify_r9i(a, meta, work, new, addon):
    previous, receipt, old = verify_tablet(a, work, a.reference_r9i, 'R9I')
    require(receipt['default'] == 'iPadOS 27' and receipt['timeout_ms'] == 5000,
            'wrong R9I menu')
    compare_r9i(previous, meta)
    require(pack['compare'](old, new)['changed_properties'] == ['random-seed'],
            'different device tree versus R9I')
    name = payload.KERNEL + '.gpuaddon'
    control = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
    require(hashlib.sha256(control).hexdigest() == previous['firmware_files'][name],
            'different R9I runtime')
    change = compare_probe(read_addon(control), read_addon(addon))
    return previous, old, dict(image=receipt['file_sha256'], runtime_changed=[change],
                               unchanged_files=67, seed_equal=True, stock_menu_preserved=True,
                               metadata=['epoch', 'build-tag'])


def verify_r8(a, meta, work, new):
    previous, receipt, old = verify_tablet(a, work, a.reference_r8, 'R8')
    compare_r8(previous, meta)
    require(pack['compare'](old, new)['changed_properties'] == ['random-seed'], 'different device tree versus R8')
    return previous, old, dict(image=receipt['file_sha256'], runtime_unchanged=True,
                               graph=check_graph(a.os_root), acoustic_id=2029,
                               usb='device-mux-and-deferred-pm', keys='isolated-user-active',
                               metadata=['epoch', 'build-tag'])


def verify_r7(a, meta, work, new):
    previous, receipt, old = verify_tablet(a, work, a.reference_r7, 'R7')
    compare_r7(previous, meta)
    require(pack['compare'](old, new)['changed_properties'] == ['acoustic-id', 'random-seed'],
            'different device tree versus R7')
    return previous, dict(image=receipt['file_sha256'], runtime_unchanged=True, display_layers=2,
                          diagnostic='log-audio=1', acoustic_id=2029, keys='combined',
                          metadata=['epoch', 'build-tag'])


def verify_r6(a, meta, work):
    image, source = a.reference_r6
    require(image != a.image and image.stat().st_size == menu.SLOT, 'independent R6 menu required')
    reference = argparse.Namespace(**vars(a))
    reference.uefi_fd = a.reference_uefi_fd
    reference.default_os = "android"  # R4 through R8 predate the iPadOS-first menu.
    reference.image, reference.payload, reference.report = image, source, source.with_suffix('.json')
    work.mkdir()
    previous = json.loads(reference.report.read_text())
    receipt = menu.package(reference, work)
    require(receipt['efi_files_compared'] == 8 and receipt['payload_sha256'] == previous['payload_sha256']
            and hashfile(image) == receipt['file_sha256']
            and json.loads(reference.report.read_text()) == previous, 'R6 control mismatch')
    compare_r6(previous, meta)
    return previous, dict(image=receipt['file_sha256'], runtime_unchanged=True, display_layers=2,
                          diagnostic='log-audio=1', metadata=['epoch', 'build-tag'])


def verify_r5(a, meta, work):
    image, source = a.reference_r5
    require(image != a.image and image.stat().st_size == menu.SLOT, 'independent R5 menu required')
    reference = argparse.Namespace(**vars(a))
    reference.uefi_fd = a.reference_uefi_fd
    reference.default_os = "android"  # R4 through R8 predate the iPadOS-first menu.
    reference.image, reference.payload, reference.report = image, source, source.with_suffix('.json')
    work.mkdir()
    previous = json.loads(reference.report.read_text())
    receipt = menu.package(reference, work)
    require(receipt['efi_files_compared'] == 8 and receipt['payload_sha256'] == previous['payload_sha256']
            and hashfile(image) == receipt['file_sha256']
            and json.loads(reference.report.read_text()) == previous, 'R5 control mismatch')
    compare_r5(previous, meta)
    return previous, dict(image=receipt['file_sha256'], kernel_unchanged=False,
                          fixed_efi_files=6, added=['dpu-layers=2'], metadata=['epoch', 'build-tag'])


def verify_reference(a, meta, work):
    tree, image, source = a.reference_r4
    require(tree != a.tree and image.stat().st_size == menu.SLOT, 'expected independent full reference')
    for name in ('scripts/build-boot-runtime.py', 'drivers/DarwinBoot/Test/packed_ramdisk.py'):
        require(hashfile(tree / name) == hashfile(a.tree / name), 'different runtime verification tools')
    reference = argparse.Namespace(**vars(a))
    reference.uefi_fd = a.reference_uefi_fd
    reference.default_os = "android"  # R4 through R8 predate the iPadOS-first menu.
    reference.image, reference.payload, reference.report = image, source, source.with_suffix('.json')
    work.mkdir()
    previous = json.loads(reference.report.read_text())
    receipt = menu.package(reference, work)
    require(receipt['efi_files_compared'] == 8 and receipt['payload_sha256'] == previous['payload_sha256']
            and json.loads(reference.report.read_text()) == previous
            and hashfile(image) == receipt['file_sha256'], 'reference verification failed')
    # Read the reference from its menu independently of its companion payload.
    control_files = [subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
                     for name in (payload.SEED, payload.KERNEL)]
    sheng_data_volume.verify(tree, *control_files)
    compare_r4(previous, meta)
    return tree, dict(image=receipt['file_sha256'], unchanged=['addon', 'trust', 'vroot', 'seed'],
                      boot_options_equal_except=['epoch', 'build-tag'])


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('image', 'payload', 'kshim', 'stock-boot', 'ipados-boot', 'tree', 'os-root',
                'ipsw-cache', 'runtime', 'prelink', 'previous'):
        p.add_argument('--' + arg, type=lambda v: Path(v).resolve(strict=True), required=True)
    p.add_argument('--uefi-fd', type=Path, help='same optional replacement as menu.py')
    p.add_argument('--reference-r4', nargs=3, metavar=('TREE', 'IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the original R4 runtime against its complete control image')
    p.add_argument('--reference-r5', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the R5 control built with the original R4 runtime')
    p.add_argument('--reference-uefi-fd', type=Path, help='pre-R18 32 MiB loader if absent from donor')
    p.add_argument('--reference-r25t', nargs=4, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT', 'REPEAT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R26 only. Unpack an independently checked R25T control and compare its two receipts.')
    p.add_argument('--reference-r22c', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R23 requires the R22C AIR and region control')
    p.add_argument('--reference-r22', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R22C requires the region-only R22 control')
    p.add_argument('--reference-r20', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R22 requires the qualified R20 image, FAT payload and host receipt')
    p.add_argument('--reference-r19', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verified 16 GiB R19 image, FAT payload and host receipt')
    p.add_argument('--reference-r18a', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verified 16 GiB R18A image, FAT payload and host receipt')
    p.add_argument('--reference-r17', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the 16 GiB handoff against the R17 firmware and kernel')
    p.add_argument('--reference-r16', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the input boost with the R16 panel release')
    p.add_argument('--reference-r15', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the four interface fields against the unchanged R15 kernel and runtime')
    p.add_argument('--reference-r14', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the tablet capability release with the last installed R14')
    p.add_argument('--reference-r13', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the AWDL transport and board changes against R13')
    p.add_argument('--reference-r12', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare tablet sensors, display link and suspend against R12')
    p.add_argument('--reference-r11', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the single board job difference against R11')
    p.add_argument('--reference-r10', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the USB service build against the installed R10')
    p.add_argument('--reference-r9i', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify R10 against the installed iPadOS-first R9I')
    p.add_argument('--reference-r8', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R9 against the installed R8 menu')
    p.add_argument('--reference-r7', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R8 against the installed R7 menu')
    p.add_argument('--reference-r6', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R7 against the installed two-layer R6')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--store-stage', type=lambda v: Path(v).resolve(strict=True),
                   help='independent RF02L build to compare with the embedded runtime')
    trials = p.add_mutually_exclusive_group()
    trials.add_argument('--policy-trial', nargs=2, metavar=('PRELINKED', 'NATIVE'),
                        type=lambda v: Path(v).resolve(strict=True),
                        help='verify a separately relinked R23 input policy')
    p.add_argument('--reference-r24', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare an R25 image with the measured R24 control')
    p.add_argument('--reference-r23p', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the R24 graphics change against the measured R23P control')
    p.add_argument('--reference-r23', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R23 policy profiles require the R23 Metal-only control')
    trials.add_argument('--query-trial', nargs=2, metavar=('PRELINKED', 'NATIVE'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify a separate sheng query link against the original R20 runtime tree')
    a = p.parse_args()
    require(not a.out.exists() and not a.out.resolve().is_relative_to(BASE), 'use a new private report path')
    a.default_os = "ipados"
    a.action, a.unixnu, a.report = 'verify', None, a.payload.with_suffix('.json')
    meta = json.loads(a.report.read_text())
    proof = json.loads(a.prelink.read_text())
    require(a.image.stat().st_size == menu.SLOT, 'want a complete B-slot candidate')
    dt = a.ipsw_cache / 'DeviceTree.j820ap.im4p'
    vad = a.os_root / 'Library/Audio/Tunings/AID2029/VAD/graph_configurations.plist'
    require(hashfile(dt) == 'ffdbcd7481ed11069ee6cdb0f8322894c0ec7c49bdedae04b632752047015b90'
            and hashfile(vad) == 'fb4535df6bbb4ea362b2108d607ecd4c216f6bc7f59c012c9ebd47742361a375',
            'different J820AP tree or speaker tuning')
    kernel = a.tree.parent / 'kernel/kernel.macho'
    native_path = a.tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/mach.development.bcm2837.unstripped'
    if a.reference_r25t:
        require(a.policy_trial and not any(v for k, v in vars(a).items()
                if k.startswith('reference_r') and k != 'reference_r25t'), 'ambiguous R26 references')
    else:
        require(all((a.reference_r15, a.reference_r16, a.reference_r17, a.reference_r18a,
                     a.reference_r19, a.reference_r20, a.reference_r22, a.reference_r22c)), 'missing reference')
        require(bool(a.policy_trial) == bool(a.reference_r23), 'missing or extraneous R23 control')
        require(bool(a.policy_trial) == bool(a.reference_r23p), 'missing or extraneous R23P control')
        require(not a.reference_r24 or a.policy_trial, 'extraneous R24 control')
    if a.query_trial or a.policy_trial:
        control = hashfile(kernel)
        kernel, native_path = a.query_trial or a.policy_trial
        trial = json.loads(kernel.with_suffix('.json').read_text())
        require(control == 'a97dfa94e0658599ae512d6bce421b48e3d1572a32498803acc66a4563cd2024'
                and trial['inputs']['native_sha256'] == hashfile(native_path)
                and trial['candidate_sha256'] == proof['candidate_sha256']
                and trial['adreno_abi_sha256'] == proof['adreno_abi_sha256']
                == hashfile(a.tree / 'drivers/Adreno740/NativeAdrenoABI.h')
                and proof['candidate_sha256'] != control, 'foreign trial or runtime baseline')
        if a.policy_trial:
            require(ui.kernel_tag(native_path.read_bytes()) == ui.kernel_tag(kernel.read_bytes()),
                    'policy mode changed in prelink')
    require(proof['independent_prelink'] is True and proof['candidate_sha256'] ==
            meta['kernel_sha256'] == hashfile(kernel) and proof['page_size'] == 16384
            and proof['map_sha256'] == hashfile(kernel.with_suffix('.map.json'))
            and proof['closure_count'] == 57 and proof['reviewed_symbols'] == 13
            and proof['reviewed_data'] == 2 and proof['mapping_complete'] is True
            and proof['missing'] == 0 and proof['stubbed'] <= 6, 'prelink receipt does not match')
    require(not meta['skip_setup'] and meta['panic_screen'] and not meta['hardware_tested']
            and meta['independent_storage_required'] == 'darwin', 'unreviewed payload profile')
    generated = json.loads((a.runtime / 'generated.json').read_text())
    seed = Path(generated['data_ramdisk']).resolve(strict=True)
    require(hashfile(seed) == hashfile(a.previous / 'scratch-data.img'), 'seed differs')
    with tempfile.TemporaryDirectory(prefix='sheng-release-') as tmp:
        w = Path(tmp)
        receipt = menu.package(a, w)
        require(receipt['payload_sha256'] == meta['payload_sha256'] and json.loads(a.report.read_text()) == meta,
                'payload report changed during verification')
        require(receipt['cpu_page_bytes'] == proof['page_size'] == 16384
                and receipt['l2_block_bytes'] == proof['page_size'] ** 2 // 8
                and receipt['firmware_fd_sha256'] == menu.FD_16G
                and receipt['qualified_driver_sha256'] == menu.PE_16G,
                'boot loader and XNU page geometry differ')
        require(receipt['default'] == 'iPadOS 27' and receipt['entries'] == ['Android', 'iPadOS 27']
                and receipt['timeout_ms'] == 5000 and receipt['stock_kernel_equal'] is True
                and receipt['efi_files_compared'] == 8, 'menu profile differs')
        # verify.fat is decoded from the menu by verify_header and unpack, independent of payload.img.
        unpacked = w / 'decoded'
        unpacked.mkdir()
        subprocess.run(['mcopy', '-i', w / 'verify.fat', '-s', '::/EFI', str(unpacked) + '/'], check=True)
        actual = {str(f.relative_to(unpacked)): f.read_bytes() for f in unpacked.rglob('*') if f.is_file()}
        # Keep the current unpacked files for the service checks. The compact
        # FAT and the archived controls only need space during their own check.
        (w / 'verify.fat').unlink()
        manifest = payload.validate_files(actual, meta)
        require(manifest == meta['firmware_files'], 'compact EFI inventory differs')
        sys.path[:0] = [str(a.tree / 'kits/XnuPrelink'), str(HERE / 'sheng-prelink')]
        from kc_image import Image
        from sheng_j820_layout import inspect
        checks = runpy.run_path(str(HERE / 'verify-sheng-prelink.py'))
        record = json.loads(kernel.with_suffix('.json').read_text())
        checks['strict_profile'](record)
        mapping = json.loads(kernel.with_suffix('.map.json').read_text())
        installed = Image(actual[payload.KERNEL])
        native = Image(installed.data, installed.entries['com.apple.kernel'][1])
        names = {name for group in native.symbols().values() for name in group}
        require({'_sheng_key_path_record', '_sheng_key_path_read', '_native_buttons_set_sink'} <= names,
                'missing combined key observations')
        require({'_sheng_request_key_activity', '_sheng_display_key_wake_eligible', '_sheng_usb_ready'} <= names,
                'missing tablet wake or USB integration')
        require(b'com.apple.driver.AppleUSBDeviceMux\0' in actual[payload.KERNEL],
                'missing DeviceMux component')
        require({'_sheng_display_note_logical_blank', '_sheng_ioa2_path'} <= names and
                b'[audio-path] ep=' in actual[payload.KERNEL] and
                b'ConfigurationType' in actual[payload.KERNEL], 'missing R10 integration')
        require('_sheng_network_seen' in names and
                all(t in actual[payload.KERNEL] for t in (
                    b'[usb exits] ld=', b'[usb net] step=', b'[usb svc] t=', b'IONetworkStackUserClient')),
                'missing R11 service observations')
        require({'_sheng_bt_scan_snapshot', '_sheng_bt_scan_enable', '_sheng_als_enabled',
                 '_native_als_stats', '_sheng_dp_probe', '_sheng_tablet_sleep_ready',
                 '_sheng_tablet_sleep_snapshot', '_sheng_sleep_probe', '_sheng_buttons_sleep_ready',
                 '_sheng_audio_sleep_resume', '_sheng_bt_sleep_resume', '_sheng_tablet_sleep_block'} <= names,
                'missing R13 board hooks in the EFI kernel')
        require(all(t in actual[payload.KERNEL] for t in
                    (b'ShengALS\0', b'ShengDiscovery\0', b'ShengSleep\0',
                     b' armcpu-spi-ipi=1 armcpu-self-ipi=1 ',
                     b' platform-sleep-psci=0 platform-sleep-wake-after=15 ')),
                'missing R13 sensor, discovery or PM policy')
        require({'__ZTV18ShengAlsHidService', '_native_als_hid_stats', '_sheng_tablet_als_reading',
                 '_sheng_tablet_als_prepare', '_sheng_tablet_als_changed', '_sheng_bt_discovery_snapshot',
                 '_sheng_wifi_awdl_platform_power'} <= names, 'missing native ALS, radio or sleep integration')
        require(b'[bluetooth discovery]' in actual[payload.KERNEL], 'missing radio snapshot')
        require(b'ShengSleepHistory\0' in actual[payload.KERNEL], 'missing per-cycle PM record')
        require(not {'_sheng_backlight_set_als', '_sheng_als_now_ms', '_sheng_backlight_cancel_als'} & names,
                'iPadOS driver must not own automatic brightness')
        import sheng_ioa2
        import sheng_software_aes
        require(sheng_software_aes.check_image(installed, Image) == proof['service'],
                'missing software service or changed platform bindings in EFI')
        require(sheng_ioa2.check_image(installed, Image) == proof['audio'],
                'compact kernel audio targets differ from prelink')
        require(inspect(installed, record['statistics'], Image) == proof['layout'],
                'compact kernel layout changed')
        require(checks['verify_bindings'](installed, Image, mapping) == proof['reviewed_data'],
                'compact kernel is missing a reviewed data binding')
        require(manifest[payload.KERNEL + '.vroot'] == hashfile(a.previous / 'kernel.macho.vroot')
                and manifest[payload.SEED] == hashfile(seed), 'Data or verified root policy changed')
        old = pack['read_adt']((a.previous / 'kernel.macho.adt').read_bytes())
        new = pack['read_adt'](actual[payload.KERNEL + '.adt'])
        require(meta.get('tablet_model') == pack['TABLET_MODEL'], 'unknown tablet model')
        service = sheng_store.describe(a.store_stage) if a.store_stage else None
        integrated = 'motion_class_sha256' in meta
        require(integrated == (service is not None), 'paired motion class and Store build required')
        if integrated:
            require(a.reference_r25t and meta['motion_class_sha256'] == pack['CLASS_HASH'] and
                    pack['check_integrated_payload'](actual[payload.KERNEL], new,
                        refresh.profile(meta['kernel_args'].split())), 'invalid integrated payload')
        comparison = pack['compare'](old, new, meta['tablet_model'], ipad_features=16, memory=True,
                                     motion=integrated,
                                     apt=bool(a.reference_r24 or a.reference_r25t),
                                     mounted=bool(a.reference_r24 or a.reference_r25t) and
                                     refresh.profile(meta['kernel_args'].split()) in refresh.MOUNTED)
        require(comparison == meta['adt_comparison'], 'different ADT')
        require(all(k in actual[payload.KERNEL] for k in (b'dot-pitch\0', b'dot-pitch-float\0',
                    b'display-boot-rotation\0', b'display-default-color\0')), 'missing tablet panel metadata')
        require(b'ShengAWDL\0' in actual[payload.KERNEL] and b'ShengBLE\0' in actual[payload.KERNEL]
                and '_sheng_bt_ble_snapshot' in names, 'missing BLE or AWDL discovery observations')
        policy = payload.check_kernel(actual[payload.KERNEL])
        policy['compiled_data_volume_matches_seed'] = sheng_data_volume.verify(
            a.tree, actual[payload.SEED], actual[payload.KERNEL])
        policy.update(efi_kernel_sha256=manifest[payload.KERNEL], previous_data_seed_equal=True,
                      previous_root_policy_equal=True)
        addon = actual[payload.KERNEL + '.gpuaddon']
        require(b'logger_s=%u unsupported=%u' in actual[payload.KERNEL]
                and {'_native_aes_kat_status', '_native_aes_interface_status', '_native_aes_unsupported_key'} <= names
                and not ({'_native_aes_local_hw_key_uses', '_native_aes_nonce_key_uses'} & names),
                'unexpected 24A446 provider or diagnostic version')
        require(b'ShengPerfV2\0' in actual[payload.KERNEL] and b'[perf2] seq=' in actual[payload.KERNEL]
                and b'ShengPerfV1\0' not in actual[payload.KERNEL]
                and {'_sheng_bo_spans', '_sheng_bo_saved_bytes', '_sheng_dpu_perf', '_native_dpu9_ubwc_diag',
                     '_memorystatus_available_pages', '_memorystatus_vm_pressure_level',
                     '_vm_page_free_wanted', '_vm_page_free_wanted_privileged'} <= names
                and {'_sheng_perf_sample', '_sheng_watchdog_sample', '_sheng_contact_edges',
                     '_vm_page_pages', '_vm_page_excluded_pages', '_sheng_platform_unsupported',
                     '_sheng_sample_interrupts', '_sheng_gpu_stage', '_sheng_gpu_stage_us',
                     '_native_adreno_scanout_waits', '_native_adreno_fence_wake',
                     '_native_adreno_submit_us', '_sheng_cpu_idle_mach',
                     '_native_adreno_scanout_released'} <= names, 'missing R20 performance counters')
        if a.reference_r25t:
            require({'_sheng_interaction_stamp', '_sheng_gpu_level_resyncs', '_sheng_ui_policy_read',
                     '_sheng_ui_policy_stamp'} <= names, 'missing R26 scheduling telemetry')
            with tempfile.TemporaryDirectory(dir=w) as ref:
                control25 = verify_r25t(a, meta, Path(ref) / 'control25', new, actual, receipt, service=service)
        else:
            r23_meta, r23_tree, files23 = meta, new, actual
            if a.policy_trial:
                require({'_sheng_ui_policy_read', '_sheng_ui_policy_stamp'} <= names, 'missing policy symbols')
                state_meta, state_tree, state_files = meta, new, actual
                if a.reference_r24:
                    with tempfile.TemporaryDirectory(dir=w) as ref:
                        state_meta, state_tree, state_files, control24 = verify_r24(
                            a, meta, Path(ref) / 'control24', new, actual)
                with tempfile.TemporaryDirectory(dir=w) as ref:
                    p_meta, p_tree, p_files, control23p = verify_r23p(
                        a, state_meta, Path(ref) / 'control23p', state_tree, state_files)
                with tempfile.TemporaryDirectory(dir=w) as ref:
                    r23_meta, r23_tree, files23, control23 = verify_r23(
                        a, p_meta, Path(ref) / 'control23', p_tree, p_files)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                c22_meta, c22_tree, filesc22, controlc22 = verify_r22c(
                    a, r23_meta, Path(ref) / 'controlc22', r23_tree, files23)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r22_meta, r22_tree, files22, control22 = verify_r22(
                    a, c22_meta, Path(ref) / 'control22', c22_tree, filesc22)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r20_meta, r20_tree, files20, control20 = verify_r20(
                    a, r22_meta, Path(ref) / 'control20', r22_tree, files22)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r19_meta, r19_tree, files19, control19 = verify_r19(
                    a, r20_meta, Path(ref) / 'control19', r20_tree, files20)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r18_meta, r18_tree, prior18, addon, control18 = verify_r18a(a, r19_meta, Path(ref) / 'control18', r19_tree, files19)
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r17_meta, r17_tree, control17 = verify_usb_control(
                    a, r18_meta, Path(ref) / 'control17', r18_tree, addon, a.reference_r17, 'R17', compare_r17)
                control19['schema'] = verify_perf_schema(actual[payload.KERNEL], governor=bool(a.policy_trial))
                prior17 = subprocess.check_output(['mtype', '-i', Path(ref) / 'control17/verify.fat', '::/' + payload.KERNEL])
                require(hashlib.sha256(prior17).hexdigest() == r17_meta['firmware_files'][payload.KERNEL],
                        'R17 control kernel mismatch')
                check_gpu_tail(prior17, prior18, 200)
                del prior18
                control17.update(guest_window_bytes=10 << 30, firmware_gib=16, excluded_slots=64, outside_slots=64,
                                 outside_use='handoff-only', telemetry='ShengPerfV1', cpu_interrupts=True, unsupported_proposal='ENOTSUP', gpu_input_ms=200,
                                 metadata=['epoch', 'build-tag', 'window-auto'], performance='needs-device')
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r16_meta, r16_tree, control16 = verify_usb_control(
                    a, r17_meta, Path(ref) / 'control16', r17_tree, addon, a.reference_r16, 'R16', compare_r16)
                prior = subprocess.check_output(['mtype', '-i', Path(ref) / 'control16/verify.fat', '::/' + payload.KERNEL])
                require(hashlib.sha256(prior).hexdigest() == r16_meta['firmware_files'][payload.KERNEL],
                        'R16 control kernel mismatch')
                check_gpu_tail(prior, prior17)
                control16.update(gpu_input_ms=[100, 200], other_builtin_args_equal=True,
                                 panel_unchanged=True, service_overrides=[], performance='needs-device')
            with tempfile.TemporaryDirectory(dir=w) as ref:
                r15_meta, r15_tree, control15 = verify_usb_control(
                    a, r16_meta, Path(ref) / 'control15', r16_tree, addon, a.reference_r15, 'R15', compare_r15)
                control15.update(capabilities=sorted(pack['features'].R16_PROPERTIES), kernel_unchanged=False,
                                 service_overrides=[], activation='needs-device')
            control = control14 = None
            if a.reference_r14:
                r14_meta, r14_tree, control14 = verify_usb_control(
                    a, r15_meta, w / 'control14', r15_tree, addon, a.reference_r14, 'R14', compare_r14)
                control14.update(capabilities=pack['features'].R15_CHANGES, service_overrides=[],
                                 radio='awdl-discovery', activation='needs-device')
            require(not a.reference_r4 or control14, 'the historical comparison also needs R14')
            require(bool(a.reference_r4) == bool(a.reference_r5) == bool(a.reference_r6)
                    == bool(a.reference_r7) == bool(a.reference_r8) == bool(a.reference_r9i)
                    == bool(a.reference_r10) == bool(a.reference_r11)
                    == bool(a.reference_r12)
                    == bool(a.reference_r13), 'supply the full historical chain or only the recent controls')
            if a.reference_r4:
                r13_meta, r13_tree, control13 = verify_usb_control(
                    a, r14_meta, w / 'control13', r14_tree, addon, a.reference_r13, 'R13', compare_r13)
                r13_kernel = subprocess.check_output(
                    ['mtype', '-i', w / 'control13/verify.fat', '::/' + payload.KERNEL])
                require(hashlib.sha256(r13_kernel).hexdigest() == r13_meta['firmware_files'][payload.KERNEL],
                        'R13 control kernel mismatch')
                control13.update(awdl='enabled', als='system-only', services_changed=[],
                                 tablet_model=meta['tablet_model'], display_name=pack['TABLET_NAME'], peer_discovery='untested',
                                 data_transfer='untested')
                r12_meta, r12_tree, control12 = verify_usb_control(
                    a, r13_meta, w / 'control12', r13_tree, addon, a.reference_r12, 'R12', compare_r12)
                r12_kernel = subprocess.check_output(
                    ['mtype', '-i', w / 'control12/verify.fat', '::/' + payload.KERNEL])
                require(hashlib.sha256(r12_kernel).hexdigest() == r12_meta['firmware_files'][payload.KERNEL],
                        'R12 control kernel mismatch')
                control12.update(ipi_defaults='both-on', loader_opt_ins=['als=2', 'dp=1', 'platform-sleep=1'],
                                 platform_sleep='WFI-test', external_display='link-probe', services_changed=[])
                r11_meta, r11_tree, control11 = verify_usb_control(
                    a, r12_meta, w / 'control11', r12_tree, addon, a.reference_r11, 'R11', compare_r11)
                prior_kernel = subprocess.check_output(
                    ['mtype', '-i', w / 'control11/verify.fat', '::/' + payload.KERNEL])
                require(hashlib.sha256(prior_kernel).hexdigest() == r11_meta['firmware_files'][payload.KERNEL],
                        'R11 control kernel mismatch')
                check_usb_exclusions(prior_kernel, r12_kernel)
                check_usb_exclusions(prior_kernel, r13_kernel)
                del r13_kernel
                check_usb_exclusions(prior_kernel, actual[payload.KERNEL])
                del r12_kernel
                del prior_kernel
                r10_meta, r10_tree, control10 = verify_usb_control(
                    a, r11_meta, w / 'control10', r11_tree, addon, a.reference_r10, 'R10', compare_r10)
                r9_meta, r9_tree, control9 = verify_r9i(a, r10_meta, w / 'control9', r10_tree, addon)
                r8_meta, r8_tree, control8 = verify_r8(a, r9_meta, w / 'control8', r9_tree)
                r7_meta, control7 = verify_r7(a, r8_meta, w / 'control7', r8_tree)
                control_meta, control6 = verify_r6(a, r7_meta, w / 'control6')
                intermediate, control5 = verify_r5(a, control_meta, w / 'control5')
                _, control = verify_reference(a, intermediate, w / 'control')
        runtime = runpy.run_path(str(HERE / 'verify-sheng-runtime.py'))['verify'](
            a.runtime, a.tree, a.ipsw_cache, seed)
        require(bool(runtime.get('interaction_probe')) == bool(a.reference_r25t), 'wrong interaction probe')
        if a.reference_r25t:
            require(bool(runtime.get('portrait_probe')) == control25['portrait_probe'],
                    'R26D evidence differs between runtime and payload')
            require(bool(runtime.get('edge_probe')) == bool(control25.get('edge_probe')),
                    'R26E evidence differs between runtime and payload')
        require(runtime.get('apple_auth_store') == service, 'independent Store stage mismatch')
        if integrated:
            pack['check_service_profile'](runtime, actual[payload.KERNEL + '.gpuaddon'], True)
        require(runtime['addon_sha256'] == meta['gpu_addon_sha256']
                and runtime['trust_sha256'] == meta['trust_cache_sha256']
                and runtime['driver'] == '19d7e705ad716b3659908a7bc2eb7536de0b65e0'
                and (runtime['files'], runtime['firmware_files'], runtime['cache_entries'],
                     runtime['wallpaper_files'], runtime['wallpaper_references']) == (71 if integrated else 68, 7, 384, 42, 612),
                'wrong runtime revision or incomplete archive')
        saved = w / 'services.json'
        subprocess.run([sys.executable, '-B', HERE / 'check-apple-services.py',
                        '--os-root', a.os_root, '--payload-report', a.report,
                        '--kernel', unpacked / payload.KERNEL, '--addon', unpacked / (payload.KERNEL + '.gpuaddon'),
                        *(['--store-stage', a.store_stage] if integrated else []),
                        '--out', saved], check=True)
        services = json.loads(saved.read_text())
        indexed = [job for group in services['checked'].values() for job in group.values()]
        require(len(indexed) == 75 and len(services['checked']['nearby']) == 8
                and services['final_jobs'] == (718 if integrated else 717)
                and services.get('apple_auth_store') == service
                and len(services['checked']['tablet_ui']) == 14 and len(services['preference_panes']) == 8
                and services['job_visibility_probe'] == 'org.unixnu.sheng-selfcheck'
                and services['os_jobs_preserved'] is True, 'missing service checks')
        radio = json.loads(subprocess.check_output([sys.executable, '-B', HERE / 'verify-awdl-transport.py',
            '--board', BASE / 'board.toml', '--objects', a.tree / 'build/native-legacy-display/board',
            '--kernel', native_path,
            '--payload-report', a.report], text=True))
    if a.query_trial or a.policy_trial:
        require(hashfile(native_path) == trial['inputs']['native_sha256'] and hashfile(kernel) == proof['candidate_sha256'],
                'trial input changed while checking')
    require(hashfile(a.image) == receipt['file_sha256'], 'image changed while checking')
    summary = dict(build='24A446', device='sheng', device_tested=False, release='host-candidate',
                   image=receipt, prelink=proof, storage=policy, board_comparison=comparison,
                   runtime={k: v for k, v in runtime.items() if not k.endswith('_sha256')},
                   radio=radio, services=dict(
                       original=services['original_jobs'], final=services['final_jobs'],
                       job_visibility_probe=services['job_visibility_probe'],
                       checked_jobs=len(indexed), checked_endpoints=sum(len(j['checked_endpoints']) for j in indexed),
                       counts={k: len(v) for k, v in services['checked'].items()},
                       airdrop='needs-device', ambient_brightness='needs-device',
                       account='needs-device', store='needs-device', cloud='needs-device', push='needs-device'))
    summary['tablet_ui'] = dict(added=pack['features'].CHANGES, settings_bundles=services['preference_panes'],
                                service_checks=sorted(services['checked']['tablet_ui']), user_settings_changed=False,
                                runtime_activation='needs-device')
    summary['panel'] = dict(internal_only=True, pixel_dimensions=[3048, 2032], ppi=294,
                            radius_px=66, radius_pt=33, dot_pitch_runtime='needs-device')
    if a.reference_r25t:
        summary['reference_r25t'] = control25
    else:
        if a.policy_trial:
            summary['reference_r23'] = control23
            summary['reference_r23p'] = control23p
            if a.reference_r24:
                summary['reference_r24'] = control24
        summary['reference_r22c'] = controlc22
        summary['reference_r22'] = control22
        summary['reference_r20'] = control20
        summary['reference_r19'] = control19
        summary['reference_r18a'] = control18
        summary['reference_r17'] = control17
        summary['reference_r16'] = control16
        summary['reference_r15'] = control15
        if control14:
            summary['reference_r14'] = control14
        if control:
            summary['reference_r4_to_r5'] = control
            summary['reference_r5_to_r6'] = control5
            summary['reference_r6_to_r7'] = control6
            summary['reference_r7'] = control7
            summary['reference_r8'] = control8
            summary['reference_r9i'] = control9
            summary['reference_r10'] = control10
            summary['reference_r11'] = control11
            summary['reference_r12'] = control12
            summary['reference_r13'] = control13
            summary['new_unavailable_jobs'] = []
            summary['retained_board_exclusions_since_r12'] = ['com.apple.fairplayd.A2']
    with a.out.open('x') as dst:
        print(json.dumps(summary, indent=2), file=dst)
    print('PASS B-slot size, stock inputs, compact EFI, kernel, launch jobs, radio objects, driver, assets and seed.')
    print('Hardware, graphics, networking, authentication and delivery remain unverified.')


if __name__ == '__main__':
    main()
