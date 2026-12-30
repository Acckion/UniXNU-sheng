#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read RF01 motion counters over an existing, paired USB connection. No raw vectors."""
import argparse
import asyncio
import hashlib
import json
import struct
import sys
import time

FIELDS = ('link found published active screen accel gyro mag orient fusion state '
          'drops hid_errors ssc_errors requests spu generation calibration north').split()
ROW = struct.Struct('<' + 'I' * len(FIELDS))
POSE = ('unknown', 'portrait', 'portrait-upside-down', 'landscape-left',
        'landscape-right', 'face-up', 'face-down')


DETAIL = ('version driver spu_open spu_ok spu_command reads reports poses replays auto_replays '
          'probe left_ms gyro_samples mag_samples gyro_peak_mrad_s mag_min_nt mag_max_nt mag_changes '
          'fused north_updates epoch spu_close read_ready reset_reports requested_us '
          'hid_state hid_changes hid_invalid').split()
DETAIL_ROW = struct.Struct('<' + 'I' * len(DETAIL))
STAGE = ('disabled', 'waiting', 'running', 'paused', 'done')
DRIVER = ('bound', 'orientation', 'client', 'usage', 'elements')


ENDPOINTS = ('accel', 'gyro', 'mag', 'device', 'compass')
MASKS = ('bound', 'usage', 'client', 'child', 'clock64', 'timed')
DELIVERY = (['version', *MASKS] + [key + '_' + field for field in ('us', 'calls', 'on')
                                  for key in ENDPOINTS] + ['device_events', 'compass_events', 'bad_features'])
DELIVERY_ROW = struct.Struct('<' + 'I' * len(DELIVERY))


def decode_delivery(raw):
    if not isinstance(raw, bytes) or len(raw) != DELIVERY_ROW.size:
        raise ValueError('motion delivery layout')
    data = dict(zip(DELIVERY, DELIVERY_ROW.unpack(raw)))
    if data['version'] != 1 or any(data[key] & ~0x47 for key in MASKS):
        raise ValueError('motion delivery bounds')
    for child, parent in (('usage', 'bound'), ('client', 'bound'), ('child', 'bound'),
                          ('clock64', 'child'), ('timed', 'clock64')):
        if data[child] & ~data[parent]:
            raise ValueError('motion delivery parent mask')
    for key in ENDPOINTS:
        interval = data[key + '_us']
        if interval and not 10000 <= interval <= 1000000:
            raise ValueError('motion request interval')
    return data


def decode_detail(raw):
    if not isinstance(raw, bytes) or len(raw) != DETAIL_ROW.size:
        raise ValueError('motion detail layout')
    data = dict(zip(DETAIL, DETAIL_ROW.unpack(raw)))
    if (data['version'] != 1 or data['driver'] & ~31 or data['probe'] >= len(STAGE) or
            data['left_ms'] > 120000 or data['hid_state'] >= len(POSE)):
        raise ValueError('motion detail bounds')
    data['consumer'] = [name for bit, name in enumerate(DRIVER) if data['driver'] & (1 << bit)]
    data['status'] = STAGE[data['probe']]
    data['hid_pose'] = POSE[data['hid_state']]
    return data


