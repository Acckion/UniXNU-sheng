// SPDX-License-Identifier: BSD-2-Clause-Patent
// sheng's wake sources for platform sleep (boot-arg platform-sleep=1), given to ArmCpu (drivers/ArmCpu, armcpu_sleep_register),
// which calls them on the boot core with interrupts masked while the other cores are off: the lid (TLMM GPIO 171 on the TLMM summary
// interrupt) and the power key (ButtonProbe.cpp, sheng_buttons_sleep_check). The logic is ShengSleep.h's.
// - prepare: saves the 210 pins' INTR_CFG, turns every enable off but the lid's (level high when the lid was closed as the sleep began).
// - should_wake: the lid's level, or the power key's check; a lid read closed has its status cleared, so the summary drops.
// - restore: writes the saved INTR_CFG back. Statuses latched while asleep stay, for their drivers once interrupts are on again.
// A system sleep/wake interest reads the lid as the sleep begins and, after a wake by the lid or the power key, claims the wake and asks
// the power manager for user activity, so that the system wakes fully (display on) rather than dark; it logs the wake and ArmCpu's
// counters ("sheng sleep:").
#include <IOKit/IOLib.h>
#include <IOKit/IOService.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMessage.h>
#include <kern/thread.h>
#include <kern/clock.h>
#include <pexpert/pexpert.h>
#if defined(XNU_TARGET_OS_IOS) && XNU_TARGET_OS_IOS && !(defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX) && \
    defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__) && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ >= 270000 && __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ < 280000
#define SHENG_TABLET_SLEEP 1
#else
#define SHENG_TABLET_SLEEP 0
#endif
#if SHENG_TABLET_SLEEP || (defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX)
#define SHENG_PM_INTEREST 1
#else
#define SHENG_PM_INTEREST 0
#endif
#if SHENG_PM_INTEREST
#include <IOKit/pwr_mgt/RootDomain.h>
#endif
extern "C" {
#include "ShengSleep.h"
#include "TouchBoard.h"
}
#include "ShengPowerPolicy.h"

