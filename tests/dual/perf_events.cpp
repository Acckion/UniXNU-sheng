// SPDX-License-Identifier: MIT
// Replay the exact event reader. No hardware, I/O, addresses or GPU assets.
#include <array>
#include <cassert>
#include <cstring>
#include <cstdio>
#include "ShengPerf.h"
using namespace sheng_perf;

int main() {
    uint64_t edges[kEdges] = {(100u << 1) | 1u, 500u << 1};
    uint32_t lost = 0;
    assert(phase(99, edges, 2, lost) == Quiet);
    assert(phase(100, edges, 2, lost) == Contact);
    assert(phase(499, edges, 2, lost) == Contact);
    assert(phase(500, edges, 2, lost) == Release200);
    assert(phase(200500, edges, 2, lost) == Release200);
    assert(phase(200501, edges, 2, lost) == Release1000);
    assert(phase(1000500, edges, 2, lost) == Release1000);
    assert(phase(1000501, edges, 2, lost) == Quiet);
    assert(lost == 0);
    assert(phase(80, edges, kEdges, lost) == Quiet && lost == 1);

    std::array<char, kFrameChars * kFrames + 1> out{};
    uint64_t ring[8][2] = {};
    for (unsigned i = 0; i < 8; ++i) {
        ring[i][0] = 100 + i;
        ring[i][1] = (uint64_t(i + 1) << 56) | 0x12345678u;
    }
    Batch b = encode(out.data(), ring, 8, 0, 8, 120, edges, 2);
    // Only event 5 counts. Input is down and age is 16 us.
    assert(b.frames == 1 && !b.lostEvents && !b.unknownPhase && !b.lostFrames);
    assert(std::strcmp(out.data(), "40000010ffffffffffff") == 0);
    assert(encode(out.data(), nullptr, 8, 3, 8, 120, edges, 2).lostEvents == 5);
    assert(encode(out.data(), ring, 7, 0, 8, 120, edges, 2).lostEvents == 8);
    assert(encode(out.data(), ring, 8, 0, 12, 120, edges, 2).lostEvents == 4);
    assert(encode(out.data(), ring, 8, 0, 8, 103, edges, 2).lostFrames == 1);
    assert(encode(out.data(), ring, 8, 0, 8, (1u << 30) + 104u, edges, 2).lostFrames == 1);
    ring[0][1] = ring[7][1] = 5ull << 56;
    ring[7][0] = 503;
    ring[0][0] = 513;
    b = encode(out.data(), ring, 8, UINT32_MAX, 1, 514, edges, 2);
    assert(b.frames == 2 && !b.lostFrames && !b.lostEvents);
    assert(std::strcmp(out.data(), "8000000bffffffffffff80000001ffffffffffff") == 0);
    ring[0][0] = 503;
    assert(encode(out.data(), ring, 8, 7, 9, 514, edges, 2).lostFrames == 1);
    static uint64_t large[8192][2];
    for (unsigned i = 0; i < 8192; ++i) {
        large[i][0] = 2000 + i;
        large[i][1] = 5ull << 56;
    }
    out.back() = '@';
    b = encode(out.data(), large, 8192, 0, 8192, 20000, edges, 2);
    assert(b.lostEvents == 4096 && b.frames == kFrames && b.lostFrames == 4096 - kFrames);
    assert(out.back() == '@');
    // Use different private tags, and unassociated interleaved submissions.
    auto add = [&](uint32_t idx, unsigned event, unsigned slot, uint64_t at, uint32_t tag = 0x123456) {
        ring[idx & 7][0] = at;
        ring[idx & 7][1] = (uint64_t(event) << 56) | (uint64_t(slot) << 48) | tag;
    };
    add(6, 1, 0, 200);
    add(7, 1, 0, 205, 0x987654);
    add(8, 2, 0, 210);
    add(9, 3, 0, 260);
    add(10, 4, 9, 280);
    add(11, 5, 9, 300);
    out.fill(0);
    b = encode(out.data(), ring, 8, 6, 12, 320, edges, 2);
    assert(b.frames == 1 && std::strcmp(out.data(), "40000014005000320014") == 0);
    auto stages = [&](uint32_t first = 6) {return timing(ring, 7, first, 11, 300, ring[3][1]);};
    assert(stages(7).queued == kUnknown);
    add(10, 4, 8, 280);
    assert(stages().queued == kUnknown);
    add(10, 4, 9, 280);
    add(9, 1, 0, 260);
    assert(stages().fence == kUnknown);
    add(8, 1, 0, 210, 0x987654);
    assert(stages().latch == kUnknown); // duplicate validation
    add(6, 6, 0, 200);
    assert(stages().queued == 20 && stages().fence == 0 && stages().latch == 20);
    add(9, 1, 0, 299);
    assert(stages().queued == kUnknown);
    add(9, 1, 0, 260);
    assert(timing(ring, 7, 6, 11, 99999, ring[3][1]).latch == kClipped);
    for (unsigned id : {2, 3, 4, 5, 6, 7, 8}) {
        add(9, id, 0, 260);
        assert(stages().queued == kUnknown);
    }
    puts("PASS latch selection, phase, wrap, overwrite, saturation, request lifetimes and bounded output");
}
