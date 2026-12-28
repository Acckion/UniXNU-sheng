#!/usr/bin/env python3
"""Host tests of sheng's platform sleep wake sources (package/tests/sheng_sleep_host.c, package/ShengSleep.h)
and real ShengSleep.cpp integration behavior (packed 64-bit generation/intent, WakeOnClamshell, reversed sleep)."""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kits/sheng' if (ROOT / 'kits/sheng').is_dir() else ROOT / 'package'

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'sheng-sleep-host'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1', '-g', '-fsanitize=address,undefined',
                    str(PACKAGE / 'tests/sheng_sleep_host.c'), '-o', str(exe)], check=True)
    result = subprocess.run([str(exe)], capture_output=True, text=True)
sys.stderr.write(result.stderr)
if result.returncode != 0:
    raise SystemExit('FAIL: sheng sleep host tests')
print(result.stdout.strip())
sleep_src = (PACKAGE / 'ShengSleep.cpp').read_text()
# In XNU, options=0 asks if sleep is enabled before the panel goes dark.
# The last gated transition (options=1) must still check all wake sources.
tablet_patch = (ROOT / 'patches/ipados27-dual/sheng-tablet-sleep.patch').read_text()
if tablet_patch.count('if (ready == NULL || (options != 0 && !ready()))') != 1:
    raise SystemExit('FAIL: sheng sleep admission or final cable and key guard changed')

if 'armcpu_sleep_psci_control(1, 0x40000004u)' not in sleep_src:
    raise SystemExit('FAIL: ShengSleep.cpp must default platform-sleep-psci to core-level 0x40000004u')
if 'armcpu_sleep_psci_control(1, 0x41000044u)' in sleep_src:
    raise SystemExit('FAIL: ShengSleep.cpp must not default to cluster 0x41000044u (resets to fastboot on wake)')
if sleep_src.index('sheng_dp_sleep_quiesce()') > sleep_src.index('sheng_display_standby_sleep_quiesce_gen('):
    raise SystemExit('FAIL: ShengSleep.cpp must call sheng_dp_sleep_quiesce() BEFORE sheng_display_standby_sleep_quiesce_gen()')
if sleep_src.index('sheng_dp_sleep_quiesce()') > sleep_src.index('sheng_display_standby_sleep_quiesce()'):
    raise SystemExit('FAIL: ShengSleep.cpp legacy weak fallback must appear after sleepWake()')
psci_patch = (ROOT / 'patches/xnu-12377/sheng-psci-idle.patch').read_text()
for marker in ('+\t\t\tsheng_clean_poc(cpu_data_ptr, sizeof(cpu_data_t));',
               '+\t\t\tsheng_clean_poc(CpuDataEntries, sizeof(CpuDataEntries));',
               '+\t\t\tsheng_clean_poc(&cpu_ttep, sizeof(cpu_ttep));',
               '+\t\t\tsheng_clean_poc(&wake_abstime, sizeof(wake_abstime));'):
    if marker not in psci_patch:
        raise SystemExit(f'FAIL: sheng-psci-idle.patch missing sleep-hook PoC clean: {marker!r}')