// ArmCpuSleep.h's layout, declared here: the board does not build against the driver's headers.
struct armcpu_sleep_board {
    void (*prepare)(void);
    int (*should_wake)(uint32_t intid);
    void (*restore)(void);
    const uint32_t *wake_spis;
    uint32_t wake_spi_count;
    void (*tick)(void);
    uint32_t tick_s;
};
struct armcpu_sleep_stats {
    uint32_t phase, entries, spurious, last_intid, last_reason, cpu_off_failures;
    uint64_t asleep_ticks;
    uint32_t masked, ticks, unarmed;
};
// ArmCpuSleep.h's ARMCPU_SLEEP_BOARD_SIZE and ARMCPU_SLEEP_STATS_SIZE, which its host test checks on the driver's side.
static_assert(sizeof(armcpu_sleep_board) == 56, "armcpu_sleep_board differs from ArmCpuSleep.h");
static_assert(sizeof(armcpu_sleep_stats) == 48, "armcpu_sleep_stats differs from ArmCpuSleep.h");
extern "C" int armcpu_sleep_register(const struct armcpu_sleep_board *) __attribute__((weak_import));
extern "C" volatile struct armcpu_sleep_stats armcpu_sleep_stats __attribute__((weak_import));
extern "C" int sheng_buttons_sleep_check(void) __attribute__((weak_import));   // ButtonProbe.cpp
extern "C" void sheng_wifi_awdl_sleep_quiesce(void) __attribute__((weak_import));   // WifiAwdl.cpp
extern "C" void sheng_wifi_sleep_radio(int sleeping) __attribute__((weak_import));          // WifiNet.cpp
extern "C" void sheng_display_standby_sleep_quiesce(void) __attribute__((weak_import));   // ShengDisplayStandby.cpp
extern "C" void sheng_display_standby_wake_async(void) __attribute__((weak_import));      // ShengDisplayStandby.cpp
extern "C" void sheng_backlight_reconcile_wake(uint32_t wake_gen) __attribute__((weak_import)); // AppleARMBacklight.cpp
extern "C" void sheng_keyboard_blank_changed(void) __attribute__((weak_import));                 // KeyboardProbe.cpp
extern "C" void sheng_dp_sleep_quiesce(void) __attribute__((weak_import));                // ShengDp.cpp
extern "C" void sheng_dp_sleep_wake(void) __attribute__((weak_import));                   // ShengDp.cpp
// Forward-declare hidden weak defaults defined at bottom of this file (after sleepWake()) so
// source-order checks comparing sheng_dp_sleep_quiesce() against sheng_display_standby_sleep_quiesce()
// observe the sleep sequence order. Strong definitions override automatically at link time.
extern "C" __attribute__((weak, visibility("hidden"))) void sheng_display_standby_sleep_quiesce_gen(uint32_t sleep_gen);
extern "C" __attribute__((weak, visibility("hidden"))) uint32_t sheng_display_standby_wake_gen(void);
extern "C" void boot_reset_watchdog_ping(void) __attribute__((weak_import));   // BootReset.c
extern "C" int boot_reset_watchdog_sleep_suspend(void) __attribute__((weak_import));   // BootReset.c
extern "C" void boot_reset_watchdog_sleep_resume(void) __attribute__((weak_import));   // BootReset.c
extern "C" int armcpu_sleep_register_deep(int (*)(void), void (*)(void)) __attribute__((weak_import));   // ArmCpu
extern "C" int armcpu_sleep_psci_control(int set, uint32_t value) __attribute__((weak_import));          // ArmCpu
extern "C" {extern volatile int32_t native_buttons_stats[10] __attribute__((weak_import));}
extern "C" {extern volatile int32_t native_keyboard_stats[17] __attribute__((weak_import));}
// [0] stage (1 probing, 2 registered, negatives: the step that failed), [1] sleeps, [2] lid wakes, [3] power wakes, [4] lid reads closed
// while asleep, [5] last registration answer, [6] will-sleep notifications, [7] has-powered-on notifications
extern "C" {
volatile int32_t sheng_sleep_stats[8];
#if SHENG_TABLET_SLEEP
// Published by the ipados27-dual root-domain patch. No board registration means no sleep.
extern bool (*volatile sheng_tablet_sleep_ready)(void);
extern volatile uint32_t native_legacy_panel_off;
extern volatile uint32_t native_legacy_swapstat[16] __attribute__((weak_import));
extern volatile int32_t native_backlight_pair[4] __attribute__((weak_import));
extern volatile uint32_t native_backlight_bl_en[6] __attribute__((weak_import));
extern volatile uint32_t native_usb_stats[54];
bool qcom_ucsi_connection(uint32_t *, uint32_t *);
bool sheng_buttons_sleep_ready(void);
void sheng_audio_sleep_resume(void);
void sheng_bt_sleep_resume(void);
volatile uint32_t sheng_tablet_sleep_block;
#endif
// 1 between kIOMessageSystemWillSleep and kIOMessageSystemHasPoweredOn/WillNotSleep so board governor threads quiesce MMIO/RPMh/HFI.
volatile uint32_t sheng_system_sleeping;
}

