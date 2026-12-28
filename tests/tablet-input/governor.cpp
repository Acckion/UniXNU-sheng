// SPDX-License-Identifier: BSD-2-Clause-Patent
// Replay of sheng's actual TouchProbe, CpuFreqProbe and GpuPowerProbe blocks.
// This tests waiting and selection with synthetic time. No hardware or frame-rate claims.
#include "CpuFreqSnapshot.h"
#include "GpuDcvsPolicy.h"
#include "TouchLid.h"
#include <cstdio>
#include <initializer_list>
#include <cstdlib>
#include <cstring>
#include <cstdint>
static unsigned checks;
#define CHECK(x)                                                                                                  \
    do {                                                                                                          \
        ++checks;                                                                                                 \
        if (!(x)) {                                                                                               \
            std::fprintf(stderr, "check %u failed at %d %s\n", checks, __LINE__, #x);                             \
            std::abort();                                                                                         \
        }                                                                                                         \
    } while (0)
using event_t = void *;
using IOLock = void;
constexpr int THREAD_WAITING = 1, THREAD_UNINT = 2, THREAD_AWAKENED = 3, THREAD_CONTINUE_NULL = 0;
constexpr uint64_t ms = 1000000, kMillisecondScale = ms, epoch = 100000000;
constexpr unsigned SHENG_PM_LOW_POWER = 1;
static uint64_t simNow = epoch, expiry;
static uint32_t native_legacy_panel_off, sheng_system_sleeping, power, thermal, native_touch_count,
    native_touch_hid_reports, native_touch_edge_stats[4], native_gpu_dcvs_extra[5];
static int native_hid_input_results[8];
static unsigned wakes, clears, sleeps, waits;
static bool gScriptedDown, hadContacts, skipReport;
static struct {
    bool lock;
} pathTrace;
static event_t registered;
static void (*inject)();
static unsigned atRegistration = 0, atMs = 1;
static bool unblocked;
uint32_t readPowerMode() { return power; }
uint32_t readThermalLevel() { return thermal; }
bool touchResting() { return native_legacy_panel_off != 0; }
void publish(unsigned n, void *) {
    native_touch_count = touchResting() ? 0 : n;
    if (!skipReport)
        ++native_touch_hid_reports;
}
uint64_t mach_absolute_time() { return simNow; }
void nanoseconds_to_absolutetime(uint64_t n, uint64_t *p) { *p = n; }
void clock_interval_to_deadline(unsigned d, uint64_t scale, uint64_t *to) { *to = simNow + d * scale; }
void fire() {
    if (inject) {
        auto f = inject;
        inject = nullptr;
        f();
    }
}
int current_thread() { return 1; }
int assert_wait_deadline(event_t e, int, uint64_t d) {
    CHECK(!registered);
    registered = e;
    expiry = d;
    unblocked = false;
    ++waits;
    if (atRegistration)
        fire();
    return THREAD_WAITING;
}
int assert_wait_timeout(event_t e, int mode, uint64_t d, uint64_t scale) {
    return assert_wait_deadline(e, mode, simNow + d * scale);
}
void thread_wakeup(event_t e) {
    if (e == registered) {
        unblocked = true;
        ++wakes;
    }
}
void clear_wait(int, int) {
    CHECK(registered);
    ++clears;
    registered = nullptr;
}
int thread_block(int) {
    CHECK(registered);
    if (inject && epoch + atMs * ms <= expiry) {
        simNow = epoch + atMs * ms;
        fire();
    }
    if (!unblocked)
        simNow = expiry;
    registered = nullptr;
    return unblocked ? THREAD_AWAKENED : 0;
}
void IOSleep(unsigned d) {
    ++sleeps;
    expiry = simNow + d * ms;
    if (inject && epoch + atMs * ms <= expiry) {
        simNow = epoch + atMs * ms;
        fire();
    }
    simNow = expiry;
}
#include "observed.inc"

static void reset() {
    simNow = epoch;
    wakes = clears = sleeps = waits = power = thermal = 0;
    unblocked = false;
    native_legacy_panel_off = sheng_system_sleeping = native_touch_count = native_touch_hid_reports = 0;
    std::memset(native_hid_input_results, 0, sizeof(native_hid_input_results));
    std::memset(native_gpu_dcvs_extra, 0, sizeof(native_gpu_dcvs_extra));
    gScriptedDown = hadContacts = skipReport = false;
    registered = nullptr;
    inject = nullptr;
    atRegistration = 0;
    atMs = 1;
    gTouchWakeEnabled = 1;
    gCpuTouchPending = gCpuTouchArmed = gDcvsTouchPending = gDcvsArmed = 0;
    gDcvsLastDisplayWait = gDcvsPendingDisplayWait = 0;
    gDcvsDisplayWake = true;
}
static void begin() { dispatch(1); }
static auto getCpu() {
    return sheng_cpufreq_compute_policy_ex(power, native_legacy_panel_off, thermal, 60, 60, 100, 1);
}
static bool gpuEligible(bool activeRenderer = false, bool cooling = false, int gpuMc = 40000,
                        unsigned current = 1) {
    auto cfg = sheng_gpu_dcvs_make_config(1, 5, 80, true, 95, 5);
    sheng_gpu_dcvs_set_display_wake_mode(&cfg, SHENG_GPU_DISPLAY_WAKE_DESKTOP);
    cfg = sheng_gpu_dcvs_effective_config_ex(&cfg, power, native_legacy_panel_off != 0, thermal, activeRenderer);
    return sheng_gpu_dcvs_eligible(&cfg, cooling, gpuMc, current);
}
static void inputCases() {
    for (unsigned variant = 0; variant < 12; variant++) {
        reset();
        switch (variant) {
        case 0:
            dispatch(0);
            break;
        case 1:
            gScriptedDown = true;
            begin();
            break;
        case 2:
            native_hid_input_results[6] = -1;
            begin();
            break;
        case 3:
            skipReport = true;
            begin();
            break;
        case 4:
            native_legacy_panel_off = 1;
            begin();
            break;
        case 5:
            sheng_system_sleeping = 1;
            begin();
            break;
        case 6:
            power = 1;
            begin();
            break;
        case 7:
            thermal = 1;
            begin();
            break;
        case 8:
            gTouchWakeEnabled = 0;
            begin();
            break;
        case 9:
            hadContacts = true;
            dispatch(0);
            break;
        case 10:
            hadContacts = true;
            dispatch(4);
            break;
        case 11:
            dispatch(-1);
            break;
        }
        CHECK(!gCpuTouchPending && !gDcvsTouchPending && !wakes);
    }
    reset();
    begin();
    CHECK(gCpuTouchPending && gDcvsTouchPending);
    gCpuTouchPending = gDcvsTouchPending = 0;
    for (unsigned i = 0; i < 480; i++)
        dispatch(1 + i % 4);
    dispatch(0);
    CHECK(!gCpuTouchPending && !gDcvsTouchPending);
    dispatch(2);
    CHECK(gCpuTouchPending && gDcvsTouchPending);
}
static void timing() {
    for (unsigned wake = 0; wake <= 1; wake++)
        for (unsigned period : {16u, 32u}) {
            uint64_t sum = 0;
            for (unsigned t = 1; t < period; ++t) {
                reset();
                gTouchWakeEnabled = wake;
                inject = begin;
                atMs = t;
                auto p = getCpu();
                waitForTouchOrPoll(false, p, period);
                CHECK(simNow == epoch + (wake ? t : period) * ms);
                CHECK(!gCpuTouchPending && !gCpuTouchArmed && !registered);
                sum += (simNow - epoch - t * ms) / 1000;
            }
            printf("CPU enabled=%u poll_ms=%u simulated_mean_remaining_wait_us=%llu\n", wake, period,
                   (unsigned long long)(sum / (period - 1)));
        }
    for (unsigned wake = 0; wake <= 1; wake++)
        for (unsigned floor = 0; floor < 2; floor++) {
            const unsigned period = sheng_gpu_dcvs_poll_ms(false, floor, false);
            uint64_t sum = 0;
            for (unsigned t = 1; t < period; ++t) {
                reset();
                gTouchWakeEnabled = wake;
                inject = begin;
                atMs = t;
                gpuStep(gpuEligible(), period, epoch);
                CHECK(simNow == epoch + (wake ? (t < 2 ? 2 : t) : period) * ms);
                CHECK(!gDcvsTouchPending && !gDcvsArmed && !registered);
                CHECK(!gDcvsLastDisplayWait && !native_gpu_dcvs_extra[0] && !native_gpu_dcvs_extra[1]);
                sum += (simNow - epoch - t * ms) / 1000;
            }
            printf("GPU enabled=%u poll_ms=%u simulated_mean_remaining_wait_us=%llu\n", wake, period,
                   (unsigned long long)(sum / (period - 1)));
        }
    for (unsigned variant = 0; variant < 2; variant++) {
        reset();
        if (variant) {
            atRegistration = 1;
            inject = begin;
        } else
            begin();
        waitForTouchOrPoll(false, getCpu(), 16);
        CHECK(clears == 1 && !sleeps && !registered && !gCpuTouchPending);
        reset();
        if (variant) {
            atRegistration = 1;
            inject = begin;
        } else
            begin();
        gpuStep(true, 100, epoch);
        CHECK(clears == 1 && simNow == epoch + 2 * ms && !registered && !gDcvsTouchPending);
    }
    reset();
    inject = begin;
    waitForTouchOrPoll(true, getCpu(), 8);
    CHECK(!wakes && simNow == epoch + 8 * ms && sleeps == 1);
    reset();
    inject = sheng_gpu_note_display_wait;
    gpuStep(true, 100, epoch);
    CHECK(native_gpu_dcvs_extra[0] == 1 && native_gpu_dcvs_extra[1] == 1 && gDcvsLastDisplayWait == epoch + ms);
    reset();
    inject = []() {
        begin();
        sheng_gpu_note_display_wait();
    };
    gpuStep(true, 100, epoch);
    CHECK(native_gpu_dcvs_extra[0] == 1 && native_gpu_dcvs_extra[1] == 1);
    reset();
    waitForTouchOrPoll(false, getCpu(), 32);
    CHECK(simNow == epoch + 32 * ms && !wakes && !clears);
    reset();
    gpuStep(true, 100, epoch);
    CHECK(simNow == epoch + 100 * ms && !wakes && !clears);
}
static void policyCases() {
    for (unsigned p = 0; p < 3; p++)
        for (unsigned off = 0; off < 2; off++)
            for (unsigned level = 0; level <= 4; level++)
                for (unsigned sleep = 0; sleep < 2; sleep++) {
                    reset();
                    power = p;
                    native_legacy_panel_off = off;
                    thermal = level;
                    sheng_system_sleeping = sleep;
                    auto cpu = getCpu();
                    inject = begin;
                    waitForTouchOrPoll(false, cpu, cpu.poll_idle_ms);
                    bool ok = p != SHENG_PM_LOW_POWER && !off && !level && !sleep;
                    CHECK(wakes == unsigned(ok));
                    CHECK(simNow == epoch + (ok ? 1 : cpu.poll_idle_ms) * ms);
                    reset();
                    power = p;
                    native_legacy_panel_off = off;
                    thermal = level;
                    sheng_system_sleeping = sleep;
                    inject = begin;
                    bool eligible = gpuEligible();
                    gpuStep(eligible, 100, epoch);
                    CHECK(wakes == unsigned(ok && eligible));
                    CHECK(simNow == epoch + (ok && eligible ? 2 : 100) * ms);
                }
    for (unsigned v = 0; v < 4; v++) {
        reset();
        inject = begin;
        bool eligible = gpuEligible(v == 0, v == 1, v == 2 ? 92000 : 40000, v == 3 ? 8 : 1);
        CHECK(!eligible);
        gpuStep(eligible, 100, epoch);
        CHECK(simNow == epoch + 100 * ms && sleeps == 1 && !wakes);
    }
    reset();
    inject = []() {
        power = 1;
        begin();
    };
    waitForTouchOrPoll(false, getCpu(), 16);
    CHECK(!wakes && simNow == epoch + 16 * ms);
    reset();
    inject = []() {
        thermal = 3;
        begin();
    };
    gpuStep(true, 100, epoch);
    CHECK(!wakes && simNow == epoch + 100 * ms);
}
int main() {
    inputCases();
    timing();
    policyCases();
    printf("PASS %u checks, simulated waits only\n", checks);
}