def decode(registry):
    """Ignore unrelated properties. Never return or log the registry itself."""
    values = set()
    pending = [registry]
    while pending:
        item = pending.pop()
        if isinstance(item, (list, tuple)):
            pending.extend(item)
        elif isinstance(item, dict):
            if 'ShengMotion' in item:
                raw = item['ShengMotion']
                if not isinstance(raw, bytes) or len(raw) != ROW.size:
                    raise ValueError('motion counter layout')
                detail = item.get('ShengMotionDetail')
                if 'ShengMotionDetail' in item:
                    decode_detail(detail)
                delivery = item.get('ShengMotionDelivery')
                if 'ShengMotionDelivery' in item:
                    decode_delivery(delivery)
                display = item.get('ShengMotionDisplay')
                if 'ShengMotionDisplay' in item:
                    if not isinstance(display, bytes) or len(display) != 12:
                        raise ValueError('display preference layout')
                    mode, mobile, root = struct.unpack('<III', display)
                    if mode not in (1, 2) or mobile > 255 or root > 255:
                        raise ValueError('display preference result')
                values.add((raw, detail, delivery, display))
            pending.extend(v for v in item.values() if isinstance(v, (dict, list, tuple)))
    if not values:
        return None
    if len(values) != 1:
        raise ValueError('ambiguous motion record')
    raw, detail, delivery, display = values.pop()
    stats = dict(zip(FIELDS, ROW.unpack(raw)))
    if display is not None:
        mode, mobile, root = struct.unpack('<III', display)
        stats['display_pref'] = dict(mode='add' if mode == 1 else 'undo',
                                     mobile_errno=mobile, root_errno=root)
    if detail is not None:
        stats['detail'] = decode_detail(detail)
    if delivery is not None:
        stats['delivery'] = decode_delivery(delivery)
    if (stats['link'] not in (0, 1, 2, 0xffffffff) or stats['state'] >= len(POSE)
            or stats['screen'] > 1 or stats['north'] > 1 or stats['calibration'] > 1
            or stats['found'] & ~0x87 or stats['published'] & ~0xc7 or stats['active'] & ~0x87):
        raise ValueError('motion counter bounds')
    stats['pose'] = POSE[stats['state']]
    if stats['link'] == 0xffffffff:
        stats['link'] = -1
    return stats


MOTION_CLASS_SHA256 = '03487739cef9b7765a287c42ce75e15ac619a402726b0e6f82873298a65dd656'


def motion_class(product):
    if not isinstance(product, dict):
        return 'unavailable'
    if 'product-id' not in product:
        return 'absent'
    value = product['product-id']
    if isinstance(value, bytes) and len(value) == 20 and hashlib.sha256(value).hexdigest() == MOTION_CLASS_SHA256:
        return 'j820ap'
    return 'other'


async def sample(seconds):
    from pymobiledevice3.usbmux import list_devices
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    devices = [item for item in await asyncio.wait_for(list_devices(), 5) if item.connection_type == 'USB']
    if len(devices) != 1:
        raise SystemExit('Connect just the paired RF01 tablet over USB.')
    client = await asyncio.wait_for(create_using_usbmux(serial=devices[0].serial, autopair=False,
                                                       connection_type='USB'), 10)
    try:
        if not client.paired or client.product_type != 'iPad17,3' or client.all_values.get('BuildVersion') != '24A446':
            raise SystemExit('Expected a paired, unlocked 24A446 tablet with the sheng profile.')
        async with DiagnosticsService(client) as service:
            start = time.monotonic()
            for _ in range(seconds):
                product = await asyncio.wait_for(service.ioregistry(name='product'), 5)
                data = decode(product)
                if data is None:
                    data = decode(await asyncio.wait_for(service.ioregistry(ioclass='QcomQshSensorDevice'), 5))
                if data is None:
                    raise SystemExit('No RF01 motion property. Check the boot tag and [motion] line in the boot log.')
                print(json.dumps(dict(motion_class=motion_class(product), elapsed_ms=round((time.monotonic()-start)*1000), **data)), flush=True)
                if _ + 1 < seconds:
                    await asyncio.sleep(1)
    finally:
        await client.close()