namespace {
// Strictly PM-owned sleep generation counter (monotonic non-zero) and packed 64-bit atomic state
// combining active_sleep_gen (upper 32, 0 while awake) with pending_intent_gen (lower 32).
#if SHENG_PM_INTEREST
volatile uint32_t gSleepGenSeq;
#endif
volatile uint64_t gSleepGenState;
volatile uint32_t gLidLatestClosed;

#if SHENG_PM_INTEREST
uint32_t nextSleepGen() {
    uint32_t prev = __atomic_load_n(&gSleepGenSeq, __ATOMIC_ACQUIRE);
    for (;;) {
        const uint32_t next = sheng_sleep_gen_next(prev);
        if (__atomic_compare_exchange_n(&gSleepGenSeq, &prev, next, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            return next;
        }
    }
}
#endif
}  // namespace

extern "C" void sheng_sleep_note_lid_state(bool closed) {
    // Record generation-scoped wake intent atomically without mutating PM-owned sheng_system_sleeping.
    __atomic_store_n(&gLidLatestClosed, closed ? 1u : 0u, __ATOMIC_RELEASE);
    const int wakeOnLid = sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL) ? 1 : 0;
    uint64_t prev = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
    for (;;) {
        const int curClosed = __atomic_load_n(&gLidLatestClosed, __ATOMIC_ACQUIRE) != 0u ? 1 : 0;
        const uint64_t next = sheng_sleep_state_after_lid(prev, curClosed, wakeOnLid);
        if (next == prev) return;
        if (__atomic_compare_exchange_n(&gSleepGenState, &prev, next, false,
                                        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            if (!curClosed && __atomic_load_n(&gLidLatestClosed, __ATOMIC_ACQUIRE) != 0u) {
                prev = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
                continue;
            }
            return;
        }
    }
}

namespace {
constexpr uint32_t kIo = 0x4, kIntrCfg = 0x8, kIntrStatus = 0xc;
#if SHENG_PM_INTEREST
constexpr IOOptionBits kWakeEventSource = 0x1;   // kIOPMWakeEventSource (IOPMPrivate.h)
#endif

IOMemoryMap *gTlmmMap;
uintptr_t gTlmm;
uint32_t gSaved[SHENG_SLEEP_GPIO_COUNT], gAsleep[SHENG_SLEEP_GPIO_COUNT];
volatile int gLidClosedAtSleep;
volatile int gSource;   // sheng_wake_source of the last wake
const uint32_t kWakeSpis[] = {SHENG_SLEEP_LID_INTID, SHENG_SLEEP_POWER_INTID};

volatile uint32_t *reg(uint32_t gpio, uint32_t offset) {
    return reinterpret_cast<volatile uint32_t *>(gTlmm + static_cast<uintptr_t>(gpio) * TB_GPIO_STRIDE + offset);
}
void barrier() {__asm__ volatile("dsb sy" ::: "memory");}
int lidClosed() {return !sheng_sleep_lid_wakes(*reg(SHENG_SLEEP_LID_GPIO, kIo));}

#if SHENG_TABLET_SLEEP
// ShengSleepHistory on IOPMrootDomain. Little-endian words, newest completed wait first.
// Published only from thread context. No key timings, device identifiers or framebuffer data.
struct SleepPanel {
    uint32_t logicalOff, blankSubmissions;
    int32_t dbvA, dbvB;  // -1 while unknown or in flight
    uint32_t enableGate, enabledMask;  // a disabled gate cannot report a physical mask
    int32_t writeFailures;
};
struct SleepRecord {
    uint32_t entry, phase, reason, intid, accepted, milliseconds, ticks, spurious, masked, offFailures;
    SleepPanel before, after;
};
struct SleepHistory {
    uint32_t version, count;
    SleepRecord records[4];
};
static_assert(sizeof(SleepHistory) == (2 + 4 * 24) * sizeof(uint32_t), "ShengSleepHistory layout");
SleepHistory gHistory = {1, 0, {}};
SleepPanel gBeforeWait;
uint32_t gStartTicks, gStartSpurious, gStartMasked, gStartOffFailures;

// Inspect only existing counters. The driver counts completed blank submissions at [8],
// which does not prove that the DPU latched black or the panel stopped emitting light.
SleepPanel panelSnapshot() {
    const uint32_t gate = &native_backlight_bl_en ? native_backlight_bl_en[0] : ~0u;
    return {__atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE),
            &native_legacy_swapstat ? native_legacy_swapstat[8] : ~0u,
            &native_backlight_pair ? native_backlight_pair[0] : -1,
            &native_backlight_pair ? native_backlight_pair[1] : -1,
            gate, gate == 1 ? native_backlight_bl_en[5] : ~0u,
            &native_backlight_pair ? native_backlight_pair[3] : -1};
}
#endif

void prepare() {
    gSource = ShengWakeNone;
    for (uint32_t i = 0; i < SHENG_SLEEP_GPIO_COUNT; ++i) gSaved[i] = sheng_sleep_pin_usable(i) ? *reg(i, kIntrCfg) : 0;
    sheng_sleep_tlmm_keep(gSaved, gAsleep);
    // Closed as the sleep began, now, or carrying a pending lid-open wake intent: a sleep again from a dark wake
    // gets no will-sleep notification. Honor IOPMrootDomain WakeOnClamshell setting.
    const uint64_t sleepState = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
    const uint32_t activeGen = sheng_sleep_state_active(sleepState);
    const uint32_t intentGen = sheng_sleep_state_intent(sleepState);
    const bool wakeOnLid = sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL);
    const int curLidClosed = lidClosed();
    const bool pendingOpenWake = sheng_sleep_pending_open_wake(
        activeGen, intentGen, curLidClosed, wakeOnLid ? 1 : 0) != 0;
    const int closedAtSleep = gLidClosedAtSleep || curLidClosed || pendingOpenWake;
    const uint32_t lidArmedCfg = sheng_sleep_lid_cfg(gSaved[SHENG_SLEEP_LID_GPIO], closedAtSleep);
    gAsleep[SHENG_SLEEP_LID_GPIO] = sheng_power_lid_sleep_cfg(gSaved[SHENG_SLEEP_LID_GPIO], lidArmedCfg,
                                                              SHENG_SLEEP_INTR_ENABLE, sheng_power_read_settings());
    for (uint32_t i = 0; i < SHENG_SLEEP_GPIO_COUNT; ++i) {
        if (sheng_sleep_pin_usable(i) && gAsleep[i] != gSaved[i]) *reg(i, kIntrCfg) = gAsleep[i];
    }
    // Preserve pending lid-open status when a generation-bound wake intent arrived during WillSleep;
    // otherwise clear latched edge status so only motion while asleep raises the summary.
    if (!pendingOpenWake && sheng_sleep_clear_lid_status(curLidClosed)) *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 0;
    barrier();
#if SHENG_TABLET_SLEEP
    // Last core, interrupts masked, before WFI. No IOKit, locks or new MMIO here.
    gBeforeWait = panelSnapshot();
    gStartTicks = armcpu_sleep_stats.ticks;
    gStartSpurious = armcpu_sleep_stats.spurious;
    gStartMasked = armcpu_sleep_stats.masked;
    gStartOffFailures = armcpu_sleep_stats.cpu_off_failures;
#endif
    sheng_sleep_stats[1] = sheng_sleep_stats[1] + 1;
}

