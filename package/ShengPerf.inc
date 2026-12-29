// SPDX-License-Identifier: MIT
// 24A446, native 16 KiB pages. The existing log worker is the sole reader.
// No new timers, hot-path allocations, VM walks or display register reads.
#include "ShengPerf.h"
#include <mach/mach_time.h>
#include <kern/clock.h>
extern "C" {
extern volatile uint64_t (*native_legacy_ring)[2];
extern volatile uint32_t native_legacy_ring_count, native_legacy_ring_cap;
extern volatile uint32_t native_legacy_direct[14], native_legacy_swapstat[16];
extern volatile uint32_t native_gpu_dcvs[15], native_cpufreq_gov[9], native_cpufreq_throttle[9];
extern volatile uint32_t native_adreno_recovery[8], native_adreno_recovery_fault[5];
extern volatile uint32_t native_touch_hid_reports;
extern volatile int32_t native_thermal_now[8];
extern uint64_t sheng_contact_edges[128];
extern uint32_t sheng_contact_count;
extern uint32_t vm_page_free_count, vm_page_wire_count, vm_page_active_count, vm_page_inactive_count;
extern uint32_t vm_page_pages, vm_page_excluded_pages, vm_page_free_min, vm_page_free_target;
extern uint32_t vm_page_speculative_count, c_segment_pages_compressed;
void sheng_watchdog_sample(uint32_t *v);
extern volatile uint32_t sheng_idle_enter[8];
extern uint32_t sheng_platform_unsupported;
void sheng_sample_interrupts(uint32_t *out);
unsigned sheng_perf_sample(char *out, unsigned cap, uint32_t slot, unsigned loggerS, unsigned panicSeen);
}

extern "C" unsigned sheng_perf_sample(char *out, unsigned cap, uint32_t slot, unsigned loggerS, unsigned panicSeen) {
    if (cap < 4096) return 0;
    static uint32_t cursor, publishFailures;
    static uint64_t firstPanic;
    const uint32_t end = __atomic_load_n(&native_legacy_ring_count, __ATOMIC_ACQUIRE);
    const uint32_t edgeCount = __atomic_load_n(&sheng_contact_count, __ATOMIC_ACQUIRE);
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    uint64_t now = ns / 1000u;
    if (panicSeen && !firstPanic) firstPanic = now;
    uint32_t w[8] = {};
    sheng_watchdog_sample(w);
    uint32_t irq[8] = {};
    sheng_sample_interrupts(irq);
    const volatile uint32_t *id = sheng_idle_enter;
    const volatile uint32_t *d = native_legacy_direct, *c = native_cpufreq_gov;
    const volatile uint32_t *th = native_cpufreq_throttle, *g = native_gpu_dcvs;
    const volatile int32_t *t = native_thermal_now;
    // Each field is independently sampled. The USB reader deduplicates by
    // (slot, clock) and separately checks scanout-counter continuity.
    static const char fmt[] __attribute__((section("__DATA_CONST,__const"))) =
        "[perf1] seq=%u us=%llu panic_us=%llu usb_fail=%u events=%u,%u touch=%u,%u "
        "wdt=%u,%u,%u,%d,%u,%u,%u,%u "
        "mem=%llu,%llu,%llu,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "logger_s=%u unsupported=%u idle=%u,%u,%u,%u,%u,%u,%u,%u irq=%u,%u,%u,%u,%u,%u,%u,%u "
        "cpu=%u,%u,%u,%u,%u,%u,%u,%u,%u heat=%d,%d,%d,%d "
        "gpu=%u,%u,%u,%u,%u,%u "
        "dpu=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u frames=";
    constexpr int prefixCap = 1120, tailCap = 80;
    static_assert(prefixCap + sheng_perf::kFrames * sheng_perf::kFrameChars + tailCap <= 4096, "bounded telemetry");
    int n = snprintf(out, prefixCap, fmt, slot, (unsigned long long)now, (unsigned long long)firstPanic,
        publishFailures, cursor, end, edgeCount, native_touch_hid_reports,
        w[0], w[1], w[2], (int32_t)w[3], w[4], w[5], w[6], w[7],
        (unsigned long long)max_mem, (unsigned long long)max_mem_actual, (unsigned long long)sane_size,
        vm_page_pages, vm_page_excluded_pages, vm_page_free_count, vm_page_free_min, vm_page_free_target,
        vm_page_wire_count, vm_page_active_count, vm_page_inactive_count, vm_page_speculative_count,
        c_segment_pages_compressed,
        loggerS, __atomic_load_n(&sheng_platform_unsupported, __ATOMIC_RELAXED),
        id[0], id[1], id[2], id[3], id[4], id[5], id[6], id[7],
        irq[0], irq[1], irq[2], irq[3], irq[4], irq[5], irq[6], irq[7],
        c[1], c[2], th[1], c[4], c[5], th[4], c[7], c[8], th[7], t[0], t[1], t[2], t[4],
        g[1], g[4], g[3], native_adreno_recovery[0], native_adreno_recovery_fault[0], g[13],
        d[0], native_legacy_swapstat[10], d[7], d[2], d[3], d[4], d[5], d[9], d[10], d[11], d[12], d[13]);
    if (n <= 0 || n >= prefixCap) return 0;
    auto b = sheng_perf::encode(out + n, native_legacy_ring, native_legacy_ring_cap, cursor, end,
                                now, sheng_contact_edges, edgeCount);
    if (__atomic_load_n(&native_legacy_ring_count, __ATOMIC_ACQUIRE) - end >=
            native_legacy_ring_cap - (native_legacy_ring_cap > sheng_perf::kEntries ? sheng_perf::kEntries : 0)
            && end != cursor) {
        // A concurrent full overwrite invalidates the whole batch.
        b = {0, end - cursor, 0, 0};
    }
    cursor = end;
    n += b.frames * sheng_perf::kFrameChars;
    if (!b.frames) out[n++] = '-';
    int tail = snprintf(out + n, tailCap, " lost=%u,%u,%u\n", b.lostEvents, b.lostFrames, b.unknownPhase);
    if (tail <= 0 || tail >= tailCap) return 0;
    const unsigned bytes = (unsigned)(n + tail);
    IORegistryEntry *chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane);
    OSData *snapshot = chosen ? OSData::withBytes(out, bytes) : nullptr;
    if (!snapshot || !chosen->setProperty("ShengPerfV1", snapshot)) ++publishFailures;
    OSSafeReleaseNULL(snapshot);
    OSSafeReleaseNULL(chosen);
    return bytes;
}
