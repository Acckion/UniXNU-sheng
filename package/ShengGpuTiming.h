// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// The submission lock serializes writers. Readers take relaxed samples of
// monotonic sums. A sample boundary may split one job. No object identifiers,
// addresses, commands or exact timestamps are exported.
namespace sheng_time {
enum Count : unsigned {
    Timed, Soft8, Soft16, Soft33, Cp, Cp8, Cp16, Cp33, Total16, Total33,
    Replayed, Ambiguous, Ws, WsQueued, MoreThanOne, LowRole, TopLevel,
    Intervals, Gap16, Gap33, WsTimed, WsCp, NCounts
};
enum Sum : unsigned { SoftUs, CpUs, TotalUs, GapUs, WsTotalUs, WsCpUs, NSums };

inline void inc(uint32_t *counts, unsigned idx) {
    __atomic_store_n(counts + idx, __atomic_load_n(counts + idx, __ATOMIC_RELAXED) + 1u, __ATOMIC_RELAXED);
}
inline void add(uint64_t *sums, unsigned idx, uint64_t us) {
    __atomic_store_n(sums + idx, __atomic_load_n(sums + idx, __ATOMIC_RELAXED) + us, __ATOMIC_RELAXED);
}
inline void bounds(uint32_t *counts, unsigned base, uint64_t us) {
    if (us > 8000) inc(counts, base);
    if (us > 16000) inc(counts, base + 1);
    if (us > 33000) inc(counts, base + 2);
}

inline void issue(uint32_t *c, uint64_t *s, uint64_t &previousWsUs, bool ws,
                  uint64_t issued, unsigned role, unsigned level, unsigned depth) {
    if (depth > 1u) inc(c, MoreThanOne);
    if (level == 8u) inc(c, TopLevel);
    // 24A446 PRIO_DARWIN_GPU_DENY, BACKGROUND and UTILITY.
    if (role >= 2u && role <= 4u) inc(c, LowRole);
    if (!ws) return;
    inc(c, Ws);
    if (depth > 1u) inc(c, WsQueued);
    // Limit the interarrival series to contiguous compositor bursts. Keep
    // full frame gaps, including longer pauses, in the separate latch stream.
    if (previousWsUs && issued > previousWsUs && issued - previousWsUs <= 100000) {
        const uint64_t gap = issued - previousWsUs;
        inc(c, Intervals);
        add(s, GapUs, gap);
        if (gap > 16000) inc(c, Gap16);
        if (gap > 33000) inc(c, Gap33);
    }
    previousWsUs = issued;
}

inline void complete(uint32_t *c, uint64_t *s, bool ws, unsigned replays, uint64_t submit,
                     uint64_t now, uint64_t last, unsigned stamp, uint64_t begin, uint64_t end,
                     uint32_t fence, uint32_t latest) {
    if (replays) { inc(c, Replayed); return; }
    if (!submit || now < submit || last > now) return;
    const uint64_t wall = now - submit;
    const uint64_t soft = now - (last > submit ? last : submit);
    inc(c, Timed);
    bounds(c, Soft8, soft);
    if (wall > 16000) inc(c, Total16);
    if (wall > 33000) inc(c, Total33);
    add(s, SoftUs, soft);
    add(s, TotalUs, wall);
    if (ws) { inc(c, WsTimed); add(s, WsTotalUs, wall); }
    // Each ring has 64 stamp slots. A later submission may have overwritten
    // a slot before this retirement. Count the software intervals either way.
    if (stamp != 31u || !begin || end <= begin || end - begin >= 19200000ull * 60 ||
        uint32_t(latest - fence) >= 64u) {
        inc(c, Ambiguous);
        return;
    }
    const uint64_t cp = (end - begin) * 10u / 192u;
    inc(c, Cp);
    bounds(c, Cp8, cp);
    add(s, CpUs, cp);
    if (ws) { inc(c, WsCp); add(s, WsCpUs, cp); }
}
} // namespace sheng_time
