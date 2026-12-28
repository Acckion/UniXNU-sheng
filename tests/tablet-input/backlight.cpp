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

    // Active ALS uses the paired engines and their idle IRQ attach timer.
    // Drive the production callbacks instead of guessing brightness from a
    // request count. Complete every real two-byte transfer on both buses.
    gBacklightInstance = &bl;
    auto drain = [&](int32_t expected) {
        for (unsigned i = 0; i < 2; ++i) {
            auto &e = bl.engine[i];
            if (geni_i2c_busy(&e.bus)) {done(i); done(i);}
            CHECK(e.written == expected && !geni_i2c_busy(&e.bus));
        }
        CHECK(native_backlight_stats[2] == expected);
    };
    auto fire = [&](uint32_t ms) {
        CHECK(gAlsScheduled == 1);
        gMockNowMs += ms;
        ShengBacklight::attachFired(&bl, &attach);
        CHECK(!bl.irqMode && !gMockLockDepth);
    };
    auto step = [&](uint32_t ms) {
        gMockNowMs += ms;
        ShengBacklight::fadeStep(&bl, &fade);
    };
    auto manual = [&](uint32_t level) {
        gRequest = (1ull << 63) | ((uint64_t)level << 16);
        ShengBacklight::requestFired(&bl, nullptr);
        drain((int32_t)level);
    };
    for (uint32_t nits = 1, prev = 0; nits <= 500; ++nits) {
        const uint32_t level = ShengBacklight::alsLevel(nits << 16);
        CHECK(level >= 892 && level <= 1878 && level >= prev);
        prev = level;
    }
    sheng_backlight_set_als(0);
    sheng_backlight_set_als(-1);
    CHECK(!gAlsScheduled);
    sheng_backlight_set_als(15 << 16);
    sheng_backlight_set_als(140 << 16);
    CHECK(attach.msCalls == 1 && attach.lastMs == 350 && !gRequest && !native_als_stats[11]);
    fire(350);
    CHECK(bl.to == 1627 && bl.level == 1330 && native_als_stats[11] == 1);
    step(225);
    CHECK(bl.level > 1330 && bl.level < 1627);
    drain((int32_t)bl.level);
    step(225);
    drain(1627);
    sheng_backlight_set_als(142 << 16);
    fire(350);
    CHECK(native_als_stats[11] == 1 && !gAlsScheduled);
    sheng_backlight_set_als(15 << 16);
    fire(350);
    CHECK(bl.to == 892 && native_backlight_request[1] == 950);
    step(950);
    drain(892);

    // A queued manual request wins both orders. Continuing ambient jitter
    // must not reset a manual level, even after the pause has expired.
    sheng_backlight_set_als(300 << 16);
    gRequest = (1ull << 63) | (1200ull << 16);
    fire(350);
    CHECK(bl.to == 892 && gRequest == ((1ull << 63) | (1200ull << 16)));
    ShengBacklight::requestFired(&bl, nullptr);
    drain(1200);
    sheng_backlight_set_als(15 << 16);
    fire(15000);
    CHECK(bl.to == 1200 && !gAlsScheduled);
    sheng_backlight_set_als(300 << 16);
    manual(1288);
    fire(350);
    CHECK(bl.to == 1288 && !gAlsScheduled);
    sheng_backlight_set_als(240 << 16);
    fire(350);
    CHECK(bl.to == 1288 && gAlsScheduled && attach.lastMs == 500);
    fire(12000);
    CHECK(bl.to == 1805 && native_als_stats[11] == 3);
    step(450);
    drain(1805);

    // Do not turn on at zero brightness, on a stale sample after link
    // loss, during a blank frame, or before the new frame is confirmed.
    manual(0);
    sheng_backlight_set_als(80 << 16);
    fire(13000);
    CHECK(bl.to == 0 && !bl.target);
    manual(1120);
    sheng_backlight_set_als(80 << 16);
    sheng_backlight_cancel_als();
    fire(2000);
    CHECK(bl.to == 1120);
    sheng_backlight_set_als(300 << 16);
    fire(350);
    step(225);
    const auto mid = bl.level;
    CHECK(mid > 1120 && mid < 1878);
    drain((int32_t)mid);
    sheng_backlight_display(false);
    ShengBacklight::lidFired(&bl, &lid);
    drain(0);
    step(225);
    CHECK(bl.level == mid && bl.to == mid && !bl.target);
    sheng_backlight_set_als(15 << 16);
    fire(350);
    sheng_backlight_display(true);
    sheng_backlight_set_als(300 << 16);
    fire(350);
    CHECK(gWaitingForFrame && !bl.target && bl.level == mid);
    gMockNowMs += 251;
    ShengBacklight::wakeFired(&bl, &wake);
    drain((int32_t)mid);
    sheng_backlight_set_als(300 << 16);
    fire(350);
    step(450);
    drain(1878);
    CHECK(native_als_stats[11] == 5 && !gAlsScheduled);
    manual(1330);
    gBacklightInstance = nullptr;
    puts("PASS automatic DBV bounds, B1 priority, single-report convergence, blank/wake and link loss");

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
