// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "AppleAuthStoreCompat.h"
#include "compat_policy.h"

// A serial event loop owns this value. A call that timed out is never
// retried while an OS framework might still be serving it.
struct StoreBoot {
    unsigned attempt = 0, known = 0;
    bool online = false, inFlight = false, stopped = false, cooling = false;
    static constexpr unsigned maxTries = 3;
    static constexpr unsigned allTypes = 0x1f;
    static constexpr unsigned required = 0x03;  // iTunesStore and AppleID
    bool canStart() const {
        return online && !inFlight && !stopped && !cooling && attempt < maxTries;
    }
    unsigned begin() {
        if (!canStart()) return 0;
        ++attempt;
        inFlight = true;
        return attempt;
    }
    bool done(unsigned generation, unsigned mask, ShengStoreOutcome status) {
        if (stopped || !inFlight || generation != attempt) return false;
        inFlight = false;
        known = mask & allTypes;
        stopped = (status != SHENG_NO_STOREFRONT && status != SHENG_WAIT_ACCOUNT_TYPES)
                || attempt == maxTries;
        cooling = !stopped;
        return true;
    }
    bool stop() {
        if (stopped) return false;
        stopped = true;
        return true;
    }
};