MOCK_HEADERS = {
    'IOKit/IOLib.h': r'''
#pragma once
#include <stdint.h>
typedef int IOReturn;
typedef uint32_t natural_t;
typedef uint32_t IOOptionBits;
typedef uint64_t IOByteCount;
typedef size_t vm_size_t;
constexpr IOReturn kIOReturnSuccess = 0;
constexpr uint32_t kIOMapAnywhere = 0;
constexpr uint32_t kIOMapInhibitCache = 0;
static inline void IOLog(const char *, ...) {}
static inline void IOSleep(unsigned) {}
''',
    'IOKit/IOMemoryDescriptor.h': '#pragma once\nclass IOMemoryMap { public: uintptr_t getVirtualAddress() const { return 0; } };\n',
    'IOKit/IODeviceMemory.h': r'''
#pragma once
#include <IOKit/IOMemoryDescriptor.h>
class IODeviceMemory {
public:
    static IODeviceMemory *withRange(uint64_t, IOByteCount) { return nullptr; }
    IOMemoryMap *map(uint32_t) { return nullptr; }
    void release() {}
};
''',
    'IOKit/IOMessage.h': r'''
#pragma once
constexpr uint32_t kIOMessageSystemWillSleep = 0xe0000280u;
constexpr uint32_t kIOMessageSystemWillNotSleep = 0xe0000290u;
constexpr uint32_t kIOMessageSystemWillPowerOn = 0xe0000320u;
constexpr uint32_t kIOMessageSystemHasPoweredOn = 0xe0000300u;
''',
    'kern/thread.h': r'''
#pragma once
typedef void *thread_t;
typedef int wait_result_t;
typedef int kern_return_t;
constexpr kern_return_t KERN_SUCCESS = 0;
typedef void (*thread_continue_t)(void *, wait_result_t);
static inline thread_t current_thread(void) { return nullptr; }
static inline void thread_set_thread_name(thread_t, const char *) {}
static inline void thread_deallocate(thread_t) {}
static inline kern_return_t kernel_thread_start(thread_continue_t, void *, thread_t *) { return KERN_SUCCESS; }
''',
    'kern/clock.h': '#pragma once\n',
    'pexpert/pexpert.h': r'''
#pragma once
#include <stdint.h>
static unsigned mockDeadline, mockUsb;
static inline int PE_parse_boot_argn(const char *name, void *out, int size) {
    if (size != sizeof(unsigned)) return 0;
    if (!strcmp(name, "platform-sleep-wake-after")) *(unsigned *)out = mockDeadline;
    else if (!strcmp(name, "usb")) *(unsigned *)out = mockUsb;
    else return 0;
    return 1;
}
''',
    'IOKit/pwr_mgt/RootDomain.h': r'''
#pragma once
#include <IOKit/IOLib.h>
#include <string>
#include <vector>
class IOService;
class IONotifier {};
class IOPMrootDomain {
public:
    std::vector<uint32_t> sleepHistory;
    unsigned publishes = 0;
    bool canPublish = true;
    bool setProperty(const char *name, void *bytes, unsigned length) {
        if (!canPublish || strcmp(name, "ShengSleepHistory") || length != 98 * sizeof(uint32_t)) return false;
        sleepHistory.resize(98);
        memcpy(sleepHistory.data(), bytes, length);
        ++publishes;
        return true;
    }
    std::vector<std::string> userActiveReasons;
    std::vector<std::string> wakeEventReasons;
    void requestUserActive(void *, const char *reason) {
        userActiveReasons.push_back(reason ? reason : "");
    }
    void claimSystemWakeEvent(void *, IOOptionBits, const char *reason) {
        wakeEventReasons.push_back(reason ? reason : "");
    }
};
''',
    'IOKit/IOService.h': r'''
#pragma once
#include <IOKit/pwr_mgt/RootDomain.h>
class IOService {
public:
    static inline IOPMrootDomain *mockRoot = nullptr;
    static IOPMrootDomain *getPMRootDomain() { return mockRoot; }
};
typedef IOReturn (*IOServiceInterestHandler)(void *, void *, natural_t, IOService *, void *, vm_size_t);
static IONotifier *mockRegistration;
static IOServiceInterestHandler mockInterest;
static bool mockPriority;
static inline IONotifier *registerPrioritySleepWakeInterest(IOServiceInterestHandler handler, void *, void *) {
    mockPriority = true;
    mockInterest = mockRegistration ? handler : nullptr;
    return mockRegistration;
}
static inline IONotifier *registerSleepWakeInterest(IOServiceInterestHandler handler, void *, void *) {
    mockInterest = mockRegistration ? handler : nullptr;
    return mockRegistration;
}
''',
}

