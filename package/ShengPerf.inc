// SPDX-License-Identifier: MIT
// 24A446, native 16 KiB pages. The existing log worker is the sole reader.
// No new timers, hot-path allocations, VM walks or display register reads.
#include "ShengPerf.h"
#if defined(SHENG_UI_POLICY)
#include "ShengUiPolicy.h"
extern "C" void sheng_ui_policy_read(sheng_ui::Counters *out);
#if defined(SHENG_R26)
extern "C" uint32_t sheng_gpu_level_resyncs(void);
#endif
#endif
#include <mach/mach_time.h>
#include <kern/clock.h>
#include <sys/event_private.h>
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
extern uint32_t sheng_dpu_perf[9], sheng_bo_spans[2];
extern uint64_t sheng_bo_saved_bytes;
extern volatile uint32_t native_dpu9_ubwc_diag[10];
extern volatile int32_t native_dpu9_stats[8], native_dpu9_ubwc_mode;
extern uint32_t sheng_gpu_stage[22];
extern uint64_t sheng_gpu_stage_us[6];
extern volatile uint32_t native_adreno_scanout_waits[7], native_gpu_dcvs_extra[5], native_cpufreq_ramp[9];
extern volatile uint64_t native_adreno_submit_us[8], native_adreno_fence_wake[8];
extern volatile uint32_t sheng_gpu_busy_pm;
uint64_t sheng_cpu_idle_mach(int cpu);
extern volatile uint32_t native_adreno_job_time[8], native_adreno_bo_memory[8], native_adreno_import_memory[4];
extern volatile uint32_t native_usb_stats[54];
extern uint32_t vm_page_free_wanted, vm_page_free_wanted_privileged, vm_page_cleaned_count;
extern uint32_t memorystatus_available_pages, memorystatus_level;
extern vm_pressure_level_t memorystatus_vm_pressure_level;
void sheng_sample_interrupts(uint32_t *out);
unsigned sheng_perf_sample(char *out, unsigned cap, uint32_t slot, unsigned loggerS, unsigned panicSeen);
}

