// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// AMIC3 remains one physical mono source. The J820AP 24A446 input selector
// accepts four interleaved S16 lanes. Give each selection the same sample.
// Offsets, the DMA timeline and ring capacity are always measured in frames.
enum { ShengTabletInputChannels = 4 };
static inline uint32_t sheng_tablet_mono_input(int16_t *ring, uint32_t frames,
                                               uint64_t first, const int16_t *source,
                                               uint32_t count) {
    if (!ring || !source || !frames || count > frames) return 0;
    uint32_t pos = (uint32_t)(first % frames);
    for (uint32_t i = 0; i < count; ++i) {
        int16_t *frame = ring + (uint64_t)pos * ShengTabletInputChannels;
        const int16_t sample = source[i];
        for (uint32_t lane = 0; lane < ShengTabletInputChannels; ++lane) frame[lane] = sample;
        if (++pos == frames) pos = 0;
    }
    return count;
}

// J820AP 24A446 AID2029. VirtualAudio exposes four corner pairs, each
// ordered HF, LF. The sheng DSP still consumes one interleaved stereo
// frame. Keep the firmware, protection and amplifier channel map intact.
enum { ShengTabletOutputChannels = 8 };
static inline void sheng_tablet_stereo(int16_t *dst, const int16_t *ring,
                                       uint32_t frames, uint32_t start,
                                       uint32_t count, uint32_t gain_q15) {
    if (!dst || !ring || !frames || !count) return;
    const uint32_t gain = gain_q15 > 32768u ? 32768u : gain_q15;
    uint32_t pos = start % frames;
    for (uint32_t i = 0; i < count; ++i) {
        const int16_t *src = ring + (uint64_t)pos * ShengTabletOutputChannels;
        const int32_t left  = (int32_t)src[0] + src[1] + src[4] + src[5];
        const int32_t right = (int32_t)src[2] + src[3] + src[6] + src[7];
        // Average four channels per side, then limit the first hardware
        // test to 1/8 peak even if the UI remains stuck at maximum.
        const int64_t scale = 4LL * 8 * 32768;
        *dst++ = (int16_t)(((int64_t)left  * gain) / scale);
        *dst++ = (int16_t)(((int64_t)right * gain) / scale);
        if (++pos == frames) pos = 0;
    }
}