def self_test():
    values = [2, 0x87, 0xc7, 0x87, 1, 200, 200, 180, 9, 179, 4, 0, 0, 0, 3, 1, 1, 1, 1]
    valid = {'ShengMotion': ROW.pack(*values), 'unrelated': 'discard'}
    got = decode({'children': [valid, valid]})
    assert got == dict(zip(FIELDS, values), pose='landscape-right')
    for code, mode in ((1, 'add'), (2, 'undo')):
        trial = dict(valid, ShengMotionDisplay=struct.pack('<III', code, 17, 0))
        assert decode(trial)['display_pref'] == dict(mode=mode, mobile_errno=17, root_errno=0)
    assert decode({'children': []}) is None
    extra = [1, 31, 1, 1, 2, 4, 3, 2, 1, 1, 2, 81000, 33, 22, 1234,
             40123, 43500, 9, 22, 12, 2, 1, 4, 1, 20000, 4, 3, 0]
    example = dict(valid, ShengMotionDetail=DETAIL_ROW.pack(*extra))
    parsed = decode({'children': [example, example]})
    assert parsed['detail']['consumer'] == list(DRIVER)
    assert parsed['detail']['status'] == 'running' and parsed['detail']['mag_min_nt'] == 40123
    assert parsed['detail']['hid_pose'] == parsed['pose'] == 'landscape-right'
    assert 'detail' not in decode([valid, {'ShengMotionDetail': example['ShengMotionDetail']}])
    corrupted = [[valid, example], [example, dict(example, ShengMotionDetail=b'')]]
    corrupted.extend(dict(valid, ShengMotionDisplay=v) for v in
                     (None, b'', 0, bytes(12), struct.pack('<III', 1, 0, 65535)))
    proof = [1, 0x47, 0x47, 0x47, 0x43, 0x43, 0x41, 40000, 0, 0, 10000, 0,
             1, 0, 2, 1, 2, 1, 0, 1, 1, 1, 33, 27, 0]
    latest = dict(example, ShengMotionDelivery=DELIVERY_ROW.pack(*proof))
    assert DELIVERY_ROW.size == 100
    got = decode([latest, latest])['delivery']
    assert got['device_on'] == 1 and got['device_us'] == 10000 and got['compass_events'] == 27
    assert got['timed'] == 0x41 and got['mag_calls'] == 2
    assert 'delivery' not in decode([example, {'ShengMotionDelivery': latest['ShengMotionDelivery']}])
    corrupted.append([latest, example])
    corrupted.extend(dict(example, ShengMotionDelivery=v) for v in (None, {}, b'', b'0' * 96))
    for k, bad in ((0, 0), (1, 0x80), (1, 0x43), (4, 0x40), (5, 0x40), (6, 0x47), (7, 500), (11, 1000001)):
        invalid = proof.copy()
        invalid[k] = bad
        corrupted.append(dict(example, ShengMotionDelivery=DELIVERY_ROW.pack(*invalid)))
    for k, bad in ((0, 2), (1, 32), (10, 5), (11, 120001), (25, 7)):
        altered = extra.copy()
        altered[k] = bad
        corrupted.append(dict(valid, ShengMotionDetail=DETAIL_ROW.pack(*altered)))
    corrupted.extend(dict(valid, ShengMotionDetail=v) for v in (None, {}, b'0' * 116))
    for invalid in corrupted:
        try:
            decode(invalid)
        except ValueError:
            continue
        raise AssertionError('accepted conflicting or invalid detail')
    for invalid in (None, b'', b'x' * (ROW.size + 1), ROW.pack(*([99] * len(FIELDS)))):
        try:
            decode({'ShengMotion': invalid})
        except ValueError:
            continue
        raise AssertionError('accepted invalid input')
    try:
        decode([valid, {'ShengMotion': bytes(ROW.size)}])
    except ValueError:
        print('PASS RF01, RF01A and RF01B USB counter schemas, bounds and duplicate handling')
        return
    raise AssertionError('accepted conflicting input')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true', help='test invented data without connecting')
    parser.add_argument('--seconds', type=int, default=1, help='number of snapshots, once per second (1-600)')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif not 1 <= args.seconds <= 600:
        parser.error('expected 1 to 600')
    else:
        try:
            asyncio.run(sample(args.seconds))
        except Exception as error:
            # Library messages may contain portions of IORegistry.
            sys.exit(f'USB motion query failed ({type(error).__name__}). Check pairing, build and connection.')
