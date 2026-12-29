// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// Private host-side counters for successfully encoded A740 compositor batches.
// All fields are cumulative. No GPU addresses, commands, pixels or timestamps.
struct ShengPassStats {
    uint64_t sys, small, medium, large, panel, pixels;
    uint64_t single, clear, load, store, tiled, ubwc, fp16;
    uint64_t one_draw, feedback, explicit_vp, elided, dropped;
};

// Called by the process-local Metal logger only after compositor detection.
extern "C" __attribute__((visibility("hidden"))) bool
sheng_pm4_compositor_snapshot(ShengPassStats *out, bool allow_elision);