extern "C" unsigned sheng_perf_sample(char *out, unsigned cap, uint32_t slot, unsigned loggerS, unsigned panicSeen) {
    if (cap < sheng_perf::kCap) return 0;
    static uint32_t cursor, publishFailures;
    static uint64_t firstPanic, firstSample;
    const uint32_t end = __atomic_load_n(&native_legacy_ring_count, __ATOMIC_ACQUIRE);
    const uint32_t edgeCount = __atomic_load_n(&sheng_contact_count, __ATOMIC_ACQUIRE);
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    uint64_t now = ns / 1000u;
    if (!firstSample) firstSample = now;
    if (panicSeen && !firstPanic) firstPanic = now;
    uint32_t w[8] = {};
    sheng_watchdog_sample(w);
    uint32_t irq[8] = {};
    sheng_sample_interrupts(irq);
    const volatile uint32_t *id = sheng_idle_enter;
    const volatile uint32_t *d = native_legacy_direct, *c = native_cpufreq_gov;
    const volatile uint32_t *th = native_cpufreq_throttle, *g = native_gpu_dcvs;
    const volatile int32_t *t = native_thermal_now;
    const volatile uint32_t *s = native_legacy_swapstat, *bo = native_adreno_bo_memory;
    const volatile uint32_t *jobs = native_adreno_job_time;
    const volatile uint32_t *sw = native_adreno_scanout_waits;
    const volatile uint64_t *sub = native_adreno_submit_us, *fw = native_adreno_fence_wake;
    uint32_t count[22];
    uint64_t stageUs[6], idleUs[8];
    for (unsigned i = 0; i < 22; ++i) count[i] = __atomic_load_n(&sheng_gpu_stage[i], __ATOMIC_RELAXED);
    for (unsigned i = 0; i < 6; ++i) stageUs[i] = __atomic_load_n(&sheng_gpu_stage_us[i], __ATOMIC_RELAXED);
    for (unsigned i = 0; i < 8; ++i) {
        uint64_t duration = 0;
        absolutetime_to_nanoseconds(sheng_cpu_idle_mach((int)i), &duration);
        idleUs[i] = duration / 1000u;
    }
    uint32_t stats[9];
    for (unsigned i = 0; i < 9; ++i) stats[i] = __atomic_load_n(&sheng_dpu_perf[i], __ATOMIC_RELAXED);
    // Each field is independently sampled. The USB reader deduplicates by
    // (slot, clock) and separately checks scanout-counter continuity.
    static const char fmt[] __attribute__((section("__DATA_CONST,__const"))) =
        "[perf2] seq=%u us=%llu panic_us=%llu usb_fail=%u events=%u,%u touch=%u,%u "
        "wdt=%u,%u,%u,%d,%u,%u,%u,%u "
        "mem=%llu,%llu,%llu,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "logger_s=%u unsupported=%u idle=%u,%u,%u,%u,%u,%u,%u,%u irq=%u,%u,%u,%u,%u,%u,%u,%u "
        "cpu=%u,%u,%u,%u,%u,%u,%u,%u,%u heat=%d,%d,%d,%d "
        "gpu=%u,%u,%u,%u,%u,%u "
        "dpu=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "start_us=%llu pressure=%u,%u,%u,%u,%u,%u usb_link=%u,%u,%u "
        "planes=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "work=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "buffers=%u,%u,%u,%u,%u,%u,%u,%u,%u,%llu "
        "phases=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
        "phase_us=%llu,%llu,%llu,%llu,%llu,%llu "
        "issue_us=%llu,%llu,%llu,%llu,%llu,%llu,%llu "
        "scan_wait=%u,%u,%u,%u,%u,%u,%u "
        "fence_wake=%llu,%llu,%llu,%llu,%llu,%llu,%llu "
        "idle_us=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu "
        "route=%u,%u,%u,%u,%u,%u "
        "speed=%u,%u,%u,%u,%u,%u,%u "
#if defined(SHENG_UI_POLICY)
        "governor=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u "
#if defined(SHENG_R26)
        "eco=%u,%u,%u,%u,%u,%u,%u,%u,%u "
#endif
#endif
        "frames=";
#if defined(SHENG_UI_POLICY)
    sheng_ui::Counters counters{};
    sheng_ui_policy_read(&counters);
    const uint32_t *ui = counters.v;
#endif
    constexpr int prefixCap = 2992, tailCap = 48;
    static_assert(tailCap >= sizeof(" lost=4294967295,4294967295,4294967295\n"), "short loss footer");
    static_assert(prefixCap + sheng_perf::kFrames * sheng_perf::kFrameChars + tailCap <= sheng_perf::kCap, "bounded telemetry");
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
        d[0], native_legacy_swapstat[10], d[7], d[2], d[3], d[4], d[5], d[9], d[10], d[11], d[12], d[13], (unsigned long long)firstSample,
        __atomic_load_n(&memorystatus_available_pages, __ATOMIC_RELAXED), memorystatus_level,
        (uint32_t)memorystatus_vm_pressure_level, vm_page_free_wanted, vm_page_free_wanted_privileged,
        vm_page_cleaned_count, (native_usb_stats[10] & 0x10100000u) == 0x10100000u, native_usb_stats[12], native_usb_stats[13],
        stats[0], stats[1], stats[2], stats[3], stats[4], stats[5], stats[6], stats[7], stats[8],
        native_dpu9_ubwc_diag[5], native_dpu9_ubwc_diag[6],
        s[0], s[11], s[8], (uint32_t)vsyncEvents[1], (uint32_t)vsyncEvents[3],
        jobs[0], jobs[2], jobs[3], jobs[4], jobs[5], jobs[6],
        bo[0], bo[2], bo[4], bo[5], native_adreno_import_memory[0],
        native_adreno_import_memory[1], native_adreno_import_memory[2],
        __atomic_load_n(&sheng_bo_spans[0], __ATOMIC_RELAXED),
        __atomic_load_n(&sheng_bo_spans[1], __ATOMIC_RELAXED),
        (unsigned long long)__atomic_load_n(&sheng_bo_saved_bytes, __ATOMIC_RELAXED),
        count[0], count[1], count[2], count[3], count[4], count[5], count[6], count[7], count[8], count[9],
        count[10], count[11], count[12], count[13], count[14], count[15], count[16], count[17], count[18],
        count[19], count[20], count[21], (unsigned long long)stageUs[0], (unsigned long long)stageUs[1],
        (unsigned long long)stageUs[2], (unsigned long long)stageUs[3], (unsigned long long)stageUs[4],
        (unsigned long long)stageUs[5], (unsigned long long)sub[0], (unsigned long long)sub[1],
        (unsigned long long)sub[2], (unsigned long long)sub[3], (unsigned long long)sub[4],
        (unsigned long long)sub[5], (unsigned long long)sub[6], sw[0], sw[1], sw[2], sw[3], sw[4], sw[5], sw[6],
        (unsigned long long)fw[0], (unsigned long long)fw[1], (unsigned long long)fw[2],
        (unsigned long long)fw[3], (unsigned long long)fw[4], (unsigned long long)fw[5],
        (unsigned long long)fw[6], (unsigned long long)idleUs[0], (unsigned long long)idleUs[1],
        (unsigned long long)idleUs[2], (unsigned long long)idleUs[3], (unsigned long long)idleUs[4],
        (unsigned long long)idleUs[5], (unsigned long long)idleUs[6], (unsigned long long)idleUs[7],
        (uint32_t)native_dpu9_stats[2], (uint32_t)native_dpu9_stats[3], native_dpu9_ubwc_diag[0],
        (uint32_t)native_dpu9_ubwc_mode, native_dpu9_ubwc_diag[8], jobs[1],
        __atomic_load_n(&sheng_gpu_busy_pm, __ATOMIC_RELAXED), g[12], native_gpu_dcvs_extra[3],
        native_gpu_dcvs_extra[4], native_cpufreq_ramp[2], native_cpufreq_ramp[5], native_cpufreq_ramp[8]
#if defined(SHENG_UI_POLICY)
        , ui[0], ui[1], ui[2], ui[3], ui[4], ui[5], ui[6], ui[7], ui[8], ui[9],
        ui[10], ui[11], ui[12], ui[13], ui[14], ui[15], ui[16], ui[17], ui[18]
#if defined(SHENG_R26)
        , ui[19], ui[20], ui[21], ui[22], ui[23], ui[24], ui[25], ui[26], sheng_gpu_level_resyncs()
#endif
#endif
        );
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
    if (!snapshot || !chosen->setProperty("ShengPerfV2", snapshot)) ++publishFailures;
    OSSafeReleaseNULL(snapshot);
    OSSafeReleaseNULL(chosen);
    return bytes;
}