INTEGRATION_DRIVER = r'''
#ifndef __APPLE__
#define weak_import weak
#endif
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "ShengSleep_host.cpp"

static unsigned gChecks = 0;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "sheng_sleep_int:%d: FAILED: %s\n", __LINE__, #x); exit(1); } ++gChecks; } while (0)

// Injectable board/platform hooks observed by the real ShengSleep.cpp callbacks.
static std::vector<std::string> gOrder;
static unsigned gPowerKeyPressed = 0;
static unsigned gKbReconcileCalls = 0;
static unsigned gBacklightReconcileCalls = 0;
static uint32_t gBacklightLastGen = 0;
static uint32_t gFakeWakeGen = 0;

extern "C" {
volatile uint32_t sheng_pm_settings_mask = SHENG_PM_SETTINGS_DEFAULT;
volatile struct armcpu_sleep_stats armcpu_sleep_stats = {};
volatile int32_t native_buttons_stats[10] = {3};
volatile int32_t native_keyboard_stats[17] = {7};
static int mockRegisterRc, mockPsci, deepRegistrations, psciWrites;
static uint32_t mockUsbStatus;
static bool mockUcsiValid = true, mockKeysReady = true;
static unsigned audioStop, audioStart, btStop, btStart, wifiOff, wifiOn, awdlStop, watchdogPing;
static const struct armcpu_sleep_board *registeredBoard;
int armcpu_sleep_register(const struct armcpu_sleep_board *board) { registeredBoard = board; return mockRegisterRc; }
int armcpu_sleep_register_deep(int (*)(void), void (*)(void)) { ++deepRegistrations; return 0; }
int armcpu_sleep_psci_control(int set, uint32_t value) {
    if (set) { ++psciWrites; mockPsci = (int)value; return 0; }
    return mockPsci;
}
#if SHENG_TABLET_SLEEP
bool (*volatile sheng_tablet_sleep_ready)(void);
volatile uint32_t native_legacy_panel_off = 1;
volatile uint32_t native_legacy_swapstat[16], native_backlight_bl_en[6];
volatile int32_t native_backlight_pair[4];
volatile uint32_t native_usb_stats[54];
bool qcom_ucsi_connection(uint32_t *generation, uint32_t *status) {
    *generation = 3; *status = mockUsbStatus; return mockUcsiValid;
}
bool sheng_buttons_sleep_ready() { return mockKeysReady; }
void sheng_audio_sleep_resume() { ++audioStart; }
void sheng_bt_sleep_resume() { ++btStart; }
#endif
int sheng_buttons_sleep_check(void) { return gPowerKeyPressed ? 1 : 0; }
void sheng_audio_sleep_quiesce(void) { ++audioStop; }
void sheng_bt_sleep_quiesce(void) { ++btStop; }
void sheng_gpu_sleep_quiesce(void) {}
void sheng_cpufreq_sleep_quiesce(void) {}
void sheng_wifi_awdl_sleep_quiesce(void) { ++awdlStop; }
void sheng_wifi_sleep_radio(int sleeping) { if (sleeping) ++wifiOff; else ++wifiOn; }
void sheng_dp_sleep_quiesce(void) { gOrder.push_back("dp_quiesce"); }
void sheng_dp_sleep_wake(void) { gOrder.push_back("dp_wake"); }
void sheng_display_standby_sleep_quiesce(void) { gOrder.push_back("standby_quiesce"); }
extern uint32_t gStrongFakeWakeGen;
void sheng_display_standby_wake_async(void) { ++gStrongFakeWakeGen; gOrder.push_back("standby_wake"); }
void sheng_backlight_reconcile_wake(uint32_t wake_gen) { ++gBacklightReconcileCalls; gBacklightLastGen = wake_gen; }
void sheng_keyboard_blank_changed(void) { ++gKbReconcileCalls; }
void boot_reset_watchdog_ping(void) { ++watchdogPing; }
int boot_reset_watchdog_sleep_suspend(void) { return 0; }
void boot_reset_watchdog_sleep_resume(void) {}
void sheng_power_policy_probe(void) {}
void sheng_led_probe(void) {}
}

static uint8_t gTlmmMem[SHENG_SLEEP_GPIO_COUNT * TB_GPIO_STRIDE];
static void setLidOpen(bool open) {
    *reg(SHENG_SLEEP_LID_GPIO, kIo) = open ? 1u : 0u;
}
static void resetTlmm(bool lidOpen) {
    memset(gTlmmMem, 0, sizeof gTlmmMem);
    gTlmm = reinterpret_cast<uintptr_t>(gTlmmMem);
    *reg(SHENG_SLEEP_LID_GPIO, kIntrCfg) = 0x7fu;
    *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 1u;
    setLidOpen(lidOpen);
}

int main() {
    IOPMrootDomain root;
    IOService::mockRoot = &root;
    resetTlmm(false);
    IONotifier notifier;
#if SHENG_TABLET_SLEEP
    mockUsb = 1;
    mockRegisterRc = 9;
    sleepThread(nullptr, 0);
    CHECK(sheng_sleep_stats[0] == -3 && !sheng_tablet_sleep_ready);
    mockRegisterRc = 0;
    for (unsigned deadline : {0u, 61u, 0xffffffffu}) {
        mockDeadline = deadline;
        sleepThread(nullptr, 0);
        CHECK(sheng_sleep_stats[0] == -6 && !sheng_tablet_sleep_ready);
    }
    mockDeadline = 15;
    for (int state : {0x40000004, 0x41000044, -1}) {
        mockPsci = state;
        sleepThread(nullptr, 0);
        CHECK(sheng_sleep_stats[0] == -6 && !sheng_tablet_sleep_ready);
    }
    mockPsci = 0;
    sleepThread(nullptr, 0);
    CHECK(sheng_sleep_stats[0] == -4 && !sheng_tablet_sleep_ready);
    mockRegistration = &notifier;
    sleepThread(nullptr, 0);
    CHECK(sheng_sleep_stats[0] == 2 && sheng_tablet_sleep_ready && mockPriority && mockInterest == sleepWake);
    CHECK(!deepRegistrations && !psciWrites && registeredBoard->tick_s == 10);
    CHECK(root.publishes == 1 && root.sleepHistory.size() == 98 && root.sleepHistory[0] == 1 && !root.sleepHistory[1]);
    registeredBoard->tick();
    CHECK(watchdogPing == 1);
    native_buttons_stats[0] = -9;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepNoPowerKey);
    native_buttons_stats[0] = 3;
    mockKeysReady = false;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepKeyBusy);
    mockKeysReady = true;
    native_legacy_panel_off = 0;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepPanelOn);
    native_legacy_panel_off = 1;
    mockUcsiValid = false;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepUsbUnknown);
    mockUcsiValid = true;
    mockUsbStatus = 1u << 19;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepUsbActive);
    mockUsbStatus = 0;
    for (uint32_t roles : {1u, 2u, 0x100u, 0x200u}) {
        native_usb_stats[44] = roles;
        CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepUsbActive);
    }
    native_usb_stats[44] = 0x10000u;
    mockPsci = 0x41000044;
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepUnsafePsci);
    mockPsci = 0;
    CHECK(sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepAllowed);
    mockInterest(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(!audioStart && !btStart && !wifiOn);
#else
    mockRegistration = &notifier;
    sleepThread(nullptr, 0);
    CHECK(sheng_sleep_stats[0] == 2 && !mockPriority && deepRegistrations == 1 && psciWrites == 1 && mockPsci == 0x40000004);
#endif

    // 1. 30 s WillSleep window + lid open + prepare() + WillNotSleep reconciliation.
    gOrder.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    CHECK(sheng_system_sleeping == 1u);
#if SHENG_TABLET_SLEEP
    mockInterest(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    CHECK(audioStop == 1 && btStop == 1 && wifiOff == 1 && awdlStop == 0);
#endif
    CHECK(gOrder.size() == 2 && gOrder[0] == "dp_quiesce" && gOrder[1] == "standby_quiesce");
    const uint64_t gen1State = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
    CHECK(sheng_sleep_state_active(gen1State) == 1u && sheng_sleep_state_intent(gen1State) == 0u);

    // Lid opens during WillSleep with WakeOnClamshell=1: records intent without clearing sheng_system_sleeping.
    setLidOpen(true);
    sheng_sleep_note_lid_state(false);
    CHECK(sheng_system_sleeping == 1u);
    CHECK(sheng_sleep_state_intent(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE)) == 1u);

    // prepare() keeps lid armed level-high enabled and preserves latched INTR_STATUS for immediate exit.
    *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 1u;
    prepare();
    CHECK(*reg(SHENG_SLEEP_LID_GPIO, kIntrCfg) == 0x73u);
    CHECK(*reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) == 1u);
    restore();

    // WillNotSleep clears sleeping, notifies keyboard & backlight, and requests user activity.
    gKbReconcileCalls = 0; gBacklightReconcileCalls = 0;
    root.userActiveReasons.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemWillNotSleep, nullptr, nullptr, 0);
    CHECK(sheng_system_sleeping == 0u);
    CHECK(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE) == 0ull);
    CHECK(gKbReconcileCalls == 1u && gBacklightReconcileCalls == 1u && gBacklightLastGen == gStrongFakeWakeGen && gStrongFakeWakeGen == 1u);
    CHECK(root.userActiveReasons.size() == 1 && root.userActiveReasons[0] == "sheng lid");

#if SHENG_TABLET_SLEEP
    mockInterest(nullptr, nullptr, kIOMessageSystemWillNotSleep, nullptr, nullptr, 0);
    CHECK(audioStart == 1 && btStart == 1 && wifiOn == 1);
#endif

    // 2. Lid open then re-close during WillSleep must clear intent and suppress requestUserActive.
    setLidOpen(false);
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    const uint32_t gen2 = sheng_sleep_state_active(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE));
    CHECK(gen2 == 2u);
    setLidOpen(true);
    sheng_sleep_note_lid_state(false);
    CHECK(sheng_sleep_state_intent(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE)) == 2u);
    setLidOpen(false);
    sheng_sleep_note_lid_state(true);
    CHECK(sheng_sleep_state_intent(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE)) == 0u);
    *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 1u;
    prepare();
    CHECK(*reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) == 0u);
    restore();
    root.userActiveReasons.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(root.userActiveReasons.empty());

    // 3. Packed 64-bit gSleepGenState: delayed gen-N CAS cannot overwrite gen-(N+1)'s intent.
    setLidOpen(false);
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    uint64_t staleGen3 = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
    CHECK(sheng_sleep_state_active(staleGen3) == 3u);
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    setLidOpen(true);
    sheng_sleep_note_lid_state(false);
    const uint64_t liveGen4 = __atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE);
    CHECK(sheng_sleep_state_active(liveGen4) == 4u && sheng_sleep_state_intent(liveGen4) == 4u);
    // Simulate delayed writer from gen 3 trying to CAS staleGen3 -> pack(3, 3): MUST fail and preserve pack(4, 4).
    const bool staleCasOk = __atomic_compare_exchange_n(
        &gSleepGenState, &staleGen3, sheng_sleep_state_pack(3u, 3u), false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
    CHECK(!staleCasOk);
    CHECK(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE) == liveGen4);
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);

    // 4. Stale ShengWakePower cleared at WillSleep so reversed sleep without prepare() does NOT wake full.
    setLidOpen(false);
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    prepare();
    gPowerKeyPressed = 1;
    CHECK(shouldWake(SHENG_SLEEP_POWER_INTID) == 1);
    CHECK(gSource == ShengWakePower);
    gPowerKeyPressed = 0;
    restore();
    root.userActiveReasons.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(root.userActiveReasons.size() == 1 && root.userActiveReasons[0] == "sheng power");
    // Now start next sleep (WillSleep) and reverse straight to HasPoweredOn WITHOUT calling prepare().
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    CHECK(gSource == ShengWakeNone);
    root.userActiveReasons.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(root.userActiveReasons.empty());

    // 5. WakeOnClamshell=0 suppresses lid intent, masks lid IRQ, rejects lid shouldWake, and skips lid userActive,
    //    while still waking keyboard thread on HasPoweredOn and honoring power-key wake.
    __atomic_store_n(&sheng_pm_settings_mask, SHENG_PM_SETTINGS_DEFAULT & ~SHENG_PM_BIT_WAKE_ON_CLAMSHELL, __ATOMIC_RELEASE);
    setLidOpen(false);
    sleepWake(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    setLidOpen(true);
    sheng_sleep_note_lid_state(false);
    CHECK(sheng_sleep_state_intent(__atomic_load_n(&gSleepGenState, __ATOMIC_ACQUIRE)) == 0u);
    *reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) = 1u;
    prepare();
    CHECK((*reg(SHENG_SLEEP_LID_GPIO, kIntrCfg) & SHENG_SLEEP_INTR_ENABLE) == 0u);
    CHECK(*reg(SHENG_SLEEP_LID_GPIO, kIntrStatus) == 0u);
    CHECK(shouldWake(SHENG_SLEEP_LID_INTID) == 0);
    gPowerKeyPressed = 1;
    CHECK(shouldWake(SHENG_SLEEP_POWER_INTID) == 1);
    gPowerKeyPressed = 0;
    restore();
    gKbReconcileCalls = 0;
    root.userActiveReasons.clear();
    sleepWake(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(gKbReconcileCalls == 1u);
    CHECK(root.userActiveReasons.size() == 1 && root.userActiveReasons[0] == "sheng power");

#if SHENG_TABLET_SLEEP
    CHECK(audioStop == audioStart && btStop == btStart && wifiOff == wifiOn && wifiOff == 7);
    CHECK(root.publishes == 1 && !root.sleepHistory[1]);  // aborted transitions do not count
    native_legacy_swapstat[8] = 3;
    native_backlight_pair[0] = 0; native_backlight_pair[1] = -1;
    native_backlight_pair[3] = 2;
    root.userActiveReasons.clear();
    root.wakeEventReasons.clear();
    mockInterest(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    registeredBoard->prepare();
    gPowerKeyPressed = 1;
    CHECK(registeredBoard->should_wake(SHENG_SLEEP_POWER_INTID));
    registeredBoard->restore();
    native_backlight_pair[1] = 0;
    armcpu_sleep_stats.entries = 1;
    armcpu_sleep_stats.phase = 5;
    armcpu_sleep_stats.last_intid = SHENG_SLEEP_POWER_INTID;
    armcpu_sleep_stats.asleep_ticks = 57600000;
    armcpu_sleep_stats.spurious = 1;
    armcpu_sleep_stats.last_reason = SHENG_SLEEP_ARMCPU_SOURCE;
    mockInterest(nullptr, nullptr, kIOMessageSystemWillPowerOn, nullptr, nullptr, 0);
    mockInterest(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    mockInterest(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(root.wakeEventReasons.size() == 1 && root.userActiveReasons.size() == 1);
    CHECK(sheng_tablet_sleep_ready() && !sheng_system_sleeping);
    CHECK(root.publishes == 2 && root.sleepHistory[1] == 1);
    auto rec = [&root](unsigned index) { return root.sleepHistory.data() + 2 + index * 24; };
    CHECK(rec(0)[0] == 1 && rec(0)[1] == 5 && rec(0)[2] == 1 && rec(0)[3] == 513 && rec(0)[4] == ShengWakePower);
    CHECK(rec(0)[5] == 3000 && rec(0)[6] == 0 && rec(0)[7] == 1 && !rec(0)[8] && !rec(0)[9]);
    CHECK(rec(0)[10] == 1 && rec(0)[11] == 3 && rec(0)[12] == 0 && rec(0)[13] == ~0u &&
          !rec(0)[14] && rec(0)[15] == ~0u && rec(0)[16] == 2 && rec(0)[20] == 0);
    native_backlight_bl_en[0] = 1; native_backlight_bl_en[5] = 0;
    native_legacy_swapstat[8] = 4;
    gPowerKeyPressed = 0;
    root.userActiveReasons.clear();
    root.wakeEventReasons.clear();
    mockInterest(nullptr, nullptr, kIOMessageSystemWillSleep, nullptr, nullptr, 0);
    registeredBoard->prepare();
    registeredBoard->restore();
    armcpu_sleep_stats.entries = 2;
    armcpu_sleep_stats.last_intid = 27;
    armcpu_sleep_stats.asleep_ticks = 288025948;
    armcpu_sleep_stats.ticks = 1;
    native_backlight_bl_en[5] = 3;
    armcpu_sleep_stats.last_reason = SHENG_SLEEP_ARMCPU_TIMER;
    mockInterest(nullptr, nullptr, kIOMessageSystemWillPowerOn, nullptr, nullptr, 0);
    mockInterest(nullptr, nullptr, kIOMessageSystemHasPoweredOn, nullptr, nullptr, 0);
    CHECK(!sheng_tablet_sleep_ready() && sheng_tablet_sleep_block == SleepWakeFault);
    CHECK(root.publishes == 3 && root.sleepHistory[1] == 2 && rec(1)[0] == 1 && rec(1)[3] == 513);
    CHECK(rec(0)[0] == 2 && rec(0)[2] == 2 && rec(0)[3] == 27 && rec(0)[4] == ShengWakeNone);
    CHECK(rec(0)[5] == 15001 && rec(0)[6] == 1 && rec(0)[7] == 0);
    CHECK(rec(0)[11] == 4 && rec(0)[14] == 1 && rec(0)[15] == 0 && rec(0)[21] == 1 && rec(0)[22] == 3);
    CHECK(root.userActiveReasons.empty() && root.wakeEventReasons.empty() && !sheng_system_sleeping);
    CHECK(audioStop == audioStart && btStop == btStart && wifiOff == wifiOn && wifiOff == 9);
    armcpu_sleep_stats.last_reason = SHENG_SLEEP_ARMCPU_STORM;
    CHECK(!sheng_tablet_sleep_ready());
    armcpu_sleep_stats.last_reason = SHENG_SLEEP_ARMCPU_SOURCE;
    armcpu_sleep_stats.cpu_off_failures = 1;
    CHECK(!sheng_tablet_sleep_ready());
    armcpu_sleep_stats.cpu_off_failures = 0;
    armcpu_sleep_stats.unarmed = 1;
    CHECK(!sheng_tablet_sleep_ready());
    armcpu_sleep_stats.unarmed = 0;
    armcpu_sleep_stats.masked = 1;
    CHECK(!sheng_tablet_sleep_ready());
    CHECK(!deepRegistrations && !psciWrites);
    // Isolated history replay. A failed property copy leaves the prior snapshot unchanged.
    const auto saved = root.sleepHistory;
    root.canPublish = false;
    armcpu_sleep_stats.entries = 3;
    recordSleep(&root);
    CHECK(root.sleepHistory == saved);
    root.canPublish = true;
    armcpu_sleep_stats.entries = 4;
    recordSleep(&root);
    CHECK(root.sleepHistory[1] == 4 && rec(1)[0] == 3 && rec(3)[0] == 1);
    armcpu_sleep_stats.entries = 5;
    recordSleep(&root);
    CHECK(root.sleepHistory[1] == 4 && rec(0)[0] == 5 && rec(3)[0] == 2);
#endif
    printf("sheng sleep integration (%s): %u checks PASS\n", SHENG_TABLET_SLEEP ? "24A446" : "macOS", gChecks);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)
    mock_inc = tmp_path / 'mock_inc'
    for rel, content in MOCK_HEADERS.items():
        dst = mock_inc / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content)
    sanitized = (sleep_src
                 .replace('__asm__ volatile("dsb sy" ::: "memory");', '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
                 .replace('__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));', 'hz = 19200000ull;'))
    (tmp_path / 'ShengSleep_host.cpp').write_text(sanitized)
    driver = tmp_path / 'sheng_sleep_integration_host.cpp'
    driver.write_text(INTEGRATION_DRIVER)
    strong_wake = tmp_path / 'sleep_strong_wake_gen.cpp'
    strong_wake.write_text(r'''
#include <cstdint>
extern "C" {
uint32_t gStrongFakeWakeGen = 0u;
uint32_t sheng_display_standby_wake_gen(void) { return gStrongFakeWakeGen; }
}
''')
    exe = tmp_path / 'sheng-sleep-integration-host'
    for target in (['-DXNU_TARGET_OS_OSX=1'],
                   ['-DXNU_TARGET_OS_IOS=1', '-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__',
                    '-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__=270000']):
        subprocess.run(['c++', '-std=c++17', *target, '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', '-O1', '-g',
                        '-fsanitize=address,undefined', '-I', str(tmp_path), '-I', str(mock_inc),
                        '-I', str(PACKAGE), str(driver), str(strong_wake), '-o', str(exe)], check=True)
        res = subprocess.run([str(exe)], capture_output=True, text=True)
        sys.stderr.write(res.stderr)
        if res.returncode != 0:
            raise SystemExit('FAIL: sheng sleep integration host tests')
        print(res.stdout.strip())

print('PASS: sheng sleep host tests')
