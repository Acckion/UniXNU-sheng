#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Cross-check a private sheng release from the two operating systems down to the archive entries."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

from sheng import sheng_data_volume, sheng_refresh as refresh, sheng_ui_policy as ui
from sheng_addon import read as read_addon, require
from sheng_release.common import BASE, HERE, TOOLS, hashfile, menu, pack, payload
from sheng_release.options import parse_options

# Retain the comparison functions imported by existing offline callers via runpy.
from sheng_release.compare import (
    check_gpu_tail, check_graph, compare_graphics, compare_interaction, compare_metal,
    compare_policy, compare_probe, compare_r10, compare_r11, compare_r12, compare_r13,
    compare_r14, compare_r15, compare_r16, compare_r17, compare_r18a, compare_r22,
    compare_r4, compare_r5, compare_r6, compare_r7, compare_r8, compare_r9i, compare_tablet,
    compare_usb_control, verify_perf_schema, verify_producer_wake, verify_tablet,
)
from sheng_release.history import (
    check_usb_exclusions, verify_r18a, verify_r19, verify_r20, verify_r22, verify_r22c,
    verify_r23, verify_r23p, verify_r24, verify_r5, verify_r6, verify_r7, verify_r8,
    verify_r9i, verify_reference, verify_usb_control,
)


def check_r25t_tree(old, new, *, integrated):
    """Validate both mounts before comparing the remaining R25T properties."""
    from sheng import sheng_display_mount as mount
    import tomllib

    mount.verify_angles(old, motion=False)
    mount.verify_angles(new, motion=integrated)
    seed = 'random-seed'
    a, b = pack['chosen'](old)[seed], pack['chosen'](new)[seed]
    require(len(a) == len(b) == 256 and a != b, 'R26 invalid or reused seed')
    expected_fixups = b"".join(value.encode() + b"\0" for value in
                               tomllib.loads((BASE / "board.toml").read_text())["payload"].get("text_fixups", []))
    require((pack['chosen'](new).get("text-fixups") or b"") == expected_fixups,
            'missing signed text fixups in the boot device tree')
    expected = {p: dict(props) for p, props in old.items()}
    expected[mount.CHOSEN][seed] = b
    expected[mount.CHOSEN]["text-fixups"] = expected_fixups
    if integrated:
        require(pack["PRODUCT"] in old and "product-id" not in old[pack["PRODUCT"]], 'unexpected baseline class')
        expected[pack["PRODUCT"]]["product-id"] = pack["public_class"](new)
        expected[mount.CHOSEN][mount.BOOT_KEY] = new[mount.CHOSEN][mount.BOOT_KEY]
        expected[mount.PANEL][mount.ROTATION] = new[mount.PANEL][mount.ROTATION]
    require(expected == new, 'R26 device tree drift')


def verify_r25t(a, meta, work, new, actual, receipt, *, integrated=False):
    """Re-extract both images, anchoring the check at the per-unit R25T archive."""
    from sheng import sheng_display_mount as mount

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
    check_r25t_tree(old, new, integrated=integrated)
    def entry(name):
        data = subprocess.check_output(['mtype', '-i', work / 'verify.fat', '::/' + name])
        require(hashlib.sha256(data).hexdigest() == previous['firmware_files'][name], 'R25T entry mismatch')
        return data
    addon = payload.KERNEL + '.gpuaddon'
    before, after = read_addon(entry(addon)), read_addon(actual[addon])
    metal = compare_metal(before, after, integrated=integrated)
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
                display_degrees=list(mount.degrees(motion=integrated)), supports_apt=True, vsync_hz=120,
                gpu_input_ms=200, common_tree_except_seed=not integrated, window_gib=10,
                **({"verified_tablet_class": True} if integrated else {}),
                performance='needs-device', portrait='needs-device', temperature='needs-device')


def control_path(a):
    """Keep a full rebuild's runtime and driver checks on its own tree."""
    staged = a.tree.parent / 'kernel/kernel.macho'
    if a.control_kernel is None:
        return staged
    require(a.reference_r25t and a.policy_trial and staged.samefile(a.policy_trial[0])
            and a.policy_trial[1].is_relative_to(a.tree), 'control requires a matching R26 build tree')
    return a.control_kernel


def main():
    os.umask(0o077)
    a = parse_options(__doc__)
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
    kernel = control_path(a)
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
        baseline = kernel
        baseline_hash = hashfile(baseline)
        kernel, native_path = a.query_trial or a.policy_trial
        trial = json.loads(kernel.with_suffix('.json').read_text())
        require(baseline_hash == 'a97dfa94e0658599ae512d6bce421b48e3d1572a32498803acc66a4563cd2024'
                and trial['inputs']['native_sha256'] == hashfile(native_path)
                and trial['candidate_sha256'] == proof['candidate_sha256']
                and trial['adreno_abi_sha256'] == proof['adreno_abi_sha256']
                == hashfile(a.tree / 'drivers/Adreno740/NativeAdrenoABI.h')
                and proof['candidate_sha256'] != baseline_hash, 'foreign trial or runtime baseline')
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
        from sheng import sheng_ioa2
        from sheng import sheng_software_aes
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
        integrated = 'motion_class_sha256' in meta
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
                control25 = verify_r25t(a, meta, Path(ref) / 'control25', new, actual, receipt, integrated=integrated)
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
        if integrated:
            pack['check_service_profile'](runtime, actual[payload.KERNEL + '.gpuaddon'], True)
        require(runtime['addon_sha256'] == meta['gpu_addon_sha256']
                and runtime['trust_sha256'] == meta['trust_cache_sha256']
                and runtime['driver'] == '19d7e705ad716b3659908a7bc2eb7536de0b65e0'
                and runtime.get('account_services') == 'apple_auth_store'
                and runtime.get('installer') == 'appsync'
                and runtime['files'] == len(read_addon(actual[payload.KERNEL + '.gpuaddon']))
                and (runtime['firmware_files'], runtime['cache_entries'],
                     runtime['wallpaper_files'], runtime['wallpaper_references']) == (7, 384, 42, 612),
                'wrong runtime revision or incomplete archive')
        saved = w / 'services.json'
        subprocess.run([sys.executable, '-B', HERE / 'check-apple-services.py',
                        '--os-root', a.os_root, '--payload-report', a.report,
                        '--kernel', unpacked / payload.KERNEL, '--addon', unpacked / (payload.KERNEL + '.gpuaddon'),
                        '--out', saved], check=True)
        services = json.loads(saved.read_text())
        indexed = [job for group in services['checked'].values() for job in group.values()]
        require(len(indexed) == 75 and len(services['checked']['nearby']) == 8
                and services['final_jobs'] == 720
                and len(services['checked']['tablet_ui']) == 14 and len(services['preference_panes']) == 8
                and services['job_visibility_probe'] == 'org.unixnu.sheng-selfcheck'
                and services['os_jobs_preserved'] is True, 'missing service checks')
        radio = json.loads(subprocess.check_output([sys.executable, '-B', HERE / 'lab/verify-awdl-transport.py',
            '--board', BASE / 'board.toml', '--objects', a.tree / 'build/native-legacy-display/board',
            '--kernel', native_path,
            '--payload-report', a.report], text=True))
    if a.query_trial or a.policy_trial:
        require(hashfile(baseline) == baseline_hash and hashfile(native_path) == trial['inputs']['native_sha256']
                and hashfile(kernel) == proof['candidate_sha256'],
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
