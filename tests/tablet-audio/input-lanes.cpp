// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only safety and timing tests. All samples below are synthetic.
#include "ShengTabletAudio.h"
#include <cassert>
#include <cstdio>
#include <vector>

static void check(unsigned capacity, uint64_t first, unsigned count) {
    constexpr int16_t guard = 0x55aa;
    std::vector<int16_t> output(capacity * 4 + 2, guard);
    std::vector<int16_t> input(count + 2, guard);
    for (unsigned i = 0; i < count; ++i)
        input[i + 1] = (i % 6 == 0 ? INT16_MIN : i % 6 == 1 ? INT16_MAX :
                        i % 6 == 2 ? 0 : (int16_t)(i * 73u));
    const auto immutable = input;
    uint32_t n = sheng_tablet_mono_input(output.data() + 1, capacity, first,
                                         input.data() + 1, count);
    assert(n == (count <= capacity ? count : 0));
    assert(input == immutable && output.front() == guard && output.back() == guard);
    for (unsigned j = 0; j < capacity; ++j) {
        unsigned i = (j + capacity - first % capacity) % capacity;
        int16_t expected = i < n ? input[1 + i] : guard;
        for (unsigned k = 0; k < 4; ++k) assert(output[1 + 4 * j + k] == expected);
    }
}

int main() {
    static_assert(ShengTabletInputChannels == 4, "J820AP mic selector");
    static_assert(ShengTabletOutputChannels == 8, "J820AP speaker pair count");
    int16_t input[2] = {1,-1};
    int16_t output[8] = {};
    assert(!sheng_tablet_mono_input(nullptr, 1, 0, input, 1));
    assert(!sheng_tablet_mono_input(output, 1, 0, nullptr, 1));
    assert(!sheng_tablet_mono_input(output, 0, 0, input, 1));
    assert(!sheng_tablet_mono_input(output, 1, 0, input, 2));
    for (int16_t x : output) assert(!x);
    unsigned cases = 0;
    for (unsigned frames : {1u, 3u, 48u, 479u, 480u, 8192u}) {
        for (unsigned n : {0u, 1u, 2u, 48u, 477u, 478u, 479u, 480u, frames, frames+1}) {
            const uint64_t starts[] = {0, 1, frames-1, frames, (1ULL<<32)+frames-2, UINT64_MAX-1};
            for (uint64_t at : starts) {check(frames, at, n); ++cases;}
        }
    }
    // Two partial transfers cross the end of a small ring. The second
    // transfer starts one frame later, not four samples later.
    uint64_t pos = 1;
    pos += sheng_tablet_mono_input(output, 2, pos, input, 1);
    pos += sheng_tablet_mono_input(output, 2, pos, input+1, 1);
    assert(pos == 3);
    for (int i=0; i<4; ++i) assert(output[i]==-1 && output[4+i]==1);
    std::printf("PASS mono input to four S16 lanes, %u boundary cases and continuous periods\n",cases);
}