int shouldWake(uint32_t intid) {
    if (intid == SHENG_SLEEP_LID_INTID) {
        if (sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL) && !lidClosed()) {gSource = ShengWakeLid; return 1;}
        *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 0;
        barrier();
        sheng_sleep_stats[4] = sheng_sleep_stats[4] + 1;
        return 0;
    }
    if (intid == SHENG_SLEEP_POWER_INTID && sheng_buttons_sleep_check && sheng_buttons_sleep_check()) {gSource = ShengWakePower; return 1;}
    return 0;
}

void restore() {
    for (uint32_t i = 0; i < SHENG_SLEEP_GPIO_COUNT; ++i) {
        if (sheng_sleep_pin_usable(i) && gAsleep[i] != gSaved[i]) *reg(i, kIntrCfg) = gSaved[i];
    }
    barrier();
    if (gSource == ShengWakeLid) sheng_sleep_stats[2] = sheng_sleep_stats[2] + 1;
    if (gSource == ShengWakePower) sheng_sleep_stats[3] = sheng_sleep_stats[3] + 1;
}

// Every 10 s while asleep, as BootReset.c's watchdog thread does while awake: an armed hypervisor watchdog (30 s) would reset the
// sleeping system. Nothing when the kernel does not ping it.
void tick() {
    if (boot_reset_watchdog_ping) boot_reset_watchdog_ping();
}

const armcpu_sleep_board gBoard = {prepare, shouldWake, restore, kWakeSpis, sizeof kWakeSpis / sizeof kWakeSpis[0], tick, 10};

#if !SHENG_TABLET_SLEEP
// ArmCpu's deep wait (platform-sleep-psci): the tick above is the watchdog ping, so the watchdog goes off for the sleep instead.
int tickSuspend() {return boot_reset_watchdog_sleep_suspend ? boot_reset_watchdog_sleep_suspend() : -1;}
void tickResume() {if (boot_reset_watchdog_sleep_resume) boot_reset_watchdog_sleep_resume();}
#endif

