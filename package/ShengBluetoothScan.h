/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#ifndef SHENG_BLUETOOTH_SCAN_H
#define SHENG_BLUETOOTH_SCAN_H

// WCN7850 shares discovery time between Classic inquiry and LE. Keep Apple's
// command sequence intact. Pace only an already requested, high-duty active
// 1M scan during an accepted general inquiry. All times below are monotonic.
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

// On 24A446, leave BLE scan windows to bluetoothd and the chip's own
// coexistence controller. Only explicit diagnostics request the software
// clamp, which injects an extra LE scan command on AWDL transitions.
static inline bool sheng_bt_manual_awdl_coex(uint32_t policy, uint32_t active) {
    return policy == 1u && active != 0;
}

enum { ShengBtScanWords = 24, ShengBtBleWords = 19 };
struct sheng_bt_scan {
    uint64_t start, expires;
    uint32_t requests, accepted, complete, cancelled, failures, first_ms, best_ms;
    uint32_t last_length, last_limit, last_count, total_count, observed, changed;
    uint32_t interval, window, sent_interval, with_results, scan_error;
    bool running, enabled;
    // ShengBLE v1. Each row holds queued requests, successful completions,
    // errors and the last error code. For enable commands count OFF separately.
    uint32_t ble[4][4], off[2];
};

static inline uint16_t sheng_bt_get16(const uint8_t *p) {
    return (uint16_t)(p[0] | ((unsigned)p[1] << 8));
}

// HCI LE commands, legacy and extended. Never read addresses, advertising
// data, handles or scan responses. One executor owns commands and replies.
static inline unsigned sheng_ble_group(unsigned op) {
    switch (op) {
    case 0x200a: case 0x2039: return 0; // advertising enable
    case 0x200c: case 0x2042: return 1; // scan enable
    case 0x2008: case 0x2037: return 2; // advertising data
    case 0x2006: case 0x2036: return 3; // advertising parameters
    default: return 4;
    }
}

static inline void sheng_bt_stop(struct sheng_bt_scan *s) {
    s->running = false;
    s->start = s->expires = 0;
}

static inline void sheng_bt_command(struct sheng_bt_scan *s, uint8_t *c, size_t n,
                                    uint64_t t, bool coex) {
    // H4 packet type has already been removed. No partial commands here.
    if (!c || n < 3u || n != (size_t)c[2] + 3u) return;
    unsigned op = sheng_bt_get16(c);
    unsigned group = sheng_ble_group(op);
    if (group < 2) {
        if (n >= 4 && c[3] == 1) ++s->ble[group][0];
        if (n >= 4 && c[3] == 0) ++s->off[group];
    } else if (group < 4) ++s->ble[group][0];
    if (op == 0x0401u) {
        sheng_bt_stop(s);
        if (n != 8 || c[3] != 0x33 || c[4] != 0x8b || c[5] != 0x9e ||
            !c[6] || c[6] > 0x30) return; // general inquiry only
        uint64_t duration = 1280000000ULL * c[6];
        if (t + duration < t) return;
        s->start = t;
        s->expires = t + duration;
        ++s->requests;
        s->last_length = c[6];
        s->last_limit = c[7];
        s->last_count = s->first_ms = 0;
        return;
    }
    if (op == 0x0402u || op == 0x0c03u) {
        if (op == 0x0402u && s->expires) ++s->cancelled;
        sheng_bt_stop(s);
        return;
    }
    if (op != 0x2041u && op != 0x200bu) return;
    if (!s->running || t < s->start || t >= s->expires) {
        if (t < s->start || t >= s->expires) sheng_bt_stop(s);
        return;
    }
    uint8_t *entry;
    if (op == 0x2041u) {
        // One 1M PHY, no accept-list policy. Do not touch coded or multi-PHY.
        if (n != 11 || c[3] > 3 || c[4] != 0 || c[5] != 1) return;
        entry = c + 6;
    } else {
        if (n != 10 || c[8] > 3 || c[9] != 0) return;
        entry = c + 3;
    }
    if (entry[0] != 1) return;
    unsigned interval = sheng_bt_get16(entry + 1), window = sheng_bt_get16(entry + 3);
    if (window < 4 || window > interval || interval > 160) return;
    ++s->observed;
    s->window = window;
    s->sent_interval = s->interval = interval;
    // Linux Bluetooth also doubles the interval when both searches run.
    // Cap the on-air change to requests that would occupy >= half the radio.
    if (!s->enabled || coex || window * 2 < interval || s->scan_error) return;
    unsigned paced = interval * 2;
    entry[1] = (uint8_t)paced;
    entry[2] = (uint8_t)(paced >> 8);
    s->sent_interval = paced;
    ++s->changed;
}

static inline void sheng_bt_event(struct sheng_bt_scan *s, const uint8_t *e, size_t n,
                                  uint64_t t) {
    if (n < 2 || n != (size_t)e[1] + 2u) return;
    if ((e[0] == 0x0e && n >= 6) || (e[0] == 0x0f && n == 6)) {
        bool complete = e[0] == 0x0e;
        unsigned group = sheng_ble_group(sheng_bt_get16(e + (complete ? 3 : 4)));
        unsigned status = e[complete ? 5 : 2];
        if (group < 4) {
            if (status) { ++s->ble[group][2]; s->ble[group][3] = status; }
            else if (complete) ++s->ble[group][1];
        }
    }
    if (e[0] == 0x0fu && n == 6 && sheng_bt_get16(e + 4) == 0x0401u) {
        if (e[2]) { ++s->failures; sheng_bt_stop(s); }
        else if (s->expires && t >= s->start && t < s->expires && !s->running) {
            ++s->accepted; s->running = true;
        }
    } else if (e[0] == 0x01u && n == 3) {
        if (s->running) ++s->complete;
        if (e[2]) ++s->failures;
        sheng_bt_stop(s);
    } else if (e[0] == 0x0eu && n >= 6) {
        unsigned op = sheng_bt_get16(e + 3);
        if ((op == 0x2041u || op == 0x200bu) && e[5]) ++s->scan_error;
    } else if ((e[0] == 2 || e[0] == 0x22 || e[0] == 0x2f) && n >= 3 && e[2] &&
               s->running && t >= s->start && t <= s->expires) {
        if (!s->last_count) {
            s->first_ms = (uint32_t)((t - s->start) / 1000000ULL);
            if (!s->with_results || s->first_ms < s->best_ms) s->best_ms = s->first_ms;
            ++s->with_results;
        }
        s->last_count += e[2];
        s->total_count += e[2];
    }
}

#ifdef __cplusplus
extern "C" {
#endif
struct qbt;
void sheng_bt_scan_enable(struct qbt *controller, bool enabled);
void sheng_bt_scan_snapshot(const struct qbt *controller, uint32_t *words);
void sheng_bt_ble_snapshot(const struct qbt *controller, uint32_t *words);
#ifdef __cplusplus
}
#endif
#endif
