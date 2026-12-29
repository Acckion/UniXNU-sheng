// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>

// Only the rare overflow transitions update these counters. A disjoint
// fetch can still need a barrier later in the same pass.
struct ShengFetchStats {
    std::atomic<uint64_t> extended{0}, disjoint{0}, later{0}, saturated{0};
};
static ShengFetchStats shengFetchStats;

// Per command-buffer render slots. Each live encoder has exclusive slots.
// Rectangles reaching this helper are already rounded out to NativeMetal's
// 64x32 pixel grid. Keep the exact wide representation for other passes.
struct ShengFetchRegions {
    struct Rect { uint32_t x0, y0, x1, y1; };
    uint32_t words[64];
    uint32_t count;
    bool compact, full, deferred;

    void begin(bool allowCompact) {
        compact = allowCompact;
        clear();
    }
    void clear() {
        count = 0;
        full = deferred = false;
    }

    static bool fits(Rect r) {
        return r.x0 < r.x1 && r.y0 < r.y1 &&
               r.x1 <= 8192 && r.y1 <= 4096 &&
               ((r.x0 | r.x1) & 63u) == 0 && ((r.y0 | r.y1) & 31u) == 0;
    }

    // Four unsigned 7-bit distances to the edges of a 128x128 tile box.
    // Store inclusive last tiles as distances from tile 127.
    static uint32_t pack(Rect r) {
        return (r.x0 >> 6) | ((r.y0 >> 5) << 8) |
               ((128u - (r.x1 >> 6)) << 16) | ((128u - (r.y1 >> 5)) << 24);
    }

    bool intersects(bool entire, Rect r) const {
        if (entire || full) return true;
        if (compact) {
            if (!fits(r)) return true;
            const uint32_t p = pack(r);
            // Reverse min/max and subtract each distance from 127. A
            // stored distance must be <= its limit in all four bytes.
            // The high bits prevent borrows between adjacent lanes.
            constexpr uint32_t high = 0x80808080u;
            const uint32_t limits = ~((p << 16) | (p >> 16));
            for (uint32_t i = 0; i < count; ++i)
                if (((limits - words[i]) & high) == high) return true;
        } else {
            for (uint32_t i = 0; i < count; ++i) {
                Rect w;
                std::memcpy(&w, words + 4 * i, sizeof(w));
                if (r.x0 < w.x1 && w.x0 < r.x1 && r.y0 < w.y1 && w.y0 < r.y1)
                    return true;
            }
        }
        return false;
    }

    // Call only after a successful commit with a matching prior write.
    void fetched(bool barrier) {
        if (barrier) {
            if (deferred) shengFetchStats.later.fetch_add(1, std::memory_order_relaxed);
            clear();
        } else if (count > 16 && !deferred) {
            shengFetchStats.disjoint.fetch_add(1, std::memory_order_relaxed);
            deferred = true;
        }
    }

    void written(bool entire, Rect r) {
        if (full) return;
        if (entire || (compact && !fits(r))) {
            full = true;
            count = 0;
        } else if (compact) {
            const uint32_t p = pack(r);
            if (count && words[count - 1] == p) return;
            if (count == 64) {
                shengFetchStats.saturated.fetch_add(1, std::memory_order_relaxed);
                full = true;
                count = 0;
                return;
            }
            words[count++] = p;
            if (count == 17) shengFetchStats.extended.fetch_add(1, std::memory_order_relaxed);
        } else {
            static_assert(sizeof(Rect) == 4 * sizeof(uint32_t));
            if (count && !std::memcmp(words + 4 * (count - 1), &r, sizeof(r))) return;
            if (count == 16) {
                full = true;
                count = 0;
                return;
            }
            std::memcpy(words + 4 * count++, &r, sizeof(r));
        }
    }
};
static_assert(sizeof(ShengFetchRegions) <= 264);