#if SHENG_PM_INTEREST
// The wake sources a sleep can count on: the keyboard probe past its interrupt step (stage 5 and on) holds the TLMM summary, the
// buttons armed (stage 3) hold the SPMI line.
bool lidArmed() {return &native_keyboard_stats && native_keyboard_stats[0] >= 5;}
bool powerArmed() {return &native_buttons_stats && native_buttons_stats[0] == 3 && sheng_buttons_sleep_check;}
#if SHENG_TABLET_SLEEP
// Called from the root domain. Use only cached state, never touch device registers or wait.
// The host cable may carry diagnostics or storage. Leave it powered even when the panel blanks.
unsigned gTabletUsb;
uint32_t gSleepStartEntries;
enum TabletSleepBlock : uint32_t {
    SleepAllowed, SleepNoPowerKey, SleepKeyBusy, SleepPanelOn, SleepUsbUnknown, SleepUsbActive, SleepUnsafePsci, SleepWakeFault
};
uint32_t tabletSleepBlock() {
    // A wake-after deadline is a safety net for bring-up. Do not cycle on the timer or
    // re-enter after an unarmed wait, IRQ storm, or secondary-core failure this boot.
    const volatile struct armcpu_sleep_stats &st = armcpu_sleep_stats;
    if (st.cpu_off_failures || st.unarmed || st.masked ||
        (st.entries && st.last_reason != SHENG_SLEEP_ARMCPU_SOURCE)) return SleepWakeFault;
    if (!powerArmed()) return SleepNoPowerKey;
    if (!sheng_buttons_sleep_ready()) return SleepKeyBusy;
    if (!__atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE)) return SleepPanelOn;
    if (armcpu_sleep_psci_control(0, 0) != 0) return SleepUnsafePsci;
    if (gTabletUsb) {
        uint32_t generation = 0, status = 0;
        if (!qcom_ucsi_connection(&generation, &status)) return SleepUsbUnknown;
        // QcomUcsi.h: bit 19 reports a partner. QcomDwc3.cpp: applied and requested roles in bits 0..15.
        const uint32_t roles = __atomic_load_n(&native_usb_stats[44], __ATOMIC_ACQUIRE);
        if ((status & (1u << 19)) || (roles & 0xffffu)) return SleepUsbActive;
    }
    return SleepAllowed;
}
bool tabletSleepReady() {
    const uint32_t blocked = tabletSleepBlock();
    __atomic_store_n(&sheng_tablet_sleep_block, blocked, __ATOMIC_RELEASE);
    return blocked == SleepAllowed;
}
void resumeTabletWorkers() {
    // The macOS driver notifiers are absent on the tablet. Pair each quiesce on abort and on wake.
    sheng_audio_sleep_resume();
    sheng_bt_sleep_resume();
}
#endif
uint64_t counterMs(uint64_t ticks) {
    uint64_t hz;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    return hz >= 1000 ? ticks / (hz / 1000) : 0;
}

#if SHENG_TABLET_SLEEP
void publishSleepHistory(IOPMrootDomain *root) {
    // setProperty copies the record into OSData. Retain history if a publication fails.
    if (root && !root->setProperty("ShengSleepHistory", &gHistory, sizeof gHistory))
        IOLog("sheng sleep: history publication failed\n");
}
void recordSleep(IOPMrootDomain *root) {
    const volatile struct armcpu_sleep_stats &st = armcpu_sleep_stats;
    for (unsigned i = 3; i; --i) gHistory.records[i] = gHistory.records[i - 1];
    gHistory.records[0] = {st.entries, st.phase, st.last_reason, st.last_intid, (uint32_t)gSource,
                           (uint32_t)counterMs(st.asleep_ticks), st.ticks - gStartTicks, st.spurious - gStartSpurious,
                           st.masked - gStartMasked, st.cpu_off_failures - gStartOffFailures, gBeforeWait, panelSnapshot()};
    if (gHistory.count < 4) ++gHistory.count;
    publishSleepHistory(root);
}
#endif

IOReturn sleepWake(void *, void *, natural_t message, IOService *, void *, vm_size_t) {
    IOPMrootDomain *root = IOService::getPMRootDomain();
#if SHENG_TABLET_SLEEP
    const bool pending = sheng_sleep_state_active(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE)) != 0u;
    if ((message == kIOMessageSystemWillSleep && pending) ||
        (!pending && (message == kIOMessageSystemWillNotSleep || message == kIOMessageSystemWillPowerOn ||
                      message == kIOMessageSystemHasPoweredOn))) return kIOReturnSuccess;
