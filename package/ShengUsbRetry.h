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
    bool requestedMatch = false;
    // Controller observation is separate from a power request. The first
    // four bits describe PM, device, configuration and preferred configuration.
    enum : uint32_t {
        PM = 0x01u, Descriptors = 0x0eu, Registered = 0x10u, Matched = 0x20u,
        Inactive = 0x40u, InFamily = 0x80u, Visible = 0x300u,
        NubMatched = 0x1000u, BSD = 0x2000u, Sampled = 0x4000u, Requested = 0x8000u,
    };
    void begin(bool early, uint32_t powerOns) {
        budget = early ? MaxChecks : 0;
        baseline = powerOns;
        announced = false;
        requestedMatch = false;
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
    // Repair only a started, attached controller missing from both registry
    // lookups, after the provider has matched and the initial grace period.
    bool shouldRegister(uint32_t flags, bool sameProvider, bool elapsed) {
        constexpr uint32_t must = Sampled | BSD | NubMatched | InFamily;
        constexpr uint32_t busy = Visible | Inactive | Matched | Registered | PM | Descriptors;
        if (requestedMatch || !elapsed || !sameProvider ||
            (flags & must) != must || (flags & busy)) return false;
        requestedMatch = true;
        return true;
    }
    static bool configured(uint32_t flags) {
        constexpr uint32_t must = Sampled | InFamily | Registered | Matched | PM;
        return (flags & must) == must && (flags & Descriptors) && !(flags & Inactive);
    }
    void complete(bool early) {if (!early) budget = 0;}
};
