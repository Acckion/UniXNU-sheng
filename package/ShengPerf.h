// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>

// Read only committed event 5 (a confirmed display latch), never validation,
// submission, retire or the nominal vsync rate. NativeLegacyDisplay writes
// timestamps in microseconds of mach_absolute_time, as does TouchProbe.
namespace sheng_perf {
enum { kEdges = 128, kEntries = 4096, kFrames = 360, kFrameChars = 8 };
enum Phase : uint32_t { Quiet, Contact, Release200, Release1000 };

inline Phase phase(uint64_t us, const uint64_t *edges, uint32_t edgeCount, uint32_t &unknown) {
    for (uint32_t i = 0; i < kEdges && i < edgeCount; ++i) {
        uint64_t edge = __atomic_load_n(&edges[(edgeCount - 1 - i) % kEdges], __ATOMIC_RELAXED);
        if (!edge || (edge >> 1) > us) continue;
        if (edge & 1) return Contact;
        uint64_t elapsed = us - (edge >> 1);
        return elapsed <= 200000 ? Release200 : elapsed <= 1000000 ? Release1000 : Quiet;
    }
    if (edgeCount >= kEdges) ++unknown;
    return Quiet;
}

struct Batch {
    uint32_t frames;
    uint32_t lostEvents;
    uint32_t lostFrames;
    uint32_t unknownPhase;
};

// The existing ring is never reset or freed by the reader. Reserve only
// its newest entries on delayed samples and never bridge a gap on the host.
// Encode phase:2 | age_us:30. Request tags and surface IDs never leave here.
inline Batch encode(char *dst, const volatile uint64_t (*ring)[2], uint32_t capacity,
                    uint32_t cursor, uint32_t end, uint64_t now,
                    const uint64_t *edges, uint32_t edgeCount) {
    Batch b = {};
    uint32_t count = end - cursor;
    if (!ring || !capacity || (capacity & (capacity - 1u))) {
        b.lostEvents = count;
        return b;
    }
    uint32_t limit = capacity < kEntries ? capacity : (uint32_t)kEntries;
    if (count > limit) {
        b.lostEvents = count - limit;
        count = limit;
    }
    uint64_t prev = 0;
    for (uint32_t i = end - count; i != end; ++i) {
        const volatile uint64_t *e = ring[i & (capacity - 1u)];
        if ((e[1] >> 56) != 5u) continue;
        uint64_t t = e[0];
        if (!t || t <= prev || t > now || now - t >= (1ull << 30) || b.frames == kFrames) {
            ++b.lostFrames;
            continue;
        }
        prev = t;
        uint32_t v = uint32_t(now - t) | (uint32_t(phase(t, edges, edgeCount, b.unknownPhase)) << 30);
        for (int j = 28; j >= 0; j -= 4) {
            unsigned digit = (v >> j) & 15u;
            *dst++ = char(digit < 10 ? '0' + digit : 'a' + digit - 10);
        }
        ++b.frames;
    }
    return b;
}
} // namespace sheng_perf