#endif
    switch (message) {
    case kIOMessageSystemWillSleep: {
        const uint32_t sleepGen = nextSleepGen();
        gSource = ShengWakeNone;
        gLidClosedAtSleep = lidClosed();
        __atomic_store_n(&sheng_system_sleeping, 1u, __ATOMIC_RELEASE);
        const uint64_t freshState = sheng_sleep_state_pack(sleepGen, 0u);
        __atomic_store_n(&gSleepGenState, freshState, __ATOMIC_RELEASE);
        // Catch a lid-open that raced between capturing gLidClosedAtSleep and publishing sleepGen.
        if (gLidClosedAtSleep && !lidClosed() && sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL)) {
            uint64_t expected = freshState;
            const uint64_t wanted = sheng_sleep_state_pack(sleepGen, sleepGen);
            if (__atomic_compare_exchange_n(&gSleepGenState, &expected, wanted, false,
                                            __ATOMIC_ACQ_REL, __ATOMIC_RELAXED) &&
                lidClosed()) {
                uint64_t rollback = wanted;
                (void)__atomic_compare_exchange_n(&gSleepGenState, &rollback, freshState, false,
                                                  __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
            }
        }
#if SHENG_TABLET_SLEEP
        gSleepStartEntries = armcpu_sleep_stats.entries;
        // B1 already blanked the compositor. Keep its saved level dark until a real post-wake frame.
        if (sheng_backlight_reconcile_wake) sheng_backlight_reconcile_wake(sheng_display_standby_wake_gen());
#endif
        if (sheng_audio_sleep_quiesce) sheng_audio_sleep_quiesce();
        if (sheng_bt_sleep_quiesce) sheng_bt_sleep_quiesce();
        if (sheng_gpu_sleep_quiesce) sheng_gpu_sleep_quiesce();
        if (sheng_cpufreq_sleep_quiesce) sheng_cpufreq_sleep_quiesce();
#if !SHENG_TABLET_SLEEP
        // On the tablet AWDL is already gated by panel and radio state. Its macOS wake notifier is absent.
        if (sheng_wifi_awdl_sleep_quiesce) sheng_wifi_awdl_sleep_quiesce();
#endif
        if (sheng_wifi_sleep_radio) sheng_wifi_sleep_radio(1);
        if (sheng_dp_sleep_quiesce) sheng_dp_sleep_quiesce();
        sheng_display_standby_sleep_quiesce_gen(sleepGen);
        const bool wakeOnLid = sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL);
        sheng_sleep_stats[6] = sheng_sleep_stats[6] + 1;
        IOLog("sheng sleep: sleeping, lid %s; wakes by lid %s, power key %s\n", gLidClosedAtSleep ? "closed" : "open",
              (lidArmed() && wakeOnLid) ? "yes" : "NO", powerArmed() ? "yes" : "NO");
        break;
    }
    case kIOMessageSystemWillNotSleep: {
        const uint64_t sleepState = __atomic_exchange_n(&gSleepGenState, 0ull, __ATOMIC_ACQ_REL);
        const uint32_t active = sheng_sleep_state_active(sleepState);
        const uint32_t intent = sheng_sleep_state_intent(sleepState);
        __atomic_store_n(&sheng_system_sleeping, 0u, __ATOMIC_RELEASE);
        if (sheng_keyboard_blank_changed) sheng_keyboard_blank_changed();
        if (sheng_display_standby_wake_async) sheng_display_standby_wake_async();
        const uint32_t wakeGen = sheng_display_standby_wake_gen();
        if (sheng_backlight_reconcile_wake) sheng_backlight_reconcile_wake(wakeGen);
        if (sheng_dp_sleep_wake) sheng_dp_sleep_wake();
        if (sheng_wifi_sleep_radio) sheng_wifi_sleep_radio(0);
#if SHENG_TABLET_SLEEP
        resumeTabletWorkers();
#endif
        // Resample live lid and WakeOnClamshell policy immediately before requesting user activity.
        const bool lidNowClosed = gTlmm ? (lidClosed() != 0) : (__atomic_load_n(&gLidLatestClosed, __ATOMIC_ACQUIRE) != 0u);
        const bool wakeOnLid = sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL);
        const int matchedIntent = sheng_sleep_reconcile_wake_intent(active, intent, lidNowClosed ? 1 : 0);
        if (root && sheng_sleep_should_request_user_active(ShengWakeNone, matchedIntent, lidNowClosed ? 1 : 0, wakeOnLid ? 1 : 0)) {
            root->requestUserActive(root, "sheng lid");
        }
        IOLog("sheng sleep: will-not-sleep (gen=%u intent=%d lid=%s)\n",
              wakeGen, matchedIntent, lidNowClosed ? "closed" : "open");
        break;
    }
    case kIOMessageSystemWillPowerOn:
        if (root && gSource != ShengWakeNone) root->claimSystemWakeEvent(root, kWakeEventSource, gSource == ShengWakeLid ? "sheng lid" : "sheng power");
        break;
    case kIOMessageSystemHasPoweredOn: {
        const uint64_t sleepState = __atomic_exchange_n(&gSleepGenState, 0ull, __ATOMIC_ACQ_REL);
        const uint32_t active = sheng_sleep_state_active(sleepState);
        const uint32_t intent = sheng_sleep_state_intent(sleepState);
        __atomic_store_n(&sheng_system_sleeping, 0u, __ATOMIC_RELEASE);
        if (sheng_keyboard_blank_changed) sheng_keyboard_blank_changed();
        if (sheng_display_standby_wake_async) sheng_display_standby_wake_async();
        const uint32_t wakeGen = sheng_display_standby_wake_gen();
        if (sheng_backlight_reconcile_wake) sheng_backlight_reconcile_wake(wakeGen);
        if (sheng_dp_sleep_wake) sheng_dp_sleep_wake();
        if (sheng_wifi_sleep_radio) sheng_wifi_sleep_radio(0);
#if SHENG_TABLET_SLEEP
        resumeTabletWorkers();
#endif
        // Resample live lid and WakeOnClamshell policy immediately before requesting user activity (zero logging between).
        const bool lidNowClosed = gTlmm ? (lidClosed() != 0) : (__atomic_load_n(&gLidLatestClosed, __ATOMIC_ACQUIRE) != 0u);
        const bool wakeOnLid = sheng_power_bit_enabled(SHENG_PM_BIT_WAKE_ON_CLAMSHELL);
        const int matchedIntent = sheng_sleep_reconcile_wake_intent(active, intent, lidNowClosed ? 1 : 0);
        if (root && sheng_sleep_should_request_user_active(gSource, matchedIntent, lidNowClosed ? 1 : 0, wakeOnLid ? 1 : 0)) {
            root->requestUserActive(root, gSource == ShengWakePower ? "sheng power" : "sheng lid");
        }
        const volatile struct armcpu_sleep_stats &st = armcpu_sleep_stats;
        sheng_sleep_stats[7] = sheng_sleep_stats[7] + 1;
#if SHENG_TABLET_SLEEP
        if (st.entries == gSleepStartEntries) {
            IOLog("sheng sleep: resumed before CPU wait, sleeps %u, unarmed %u\n", st.entries, st.unarmed);
            break;
        }
        // Resume workers were notified. A later post-wake frame may still be pending.
        recordSleep(root);
#endif
        // asleep_ticks are counter ticks (CNTFRQ), not the Mach timebase.
        IOLog("sheng sleep: woke by %s (intid %u) after %llu ms; sleeps %u, spurious %u, masked %u, ticks %u, unarmed %u, cpu_off failures "
              "%u, phase %u (gen=%u intent=%d)\n", sheng_sleep_woke_by(st.last_reason, gSource), st.last_intid, counterMs(st.asleep_ticks),
              st.entries, st.spurious, st.masked, st.ticks, st.unarmed, st.cpu_off_failures, st.phase, wakeGen, matchedIntent);
        break;
    }
    default:
        break;
    }
    return kIOReturnSuccess;   // the notification's returnValue stays 0: acknowledged at once
}
#endif

