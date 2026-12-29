// SPDX-License-Identifier: MIT
// Replay the compiled sampler body and its registry publication with fixed host data.
#include <cassert>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include "ShengPerf.h"

static uint64_t now = 20000000;
static uint64_t max_mem = 10ull << 30, max_mem_actual = max_mem, sane_size = max_mem;
static volatile uint64_t vsyncEvents[6];
static constexpr unsigned gIODTPlane = 0;
using vm_pressure_level_t = unsigned;
extern "C" uint64_t sheng_cpu_idle_mach(int c) { return uint64_t(c) + 12345u; }
static uint64_t mach_absolute_time() { return now; }
static void absolutetime_to_nanoseconds(uint64_t us, uint64_t *ns) { *ns = us * 1000; }
static char published[sheng_perf::kCap];
struct OSData {
    static OSData *withBytes(const char *p, unsigned bytes) {
        static OSData snapshot;
        assert(bytes < sizeof(published));
        std::memcpy(published, p, bytes);
        published[bytes] = 0;
        return &snapshot;
    }
};
struct IORegistryEntry {
    static IORegistryEntry *fromPath(const char *path, unsigned) {
        assert(!std::strcmp(path, "/chosen"));
        static IORegistryEntry chosen;
        return &chosen;
    }
    bool setProperty(const char *key, OSData *) {
        assert(!std::strcmp(key, "ShengPerfV2"));
        return now != 20000000; // A failed publication should be reported one sample later.
    }
};
#define OSSafeReleaseNULL(ptr) ((void)(ptr))
#include "perf_body.inc"
extern "C" void sheng_watchdog_sample(uint32_t *v) { v[3] = ~0u; v[6] = 1; }
extern "C" void sheng_sample_interrupts(uint32_t *out) {
    for (unsigned i = 0; i < 8; ++i) out[i] = 20+i;
}

int main() {
    static volatile uint64_t ring[8192][2];
    native_legacy_ring = ring;
    native_legacy_ring_cap = 8192;
    vm_page_pages = 644640;
    vm_page_free_count = 4096;
    vm_page_free_wanted_privileged = 3;
    sheng_bo_saved_bytes = (1ull << 37)+7;
    native_usb_stats[10] = 0x10100000;
    native_thermal_now[1] = INT32_MIN;
    for (unsigned i = 0; i < 9; ++i) sheng_dpu_perf[i] = i+5;
    for (unsigned i = 0; i < 22; ++i) sheng_gpu_stage[i] = 30+i;
    for (unsigned i = 0; i < 6; ++i) sheng_gpu_stage_us[i] = (1ull << 36)+i;
    native_adreno_fence_wake[4] = (1ull << 34)+2u;
    native_adreno_submit_us[6] = (1ull << 33)+3u;
    native_adreno_job_time[1] = 101;
    native_dpu9_ubwc_diag[5] = 19;
    native_dpu9_ubwc_diag[6] = 20;
    char out[sheng_perf::kCap + 1] = {};
    assert(!sheng_perf_sample(out, sheng_perf::kCap-1, 0, 0, 0));
    auto emit = [&](unsigned n) {
        out[sheng_perf::kCap] = '!';
        unsigned bytes = sheng_perf_sample(out, sheng_perf::kCap, n, 2*n, n == 2);
        assert(bytes > 0 && bytes < sheng_perf::kCap && out[sheng_perf::kCap] == '!');
        assert(std::strlen(published) == bytes && !std::memcmp(published, out, bytes));
        assert(std::fwrite(published, 1, bytes, stdout) == bytes);
    };
    emit(0);
    sheng_contact_edges[0] = (now << 1) | 1;
    sheng_contact_count = 1;
    constexpr unsigned offsets[] = {0, 50, 300, 1000, 1800};
    for (unsigned i = 0; i < sheng_perf::kFrames; ++i) {
        for (unsigned j = 0; j < 5; ++j) {
            const unsigned index = i*5+j;
            ring[index][0] = now + 1000 + 8333*i + offsets[j];
            ring[index][1] = (uint64_t(j+1) << 56) | (9ull << 48) | (i+1);
        }
    }
    now += 4000000;
    native_legacy_ring_count = 5*sheng_perf::kFrames;
    native_legacy_swapstat[10] = sheng_perf::kFrames;
    emit(1);
    now += 2000000;
    emit(2);
}
