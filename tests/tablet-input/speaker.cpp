// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <cassert>
#include <cstdint>
#include <cstdio>
#include "ShengTabletAudio.h"
int main() {
    static_assert(ShengTabletOutputChannels == 8);
    int16_t samples[3][8] = {};
    int16_t output[12] = {};
    for (unsigned i = 0; i < 8; ++i) {
        samples[1][i] = 32000;
        sheng_tablet_stereo(output, samples[0], 3, 1, 1, 32768);
        assert(output[(i / 2) & 1] == 1000 && output[1-((i / 2) & 1)] == 0);
        samples[1][i] = 0;
    }
    for (auto &s : samples[0]) s = 32767;
    for (auto &s : samples[2]) s = -32768;
    output[0] = output[11] = 42;
    sheng_tablet_stereo(output + 1, samples[0], 3, 5, 5, UINT32_MAX);
    assert(output[0] == 42 && output[11] == 42);
    for (unsigned i = 0; i < 2; ++i) {
        assert(output[1+i] == -4096 && output[3+i] == 4095 && output[5+i] == 0);
        assert(output[7+i] == -4096 && output[9+i] == 4095);
    }
    sheng_tablet_stereo(output, samples[0], 3, 0, 3, 0);
    for (unsigned i = 0; i < 6; ++i) assert(output[i] == 0);
    sheng_tablet_stereo(output, samples[0], 3, 2, 1, 16384);
    assert(output[0] == -2048 && output[1] == -2048);
    puts("PASS J820AP corner pairs, stereo rings, wrap, mute and peak limit");
}
