// SPDX-License-Identifier: BSD-2-Clause-Patent
// The IOKit and GENI stubs come from check-lid-clamshell-host.py.
#include "backlight.inc"

extern "C" {volatile int32_t native_als_stats[16] = {};}
static uint32_t mockResumeCount;
extern "C" bool sheng_tablet_sleep_snapshot(uint32_t *p, unsigned words) {
    if (words != 18) return false;
    for (unsigned i=0;i<words;i++) p[i]=0;
    p[0]=1; p[6]=mockResumeCount;
    return true;
}

int main() {
#ifdef CHECK_LEGACY
    static_assert(!kPairedPolling, "paired polling must be off outside iPadOS 27");
#else
    static_assert(kPairedPolling, "run the iPadOS 27 branch");
#endif
    IOLock lock{};
    gBacklightStateLock = &lock;
    uint32_t mmio[2] = {};
    for (unsigned i = 0; i < 2; ++i) gSe[i].va = &mmio[i];

    ShengBacklight bl{};
    IOTimerEventSource tick{}, fade{}, lid{}, wake{}, attach{};
    bl.tick = &tick;
    bl.fade = &fade;
    bl.lid = gLidTimer = &lid;
    bl.wake = gWakeTimer = &wake;
    bl.attachTimer = &attach;
    bl.blEnGate = false;
    for (auto &engine : bl.engine) {
        engine.usable = true;
        engine.written = -1;
    }
    auto done = [&](unsigned i, uint8_t value = 0, int result = GeniDone) {
        auto &bus = bl.engine[i].bus;
        CHECK(bus.phase == GeniBusy);
        bus.phase = GeniIdle;
        bus.data = value;
        bl.finished(i, result);
    };
    auto poll = [&](uint64_t ms) {
        gMockNowMs += ms;
        ShengBacklight::tickFired(&bl, &tick);
    };
    auto &a = bl.engine[0];
    auto &b = bl.engine[1];
    CHECK(ShengBacklight::begin(&bl, nullptr, nullptr, nullptr, nullptr) == kIOReturnSuccess);
#ifdef CHECK_LEGACY
    CHECK(attach.msCalls == 1 && attach.lastMs == 1);
    puts("PASS original backlight IRQ attachment");
    return 0;
#endif
    CHECK(!bl.irqMode && !attach.msCalls && a.step == ShengBacklight::StepReadLsb);
    done(1, 1);
    done(1, 120);
    CHECK(!bl.published && b.written == 961 && !b.bus.writes_started && !a.bus.writes_started);
    done(0, 2);
    done(0, 150);
    CHECK(bl.published && bl.level == 1202 && !a.bus.writes_started);
    bl.sleepPublishOK = false;
    ShengBacklight::alsInfoFired(&bl, nullptr);
    CHECK(!bl.sleepPublishes);
    bl.sleepPublishOK = true;
    ShengBacklight::alsInfoFired(&bl, nullptr);
    ShengBacklight::alsInfoFired(&bl, nullptr);
    CHECK(bl.sleepPublishes == 1 && bl.sleepInfoLast[0] == 1);
    ++mockResumeCount;
    ShengBacklight::alsInfoFired(&bl, nullptr);
    CHECK(bl.sleepPublishes == 2 && bl.sleepInfoLast[6] == 1);
    CHECK(b.bus.writes_started == 1 && b.bus.last_val == 2);
    done(1);
    CHECK(b.bus.last_val == 150 && native_backlight_pair[1] == -1);
    done(1);
    CHECK(native_backlight_stats[2] == 1202 && native_backlight_pair[1] == 1202);

    // Coalesce rapid changes without postponing a poll or mixing bytes.
    bl.beginFade(615, 0);
    const auto first = bl.scheduled;
    CHECK(a.bus.last_val == 7 && b.bus.last_val == 7 && first != 0);
    bl.beginFade(930, 0);
    CHECK(bl.scheduled == first && a.sending == 615 && b.sending == 615);
    done(0);
    CHECK(a.bus.last_val == (615 >> 3));
    done(0);
    CHECK(a.sending == 930 && a.bus.last_val == 2 && native_backlight_stats[2] == 1202);
    done(1); done(1);
    done(0); done(0);
    CHECK(native_backlight_stats[2] == 1202 && native_backlight_pair[1] == -1);
    done(1); done(1);
    CHECK(native_backlight_stats[2] == 930);
    bl.armTick();
    CHECK(!bl.scheduled && tick.cancelCalls);

    // A failed MSB must restart at the low byte after two bounded delays.
    bl.beginFade(707, 0);
    done(0); done(0);
    done(1); done(1, 0, GeniError);
    CHECK(b.retryAt == 8 * NSEC_PER_MSEC && !b.writeFailed && b.written == -1);
    poll(7);
    CHECK(b.step == ShengBacklight::StepNone && !geni_i2c_busy(&b.bus));
    poll(1);
    CHECK(b.step == ShengBacklight::StepWriteLsb && b.bus.last_val == 3);
    done(1, 0, GeniError);
    CHECK(b.retryAt == 24 * NSEC_PER_MSEC);
    poll(16);
    done(1, 0, GeniError);
    CHECK(b.writeFailed && b.written == -1 && native_backlight_pair[2] == 2 && native_backlight_pair[3] == 1);
    CHECK(native_backlight_stats[2] == 930);
    bl.setLevel(707, true);
    CHECK(!bl.scheduled && b.writeFailed);
    bl.beginFade(707, 0);
    CHECK(!b.writeFailed && b.step == ShengBacklight::StepWriteLsb && !geni_i2c_busy(&a.bus));
    done(1); done(1);
    CHECK(native_backlight_stats[2] == 707);

    // The display and lid gates must win over a user request until the new wake is ready.
    native_backlight_stats[0] = 4;
    CHECK(!sheng_display_key_wake_eligible());
    sheng_backlight_display(false);
    CHECK(sheng_display_key_wake_eligible());
    sheng_backlight_lid(true);
    CHECK(!sheng_display_key_wake_eligible());
    sheng_backlight_lid(false);
    CHECK(sheng_display_key_wake_eligible());
    ShengBacklight::lidFired(&bl, &lid);
    CHECK(bl.target == 0);
    done(0); done(0); done(1); done(1);
    CHECK(native_backlight_stats[2] == 0);
    bl.beginFade(1330, 0);
    CHECK(bl.target == 0 && bl.level == 1330 && !bl.scheduled);
    sheng_backlight_display(true);
    CHECK(gWaitingForFrame && gWaking);
    CHECK(!sheng_display_key_wake_eligible());
    gMockNowMs += 599;
    ShengBacklight::wakeFired(&bl, &wake);
    CHECK(gWaitingForFrame && bl.target == 0);
    sheng_backlight_lid(true);
    gMockNowMs += 50;
    ShengBacklight::wakeFired(&bl, &wake);
    CHECK(bl.target == 0 && !geni_i2c_busy(&a.bus) && !geni_i2c_busy(&b.bus));
    sheng_backlight_lid(false);
    gMockNowMs += 601;
    ShengBacklight::wakeFired(&bl, &wake);
    CHECK(bl.target == 1330 && !gWaitingForFrame);
    done(0); done(0); done(1); done(1);
    CHECK(native_backlight_stats[2] == 1330 && a.written == b.written);

    // Even with live light reports and a pending B1 request the only timer
    // scheduled by the observer is its read-only diagnostic publication.
    IOTimerEventSource info{};
    bl.alsInfo = &info;
    const auto writes = a.bus.writes_started + b.bus.writes_started;
    const auto fades = fade.msCalls;
    gRequest = (1ull << 63) | (1330ull << 16);
    native_als_stats[0] = 1;
    native_als_stats[1] = 6;
    for (int32_t mlux : {0, 271000, 29000, 271000, 3872000, 270000}) {
        native_als_stats[8] = mlux;
        ShengBacklight::alsInfoFired(&bl, &info);
        CHECK(gRequest == ((1ull << 63) | (1330ull << 16)));
        CHECK(bl.to == 1330 && bl.level == 1330 && bl.target == 1330);
        CHECK(!attach.msCalls && fade.msCalls == fades && info.lastMs == 1000);
        CHECK(a.bus.writes_started + b.bus.writes_started == writes);
    }
    ShengBacklight::requestFired(&bl, nullptr);
    CHECK(!gRequest && bl.level == 1330 && !native_als_stats[11]);
    bl.alsInfo = nullptr;
    puts("PASS tablet ALS diagnostics cannot replace B1 requests or start fades");

    // Force a failing optional BL_EN post-write. Each retry completes both
    // brightness bytes, so resetting the budget at MSB would loop forever.
    bl.blEnGate = true;
    for (auto &e : bl.engine) {e.blEnValid = true; e.blEnabled = true; e.blEnBase = kBlEnBit;}
    bl.beginFade(0, 0);
    done(0); done(0); done(0);
    for (int iteration = 0; iteration < 3; ++iteration) {
        done(1); done(1);
        CHECK(b.step == ShengBacklight::StepWriteBlEnPost && b.written == -1);
        done(1, 0, GeniError);
        if (iteration < 2) poll(8 * (iteration + 1));
    }
    bl.armTick();
    CHECK(b.writeFailed && !bl.scheduled && native_backlight_stats[2] == 1330);
    bl.beginFade(0, 0);
    done(1); done(1); done(1);
    CHECK(!a.blEnabled && !b.blEnabled && native_backlight_stats[2] == 0);
    bl.beginFade(941, 0);
    CHECK(a.step == ShengBacklight::StepWriteBlEnPre && b.step == ShengBacklight::StepWriteBlEnPre);
    done(1); done(1); done(1); done(0); done(0); done(0);
    CHECK(a.blEnabled && b.blEnabled && native_backlight_stats[2] == 941);

    // A startup read that never completes must end in a bounded number of attempts.
    // The good channel must not be programmed with a guessed level.
    bl.blEnGate = bl.published = false;
    for (auto &e : bl.engine) {e.started = false; e.written = -1; e.bus.writes_started = 0;}
    ShengBacklight::begin(&bl, nullptr, nullptr, nullptr, nullptr);
    done(1, 5); done(1, 128);
    poll(25); poll(8); poll(25); poll(16); poll(25);
    CHECK(bl.published && a.writeFailed && a.bus.timeouts == 3 && !bl.scheduled);
    CHECK(native_backlight_stats[3] == -1 && native_backlight_stats[4] == 1029);
    CHECK(!a.bus.writes_started && !b.bus.writes_started);
    printf("PASS iPadOS paired backlight: %u checks\n", gChecks);
}
