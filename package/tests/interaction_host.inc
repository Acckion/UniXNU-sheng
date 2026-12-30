// SPDX-License-Identifier: BSD-2-Clause-Patent
// Each run owns a fresh process. The frequency table is the synthetic SM8550
// snapshot from this host harness. A vote is not a measured CPU frequency.
static unsigned gGpuNotifications;
extern "C" void sheng_gpu_touch_started() { ++gGpuNotifications; }
static int runInteraction(const char *tag, const std::string &scene) {
    static native_cpufreq_rec ring[kCpuFreqRing];
    native_cpufreq_ring = ring;
    gHostBuildTag = tag;
    initSm8550Windows();
    native_thermal_info[0] = 2;
    native_thermal_info[1] = 1;
    for (auto &v : native_thermal_now) v = scene == "warm" ? 85000 : 75000;
    if (scene == "missing") native_thermal_now[2] = kThermalNone;
    const bool idle = scene == "tap" || scene == "idle" || scene == "poll" || scene == "wake";
    const bool cpu = scene == "saturated";
    gHostGpuRenderActive.store(scene == "render", std::memory_order_relaxed);
    sheng_gpu_busy_pm = scene == "invalid-gpu" ? 1234 : idle ? 0 : scene == "cpu" ? 300 : 880;
    gIncrementSubmitOnSleep = !idle;
    gPollFallback = scene == "poll";
    configure(4);
    sheng_cpufreq_probe();
    sheng_power_mode = scene == "low-power" ? SHENG_PM_LOW_POWER : SHENG_PM_AUTO;
    native_legacy_panel_off = scene == "panel-off";
    if (scene == "pressure") sheng_thermal_pressure_level = 1;
    gThermalMemMc = 61000;
    gThermalGpuMc = 76000;
    std::array<uint32_t, 8> busy = {240, 240, 240, 330, 330, 330, 330, 260};
    if (idle) busy.fill(10);
    if (cpu) busy.fill(940);
    gBusySchedule.assign(120, busy);
    gOnSleepStep = [&](size_t step) {
        if (scene == "sleep" && (step == 40 || step == 45)) {
            sheng_system_sleeping = step == 40;
        }
        if (scene == "wake" && step == 70) sheng_governors_touch_started();
        if (!idle || (scene == "tap" && step == 1) || (scene == "wake" && step == 70))
            native_hid_input_events[6] = native_hid_input_events[6]+1;
    };
    try { governorThread(nullptr, 0); } catch (const StopSampler &) {}
    gOnSleepStep = nullptr;
    CHECK(native_cpufreq_count > 80 && native_cpufreq_count <= gBusySchedule.size());
    sheng_ui::Counters counts{};
    sheng_ui_policy_read(&counts);
    const auto *v = counts.v;
    using namespace sheng_ui;
    auto &last = ring[native_cpufreq_count - 1];
    auto &first = ring[2];
    CHECK(v[Valid] == 1 && v[Windows] == native_cpufreq_count);
    if (scene == "wake") {
        CHECK(v[Contacts] == 1 && gGpuNotifications == 1 && gWakeCalls == 1);
        CHECK(!(ring[69].flags & 1) && (ring[70].flags & 1));
        CHECK(ring[70].vote_mhz[2] == 2995);
    }
    uint64_t boostedStart = 0, releasedAfterMs = 0;
    uint32_t voteChecksum = 0, onsetChecksum = 0;
    for (unsigned i = 0; i < native_cpufreq_count; ++i) {
        const auto &r = ring[i];
        for (unsigned d = 0; d < 3; ++d)
            voteChecksum = voteChecksum*101u + r.vote_mhz[d];
        if (i == 16u) onsetChecksum = voteChecksum;
        if ((r.flags & 1u) && !boostedStart) boostedStart = r.abs;
        if (!(r.flags & 1u) && boostedStart && !releasedAfterMs) {
            uint64_t ns = 0;
            absolutetime_to_nanoseconds(r.abs-boostedStart, &ns);
            releasedAfterMs = ns/1000000u;
        }
    }
    std::printf("{\"ticks\":%u,\"on\":%u,\"valid\":%u,\"framing\":%u,\"boosted\":%u,"
                "\"eligible\":%u,\"sustained\":%u,\"released\":%u,\"idle\":%u,\"wait\":%u,"
                "\"slept\":%u,\"contacts\":%u,\"release_ms\":%u,\"onset\":%u,\"votes\":%u,"
                "\"reduced\":[%u,%u,%u],\"first\":[%u,%u,%u],\"last\":[%u,%u,%u]}\n",
                native_cpufreq_count, v[Adaptive], v[Valid], v[Frames], v[Boosted],
                v[Eligible], v[Sustained], v[ReleasedTail], v[LightIdle], gLongestWait,
                gLongestSleep, v[Contacts], (unsigned)releasedAfterMs, onsetChecksum, voteChecksum,
                v[ReducedLittle], v[ReducedGold], v[ReducedPrime],
                first.vote_mhz[0], first.vote_mhz[1], first.vote_mhz[2],
                last.vote_mhz[0], last.vote_mhz[1], last.vote_mhz[2]);
    native_cpufreq_ring = nullptr;
    cleanup();
    return 0;
}
