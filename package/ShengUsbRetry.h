// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// Owned by the USB role thread. Do not poll with an open request, a
// different role or an already powered controller. Never drive hardware
// directly and never substitute configuration data for the system's.
struct ShengUsbRetry {
    static constexpr unsigned MaxChecks = 120;
    unsigned budget = 0;
    uint32_t baseline = 0;
    bool announced = false;
    void begin(bool early, uint32_t powerOns) {
        budget = early ? MaxChecks : 0;
        baseline = powerOns;
        announced = false;
    }
    bool waiting(bool device, uint32_t powerOns) const {
        return device && budget && powerOns == baseline;
    }
    bool check(bool device, bool attached, uint32_t powerOns) {
        if (!waiting(device, powerOns)) {budget = 0; return false;}
        --budget;
        return attached;
    }
    bool announce() {
        if (announced) return false;
        announced = true;
        return true;
    }
    void complete(bool early) {if (!early) budget = 0;}
};
