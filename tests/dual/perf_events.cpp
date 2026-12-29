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

    std::array<char, 8 * kFrames + 1> out{};
    uint64_t ring[8][2] = {};
    for (unsigned i = 0; i < 8; ++i) {
        ring[i][0] = 100 + i;
        ring[i][1] = (uint64_t(i + 1) << 56) | 0x12345678u;
    }
    Batch b = encode(out.data(), ring, 8, 0, 8, 120, edges, 2);
    // Only event 5 counts. Input is down and age is 16 us.
    assert(b.frames == 1 && !b.lostEvents && !b.unknownPhase && !b.lostFrames);
    assert(std::strcmp(out.data(), "40000010") == 0);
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
    assert(std::strcmp(out.data(), "8000000b80000001") == 0);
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
    puts("PASS latch selection, contact boundaries, wrap, overwrite and bounded output");
}
