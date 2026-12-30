/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "SensorsHid.h"
#include "fuxi_sensors_hid.h"

/* At the HID boundary each time child and its parent use one Mach tick.
 * The QSH reports and SPU reply keep their original units. Do not alter
 * the sensor interval feature, magnetic field or 88-byte fusion payload. */
enum { SHENG_WIRE_DESCRIPTOR = 128, SHENG_WIRE_REPORT = 21 };

static inline int sheng_wire_vector(unsigned kind)
{
    return kind == PaganiSensorAccel || kind == PaganiSensorGyro;
}

static inline size_t sheng_wire_descriptor(unsigned kind, uint8_t *out, size_t capacity)
{
    if (!out || (kind > PaganiSensorMag && kind != SNS_HID_ORIENT)) return 0;
    size_t length = 0;
    const uint8_t *source = fuxi_sensor_descriptor((int)kind, &length);
    if (!source || !length || length > capacity || source[length - 1] != 0xc0) return 0;
    if (!sheng_wire_vector(kind)) {
        __builtin_memcpy(out, source, length);
        return length;
    }
    /* Insert a physical Apple Vendor Message in input report 1.
     * Reset the decimal exponent inherited from the three axis fields.
     * The single vendor usage spans the full eight little-endian bytes. */
    static const uint8_t timeChild[] = {
        0x06,0x00,0xff, 0x09,0x23, 0xa1,0x00, 0x55,0x00,
        0x15,0x00, 0x26,0xff,0x00, 0x06,0x15,0xff, 0x09,0x02,
        0x95,0x08, 0x75,0x08, 0x81,0x02, 0xc0,0xc0
    };
    --length;
    if (sizeof timeChild > capacity - length) return 0;
    __builtin_memcpy(out, source, length);
    __builtin_memcpy(out + length, timeChild, sizeof timeChild);
    return length + sizeof timeChild;
}

static inline size_t sheng_wire_report(unsigned kind, const uint8_t *source, size_t length,
                                       uint64_t tick, uint8_t *out, size_t capacity)
{
    if (!source || !out || !tick || (kind > PaganiSensorMag && kind != SNS_HID_ORIENT) ||
        length != (kind == SNS_HID_ORIENT ? 10u : 13u) || source[0] != 1) return 0;
    const size_t prefix = kind == SNS_HID_ORIENT ? 2u : 13u;
    const size_t total = prefix + (kind == PaganiSensorMag ? 0u : 8u);
    if (total > capacity) return 0;
    __builtin_memcpy(out, source, prefix);
    for (size_t i = prefix; i < total; i++) out[i] = (uint8_t)(tick >> (8 * (i - prefix)));
    return total;
}
