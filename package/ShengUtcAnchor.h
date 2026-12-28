// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// In-memory boot estimate only. A system time update always supersedes it.
// ArmDTPlatform's floor is the kernel's local build date less one day. Allow
// for its time zone and reject stale or unbounded build-time hints.
struct ShengUtcAnchor {
    uint64_t seconds;
    uint64_t tick;

    bool initial(uint64_t floor, uint64_t utc) {
        if (seconds || !floor || utc < floor || utc - floor > 3 * 86400ULL ||
            utc < 1000000000ULL || utc > 0xffffffffULL) return false;
        seconds = utc;
        tick = 0;
        return true;
    }

    void update(uint64_t utc, uint64_t monotonic) {
        if (utc && utc <= 0xffffffffULL) {
            seconds = utc;
            tick = monotonic;
        }
    }

    bool read(uint64_t monotonic, uint64_t *utc) const {
        if (!utc || !seconds || monotonic < tick || monotonic - tick > 0xffffffffULL - seconds)
            return false;
        *utc = seconds + (monotonic - tick);
        return true;
    }
};
