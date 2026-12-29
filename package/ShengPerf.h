// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>

// Read only committed event 5 (a confirmed display latch), never validation,
// submission, retire or the nominal vsync rate. NativeLegacyDisplay writes
// timestamps in microseconds of mach_absolute_time, as does TouchProbe.
namespace sheng_perf {
enum { kEdges = 128, kEntries = 4096, kFrames = 360, kFrameChars = 20, kCap = 10240 };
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

// The 24-bit request tag only correlates nearby events in this sample. A
// partial lifetime, slot mismatch, ambiguous order, copy or blank is unknown.
// Fence time is part of validation-to-flip. 0xfffe is saturated, 0xffff is
// unavailable. Only durations are exported. No addresses, tags or slot IDs.
enum : uint32_t { kUnknown = 65535, kClipped = 65534, kSearch = 64 };
struct Stages { uint32_t queued, fence, latch; };

inline uint32_t deltaUs(uint64_t newer, uint64_t older) {
    return newer - older >= kClipped ? kClipped : uint32_t(newer - older);
}

inline Stages timing(const volatile uint64_t (*ring)[2], uint32_t mask, uint32_t start,
                     uint32_t at, uint64_t ts, uint64_t meta) {
    const Stages unknown = {kUnknown, kUnknown, kUnknown};
    const uint32_t tag = uint32_t(meta) & 0xffffffu;
    const uint8_t slot = uint8_t(meta >> 48);
    if (!tag || !slot) return unknown;
    uint64_t flip = 0, passed = 0, waited = 0, valid = 0, next = ts;
    for (uint32_t i = 0; at != start && i < kSearch; ++i) {
        const volatile uint64_t *e = ring[--at & mask];
        const uint64_t bits = e[1];
        if ((uint32_t(bits) & 0xffffffu) != tag) continue;
        const uint64_t time = e[0];
        if (!time || time > next) return unknown;
        next = time;
        const uint32_t action = uint32_t(bits >> 56);
        if (valid) {
            // Previous lifetime must be separated by a terminal event.
            if (action != 5u && action != 6u && action != 8u) return unknown;
            break;
        }
        if (action == 4u && !flip && uint8_t(bits >> 48) == slot) flip = time;
        else if (action == 3u && flip && !passed) passed = time;
        else if (action == 2u && passed && !waited) waited = time;
        else if (action == 1u && flip && bool(passed) == bool(waited)) valid = time;
        else return unknown;
    }
    if (!valid) return unknown;
    return {deltaUs(flip, valid), deltaUs(passed, waited), deltaUs(ts, flip)};
}

inline void hex(char *&dst, uint32_t v, int shift) {
    for (int j = shift; j >= 0; j -= 4) {
        unsigned digit = (v >> j) & 15u;
        *dst++ = char(digit < 10 ? '0' + digit : 'a' + digit - 10);
    }
}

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
        const uint64_t meta = e[1];
        if ((meta >> 56) != 5u) continue;
        uint64_t t = e[0];
        if (!t || t <= prev || t > now || now - t >= (1ull << 30) || b.frames == kFrames) {
            ++b.lostFrames;
            continue;
        }
        prev = t;
        uint32_t v = uint32_t(now - t) | (uint32_t(phase(t, edges, edgeCount, b.unknownPhase)) << 30);
        Stages s = timing(ring, capacity - 1u, end - count, i, t, meta);
        hex(dst, v, 28);
        hex(dst, s.queued, 12);
        hex(dst, s.fence, 12);
        hex(dst, s.latch, 12);
        ++b.frames;
    }
    return b;
}
} // namespace sheng_perf
