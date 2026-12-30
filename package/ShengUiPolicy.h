// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// sheng 24A446. Adapt the 600/1000 Gold ramp and first input tier from
// Kerfand/UniXNU-fuxi 9113271. Keep this board's ceilings and hold timers.
namespace sheng_ui {
enum Mode : uint32_t { Observe = 0, Gold = 1, Memory = 2 };
constexpr Mode kMode = Observe;

struct Conditions {
    bool automatic, lit, fresh, blocked;
    int32_t hotMC, memoryMC;
    uint32_t pressure, gpuBusy;
};

inline bool allowed(const Conditions &s) {
    // Missing sensors or unknown pressure cannot authorize an extra vote.
    return s.automatic && s.lit && s.fresh && !s.blocked && !s.pressure &&
           s.hotMC > 0 && s.hotMC < 84000 && s.memoryMC > 0 && s.memoryMC < 80000;
}

inline bool gold(const Conditions &s, bool frame, bool boost, uint64_t busy,
                 unsigned current, unsigned wanted, unsigned limit) {
    return allowed(s) && frame && !boost && s.gpuBusy && s.gpuBusy < 500u &&
           busy >= 600u && busy < 700u && current < limit && wanted < limit;
}

struct MemoryState {
    uint64_t cooldownNs;
    bool temporary, disabled;
    void tick(uint64_t ns) {
        cooldownNs = ns < cooldownNs ? cooldownNs - ns : 0;
    }
    bool possible(const Conditions &s, bool contact, bool boost, bool frame, uint32_t tier,
                  uint32_t wanted, uint32_t cap, bool pending) const {
        return contact && boost && !frame && !tier && !wanted && cap >= 1 &&
               !pending && !cooldownNs && !disabled && allowed(s);
    }
    void requested(bool success, bool inFlight) {
        cooldownNs = 250000000ull;
        // A timeout does not cancel the command. Bound late completions too.
        temporary = success || inFlight;
        if (!success) disabled = true;
    }
    uint64_t hold(uint64_t normal, uint32_t wanted, uint32_t current,
                  const Conditions &s, bool pending) {
        // Never shorten an ordinary vote. Hand control back as soon as normal
        // work wants bandwidth. A lone touch expires after 32 ms of low demand.
        if (wanted || (!pending && current != 1u)) temporary = false;
        if (!temporary) return normal;
        if (!allowed(s)) return 0;
        return normal < 32000000ull ? normal : 32000000ull;
    }
};

// Exactly one writer (the governor). Snapshot attempts are bounded and never
// block either worker. Missing observations remain distinguishable from zero.
enum Index : unsigned {
    Profile, Valid, Windows, Frames, Boosted, Headroom, GoldPossible,
    GoldRequested, GoldRaised, Contacts, BcmReady, MemoryPossible,
    MemoryRequested, MemorySent, TierOne, TierTwo, Limited, Failures, GpuBusy,
#if defined(SHENG_R26)
    Adaptive, Sustained, ReleasedTail, ReducedLittle, ReducedGold, ReducedPrime, Eligible, LightIdle,
#endif
    Count
};
#if defined(SHENG_R26)
static_assert(Count == 27u, "sync with sheng_perf.py");
#else
static_assert(Count == 19u, "sync with sheng_perf.py");
#endif
struct Counters {
    uint32_t v[Count];
};
struct Publication {
    uint32_t sequence;
    uint32_t data[Count];
    void publish(const Counters &c) {
        uint32_t n = __atomic_load_n(&sequence, __ATOMIC_RELAXED);
        __atomic_store_n(&sequence, n + 1u, __ATOMIC_RELAXED);
        __atomic_thread_fence(__ATOMIC_RELEASE);
        for (unsigned i = 0; i < Count; ++i)
            __atomic_store_n(&data[i], c.v[i], __ATOMIC_RELAXED);
        __atomic_store_n(&sequence, n + 2u, __ATOMIC_RELEASE);
    }
    bool read(Counters &c) const {
        for (unsigned t = 0; t < 3; ++t) {
            uint32_t n = __atomic_load_n(&sequence, __ATOMIC_ACQUIRE);
            if (n & 1u) continue;
            for (unsigned i = 0; i < Count; ++i)
                c.v[i] = __atomic_load_n(&data[i], __ATOMIC_RELAXED);
            __atomic_thread_fence(__ATOMIC_ACQUIRE);
            if (n == __atomic_load_n(&sequence, __ATOMIC_RELAXED) && c.v[Valid] == 1u)
                return true;
        }
        c = {};
        c.v[Profile] = kMode;
        return false;
    }
};
} // namespace sheng_ui
