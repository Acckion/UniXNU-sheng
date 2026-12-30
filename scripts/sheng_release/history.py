# SPDX-License-Identifier: GPL-3.0-only
"""Replay archived control releases. These checks never select a deployment target."""
import argparse
import hashlib
import json
import subprocess

from sheng import sheng_data_volume, sheng_refresh as refresh, sheng_ui_policy as ui
from sheng_addon import read as read_addon, require
from .common import hashfile, menu, pack, payload
from .compare import (
    check_gpu_tail, check_graph, compare_graphics, compare_metal, compare_policy, compare_probe,
    compare_r4, compare_r5, compare_r6, compare_r7, compare_r8, compare_r9i, compare_r18a,
    compare_r22, verify_perf_schema, verify_producer_wake, verify_tablet,
)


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
