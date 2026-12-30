// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// SM8550 24A446. Keep the input kick. Stop one input or one compositor
// submission from pinning every CPU domain at the ceiling for the whole tail.
// All durations are elapsed time, not a count of 8/16/32 ms samples.
namespace sheng_interaction {
constexpr uint64_t ms = 1000000ull;

struct Inputs {
    uint64_t elapsed;
    uint32_t gpu, little, gold, prime;  // busiest CPU per policy domain, per mille
    int32_t hotMC;
    bool eligible, hid, framing, boost;
};

struct Decision {
    bool trimTail, sustained, warm, idle;
    // A nonzero percentage replaces only artificial HID and framing floors.
    // The caller preserves load demand, hardware limits and thermal ceilings.
    unsigned percent(unsigned domain, uint32_t busy) const {
        if (!sustained || domain > 2 || busy >= 700) return 0;
        if (domain == 0) return warm ? 50u : 60u;
        if (domain == 1) return warm ? 82u : 90u;
        return warm ? 78u : 86u;
    }
};

struct State {
    uint64_t sinceInput, grace, activity, quiet;
    bool hot, active, hadFrames;
    static uint64_t advance(uint64_t age, uint64_t delta, uint64_t cap) {
        return age >= cap || delta >= cap - age ? cap : age + delta;
    }
    Decision update(const Inputs &v) {
        if (!v.eligible || !v.elapsed || v.elapsed > 80*ms || v.hotMC <= 0 ||
            v.hotMC > 125000 || v.gpu > 1000 || v.prime > 1000 ||
            v.gold > 1000 || v.little > 1000) {
            *this = {};
            return {};
        }
        const bool first = !active || (v.hid && sinceInput >= 200*ms) ||
                           (v.framing && !hadFrames);
        active = true;
        hadFrames = v.framing;
        sinceInput = v.hid ? 0 : advance(sinceInput, v.elapsed, 1500*ms);
        grace = first ? 144*ms : (grace > v.elapsed ? grace - v.elapsed : 0);
        if (v.hotMC >= 82000) hot = true;
        if (v.hotMC < 76000) hot = false;

        // Require repeated GPU work. A single long frame, a CPU-bound app or
        // a stationary tap cannot enter the sustained rendering path.
        if (!v.framing || v.gpu < 400) activity = 0;
        else if (v.gpu >= 650) activity = advance(activity, v.elapsed, 320*ms);
        else activity = activity > v.elapsed ? activity - v.elapsed : 0;
        const bool sustain = activity >= 192*ms && !grace;
        const bool settling = !v.hid && !v.framing && v.gpu <= 80 &&
                              v.little < 550 && v.gold < 400 && v.prime < 400;
        quiet = settling ? advance(quiet, v.elapsed, 128*ms) : 0;
        const bool stable = quiet >= 64*ms && sinceInput >= 208*ms && !grace;
        return {stable && v.boost, sustain, hot, stable};
    }
};

// Adapted from fuxi 967b9ec. Never shorten the foreground bandwidth hold.
// These gates only apply to an already quiet, display-on Auto session.
inline bool lightIdle(Decision d, bool save, bool rendering, uint32_t maxBusy,
                      uint32_t totalBusy, uint32_t gpu) {
    return d.idle && save && !rendering && maxBusy < 250 && totalBusy < 400 && gpu < 50;
}
inline uint64_t idleHold(uint64_t original, bool ready, uint64_t limit) {
    return ready && limit < original ? limit : original;
}

// On this board a non-governor client can quiesce the GMU between samples.
// Never turn an invalid or unconfirmed request into an OPP observation.
inline bool syncLevel(uint32_t actual, unsigned maxLevel, unsigned &cur) {
    if (!actual || actual > maxLevel || actual == cur) return false;
    cur = actual;
    return true;
}

inline unsigned relax(unsigned ordinary, unsigned demand, unsigned percent,
                      const uint32_t *khz, unsigned last) {
    if (!percent || percent >= 100 || ordinary <= demand || ordinary > last) return ordinary;
    unsigned vote = demand;
    while (vote < ordinary &&
           (uint64_t)khz[vote] * 100 < (uint64_t)khz[last] * percent) ++vote;
    return vote;
}
} // namespace sheng_interaction