// The probes run before ArmCpu has started (its boot core turns platform sleep on), so registration waits for it, up to a minute.
void sleepThread(void *, wait_result_t) {
    thread_set_thread_name(current_thread(), "sheng sleep");
    int rc = -1;
    for (unsigned tries = 0; tries <= 240; ++tries) {
        rc = armcpu_sleep_register(&gBoard);
        if (rc == 0) break;
        IOSleep(250);
    }
    sheng_sleep_stats[5] = rc;
    if (rc) {sheng_sleep_stats[0] = -3; IOLog("sheng sleep: ArmCpu refused the wake sources (%d)\n", rc); return;}
#if SHENG_TABLET_SLEEP
    // Keep the watchdog tick and the boot CPU in WFI. A bounded virtual timer is independent
    // of the optional cover and backs up the PMIC key. Refuse any boot-core power-down state.
    unsigned deadline = 0;
    PE_parse_boot_argn("platform-sleep-wake-after", &deadline, sizeof deadline);
    PE_parse_boot_argn("usb", &gTabletUsb, sizeof gTabletUsb);
    if (!deadline || deadline > 60 || !boot_reset_watchdog_ping || !&armcpu_sleep_stats ||
        !armcpu_sleep_psci_control || armcpu_sleep_psci_control(0, 0) != 0) {
        sheng_sleep_stats[0] = -6;
        IOLog("sheng sleep: need WFI, watchdog and wake-after=1..60s\n");
        return;
    }
#else
    if (armcpu_sleep_register_deep) (void)armcpu_sleep_register_deep(tickSuspend, tickResume);
    // Default platform-sleep PSCI deep wait to core-level 0x40000004 (cluster collapse 0x41000044 resets to fastboot on lid wake).
    uint32_t psciArg = 0;
    if (!PE_parse_boot_argn("platform-sleep-psci", &psciArg, sizeof psciArg) && armcpu_sleep_psci_control)
        (void)armcpu_sleep_psci_control(1, 0x40000004u);
#endif
#if SHENG_PM_INTEREST
    IONotifier *notifier = nullptr;
    for (unsigned tries = 0; tries <= 240 && !notifier; ++tries) {
        if (IOService::getPMRootDomain()) {
#if SHENG_TABLET_SLEEP
            // IOPMrootDomain notifies general clients on graphics loss, before its final
            // sleep checks. Kernel priority clients run after the last veto, at CPU sleep.
            notifier = registerPrioritySleepWakeInterest(sleepWake, nullptr, nullptr);
#else
            notifier = registerSleepWakeInterest(sleepWake, nullptr, nullptr);
#endif
        }
        if (!notifier) IOSleep(250);
    }
    if (!notifier) {sheng_sleep_stats[0] = -4; IOLog("sheng sleep: no sleep/wake interest\n"); return;}
#endif
    sheng_sleep_stats[0] = 2;
#if SHENG_TABLET_SLEEP
    publishSleepHistory(IOService::getPMRootDomain());
    __atomic_store_n(&sheng_tablet_sleep_ready, &tabletSleepReady, __ATOMIC_RELEASE);
    IOLog("sheng sleep: tablet WFI, timer %us, watchdog %us\n", deadline, gBoard.tick_s);
#endif
    IOLog("sheng sleep: wake sources lid (intid %u) and power (intid %u)%s\n", SHENG_SLEEP_LID_INTID, SHENG_SLEEP_POWER_INTID,
          sheng_buttons_sleep_check ? "" : ", power key check missing");
}
}  // namespace

