// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// sheng 24A446. Boot writer and read-only host view. No PCM, task IDs,
// pointers, client arguments, microphone levels or device identifiers.
enum {
    SAI_PREPARE, SAI_MISSING, SAI_RECOVERED, SAI_STAGE,
    SAI_CLIENT_IN, SAI_CLIENT_OUT, SAI_CLIENT_OK, SAI_CLIENT_FIRST_ERROR,
    SAI_MEMORY_IN, SAI_MEMORY_OUT, SAI_MEMORY_OK, SAI_MEMORY_FIRST_ERROR,
    SAI_STREAM_IN, SAI_STREAM_OK, SAI_STREAM_INVALID,
    SAI_PREPARED_MS, SAI_START_MS, SAI_CLIENT_MS, SAI_MEMORY_MS, SAI_STREAM_MS,
    SAI_COUNT
};
enum {
    SAI_IDLE, SAI_CONSTRUCTING, SAI_PREPARED, SAI_ATTACHING, SAI_STARTING, SAI_STARTED,
    SAI_CREATE_FAILED, SAI_CLOCK_FAILED, SAI_PROPERTY_FAILED, SAI_ATTACH_FAILED, SAI_START_FAILED
};
enum {
    SAI_ID = 1u, SAI_CLOCK = 2u, SAI_TIMING = 4u, SAI_PORT = 8u,
    SAI_CUSTOM = 16u, SAI_FORMAT = 32u, SAI_CONTROLS = 64u
};
enum { SAI_MAGIC = 0x31494153u, SAI_ENDPOINTS = 2u, SAI_PATH_WORDS = 5u };

// Layout is fixed little-endian u32. Time is ms from kernel boot, not wall
// time. A sample can straddle a callback, so never infer a hang from one.
typedef struct ShengAudioInitSnapshot {
    uint32_t magic, uptime_ms, publish_rc, published;
    uint32_t ready, running;  // bit 0 output, bit 1 input
    uint32_t init[SAI_ENDPOINTS][SAI_COUNT];
    uint32_t path[SAI_ENDPOINTS][SAI_PATH_WORDS];
} ShengAudioInitSnapshot;
