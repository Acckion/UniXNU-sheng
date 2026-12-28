// SPDX-License-Identifier: BSD-2-Clause-Patent
// Pure policy exercise. The synthetic trace from UniXNU/UniXNU-fuxi#45 is not a tablet recording.
#include "GpuDcvsPolicy.h"
#include <cassert>
#include <cstdio>

constexpr uint64_t ms = 1000000;
constexpr unsigned floor_mhz = 220;
static ShengGpuDcvsDecision vote(const ShengGpuDcvsSpanSample &s,
                                 unsigned mode = SHENG_GPU_PM_AUTO, bool off = false,
                                 unsigned pressure = 0, int32_t temp = 40000) {
    auto base = sheng_gpu_dcvs_make_config(1, 1, 80, true, 95, 5);
    sheng_gpu_dcvs_set_display_wake_mode(&base, SHENG_GPU_DISPLAY_WAKE_DESKTOP);
    auto cfg = sheng_gpu_dcvs_effective_config_ex(&base, mode, off, pressure, false);
    ShengGpuDcvsInput a{};
    a.cur = 1;
    a.span_active = s.span_active;
    a.active = a.busy_active = true;
    a.sum_busy = s.sum_busy;
    a.sum_ns = s.sum_ns;
    a.need_mhz = a.peak_mhz = s.need_mhz;
    a.disp_age_ns = UINT64_MAX;
    a.gpu_mc = temp;
    ShengGpuDcvsState st{};
    return sheng_gpu_dcvs_decide(&cfg, &a, &st);
}

static void check_continuous() {
    // Every arithmetic result must match the original last-N sum during normal 16 ms polling.
    for (unsigned n = 1; n <= SHENG_GPU_SPAN_MAX; ++n) {
        ShengGpuDcvsSpan span{};
        sheng_gpu_dcvs_span_init(&span, n);
        for (unsigned step = 0; step < 500; ++step) {
            auto duration = [](unsigned i) -> uint64_t { return (i % 17) * ms; };
            auto rate = [](unsigned i) -> uint32_t { return sheng_gpu_mhz[1 + i % 8]; };
            auto v = sheng_gpu_dcvs_span_record(&span, duration(step), 16*ms, rate(step), step % 17);
            const unsigned used = step < n ? step+1 : n;
            uint64_t busy = 0, work = 0;
            unsigned bits = 0;
            for (unsigned k = 0; k < used; ++k) {
                const auto t = duration(step-k);
                busy += t;
                work += t * rate(step-k);
                if (t) bits |= 1u << k;
            }
            const uint64_t length = used * 16 * ms;
            assert(v.sum_busy == busy && v.sum_ns == length && v.sum_work == work);
            assert(v.need_mhz == 2 * work / length && v.busy_pm == 1000 * busy / length);
            assert(v.span_active == bits);
        }
    }
}

int main() {
    check_continuous();
    assert(sheng_gpu_dcvs_poll_ms(false, true, false) == 100);
    assert(sheng_gpu_dcvs_poll_ms(false, false, false) == 16);
    ShengGpuDcvsSpan span{};
    sheng_gpu_dcvs_span_init(&span, 3);
    auto record = [&](uint64_t busy, uint64_t ns) {
        return sheng_gpu_dcvs_span_record(&span, busy, ns, floor_mhz, busy > 0);
    };
    record(0, 100*ms);
    record(0, 100*ms);
    auto current = record(81300000, 100*ms);
    auto before = current;
    before.sum_ns += 200*ms;
    before.busy_pm = before.sum_busy * 1000 / before.sum_ns;
    before.need_mhz = before.sum_work * 2 / before.sum_ns;
    assert(before.need_mhz == 119 && before.busy_pm == 271 && vote(before).want == 1);
    assert(current.need_mhz == 357 && current.busy_pm == 813 && vote(current).want == 4);
    auto fast = record(13*ms, 16*ms);
    assert(fast.sum_ns == 16*ms && fast.sum_busy == 13*ms && fast.span_active == 1);
    assert(record(0, 49999999).sum_ns == 65999999);
    auto edge = record(0, 50000000);
    assert(edge.sum_ns == 50000000 && edge.span_active == 0 && edge.need_mhz == 0);
    assert(record(0, 250*ms).sum_ns == 250*ms);
    assert(record(1, 0).sum_ns == 0);
    assert(record(17*ms, 16*ms).busy_pm == 1000);
    sheng_gpu_dcvs_span_reset(&span);
    assert(record(0, 16*ms).span_active == 0);
    assert(span.at == 1 && span.span == 3);
    auto busy = record(100*ms, 100*ms);
    assert(vote(busy).want == 8);
    assert(vote(busy, SHENG_GPU_PM_LOW_POWER).want <= 5);
    assert(vote(busy, SHENG_GPU_PM_AUTO, true).want <= 3);
    assert(vote(busy, SHENG_GPU_PM_AUTO, false, 3).want <= 2);
    assert(vote(busy, SHENG_GPU_PM_AUTO, false, 4).want == 1);
    assert(vote(busy, SHENG_GPU_PM_AUTO, false, 0, 96000).want == 1);
    sheng_gpu_dcvs_span_init(&span, 0);
    assert(span.span == 1);
    sheng_gpu_dcvs_span_init(&span, 100);
    assert(span.span == SHENG_GPU_SPAN_MAX);
    std::printf("PASS: 4000 fast-window comparisons, transitions, clamps, reset and power caps\n");
    std::printf("Synthetic #45 burst, no touch or display boost: old %u pm, %llu MHz demand, L%u; new %u pm, %llu MHz demand, L%u\n",
                before.busy_pm, (unsigned long long)before.need_mhz, vote(before).want,
                current.busy_pm, (unsigned long long)current.need_mhz, vote(current).want);
}