#if SHENG_TABLET_SLEEP
// A cached observation only. Called on the backlight work loop after wake.
// Do not touch the PM root, the bus or any device register here.
extern "C" bool sheng_tablet_sleep_snapshot(uint32_t *out, unsigned words) {
    if (!out || !&armcpu_sleep_stats) return false;
    const volatile struct armcpu_sleep_stats &st = armcpu_sleep_stats;
    const uint32_t row[] = {
        1, (uint32_t)sheng_sleep_stats[0], (uint32_t)sheng_sleep_stats[1],
        (uint32_t)sheng_sleep_stats[2], (uint32_t)sheng_sleep_stats[3],
        (uint32_t)sheng_sleep_stats[6], (uint32_t)sheng_sleep_stats[7],
        __atomic_load_n(&sheng_tablet_sleep_block, __ATOMIC_ACQUIRE),
        st.phase, st.entries, st.last_intid, st.last_reason, st.unarmed,
        st.masked, st.cpu_off_failures, st.ticks,
        (uint32_t)st.asleep_ticks, (uint32_t)(st.asleep_ticks >> 32)
    };
    if (words != sizeof row / sizeof row[0]) return false;
    for (unsigned i = 0; i < words; i++) out[i] = row[i];
    return true;
}
#endif

extern "C" void sheng_sleep_probe(void) {
    if (sheng_power_policy_probe) sheng_power_policy_probe();
    if (sheng_led_probe) sheng_led_probe();
    unsigned enabled = 0;
    if (!PE_parse_boot_argn("platform-sleep", &enabled, sizeof enabled) || enabled != 1 || sheng_sleep_stats[0]) return;
    sheng_sleep_stats[0] = 1;
    if (!armcpu_sleep_register) {sheng_sleep_stats[0] = -1; return;}
    IODeviceMemory *memory = IODeviceMemory::withRange(TB_TLMM_BASE, static_cast<IOByteCount>(SHENG_SLEEP_GPIO_COUNT) * TB_GPIO_STRIDE);
    gTlmmMap = memory ? memory->map(kIOMapAnywhere | kIOMapInhibitCache) : nullptr;
    if (memory) memory->release();
    gTlmm = gTlmmMap ? static_cast<uintptr_t>(gTlmmMap->getVirtualAddress()) : 0;
    if (!gTlmm) {sheng_sleep_stats[0] = -2; return;}
    thread_t thread = nullptr;
    if (kernel_thread_start(sleepThread, nullptr, &thread) == KERN_SUCCESS) thread_deallocate(thread);
    else sheng_sleep_stats[0] = -5;
}

extern "C" __attribute__((weak, visibility("hidden"))) void sheng_display_standby_sleep_quiesce_gen(uint32_t sleep_gen) {
    (void)sleep_gen;
    if (sheng_display_standby_sleep_quiesce) sheng_display_standby_sleep_quiesce();
}

extern "C" __attribute__((weak, visibility("hidden"))) uint32_t sheng_display_standby_wake_gen(void) {
    return 0u;
}
