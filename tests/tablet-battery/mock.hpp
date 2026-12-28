// SPDX-License-Identifier: BSD-2-Clause-Patent
// IOKit stand-ins preserve equality and dirty publication semantics. No hardware access.
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <climits>
#include <map>
#include <string>
#include <vector>
#include <tuple>
#include <algorithm>
#include "ShengBattmgr.h"
#define SHENG_TABLET_BATTERY_NOTIFY 1
#define SHENG_BAT_DC
#define SHENG_PM_BIT_AC_CONNECTED 1u
#define PE_parse_boot_argn(key, ptr, sz)                                                                        \
    do {                                                                                                        \
        if (input != UINT32_MAX)                                                                                \
            *(ptr) = input;                                                                                     \
    } while (0)
static int checks = 0;
#define CHECK(x)                                                                                                \
    do {                                                                                                        \
        ++checks;                                                                                               \
        if (!(x)) {                                                                                             \
            std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x);                                           \
            std::exit(2);                                                                                       \
        }                                                                                                       \
    } while (0)
using Values = std::map<std::string, int64_t>;
struct OSSymbol {
    std::string key;
    static OSSymbol *withCString(const char *s) { return new OSSymbol{s}; }
    void release() const { delete this; }
};
#define OSSafeReleaseNULL(x)                                                                                    \
    do {                                                                                                        \
        if (x)                                                                                                  \
            (x)->release();                                                                                     \
        (x) = nullptr;                                                                                          \
    } while (0)
struct OSNumber {
    uint32_t value;
    static OSNumber *withNumber(unsigned long long v, unsigned bits) {
        CHECK(bits == 32);
        return new OSNumber{uint32_t(v)};
    }
    void release() { delete this; }
};
struct OSDictionary {
    Values entries;
    static OSDictionary *withCapacity(int) { return new OSDictionary; }
    void setObject(const char *k, OSNumber *v) { entries[k] = v->value; }
    void release() { delete this; }
};
constexpr char kIOPMPSBatteryHealthKey[] = "health", kIOPMPSAdapterDetailsFamilyKey[] = "family",
               kIOPMPSAdapterDetailsWattsKey[] = "watts", kIOPMPSAdapterDetailsVoltage[] = "mv",
               kIOPMPSAdapterDetailsAmperageKey[] = "ma", kIOPMPSAdapterDetailsKey[] = "adapter";
struct Timer {
    std::vector<int> calls;
    void setTimeoutMS(int ms) { calls.push_back(ms); }
    void cancelTimeout() { calls.push_back(-1); }
};
uint64_t now;
uint64_t chargeNowMs() { return now; }
uint32_t sheng_battery_panel_epoch;
volatile uint32_t native_legacy_panel_off, sheng_system_sleeping, sheng_pm_settings_mask;
volatile int32_t sheng_battery_ac_connected;
int native_battery_stats[16];
std::vector<int> ac;
void sheng_power_policy_set_ac(int val) { ac.push_back(val); }
struct Service {
    ShengBattmgr bm{};
    ShengAcDebounce acDebounce{};
    int lastExternal = -1;
    bool published = false, systemSleeping = false, acDebounceArmed = false, serialPublished = false,
         chargeThermalEnabled = true, usbDown = false;
    struct {
        bool active = false;
    } chargeThermal;
    Timer debounceTimer, refreshTimer;
    Timer *acDebounceTimer = &debounceTimer, *refresh = &refreshTimer;
    std::vector<int> ops;
    Values values;
    std::map<std::string, Values> dict;
    bool dirty = false;
    int registered = 0, updates = 0, notifications = 0;
    Service() {
        sheng_battmgr_init(&bm);
        sheng_battmgr_ac_debounce_init(&acDebounce);
    }
    void number(const char *key, int64_t value) {
        auto it = values.find(key);
        if (it == values.end() || it->second != value)
            dirty = true;
        values[key] = value;
    }
    void string(const char *key, const char *value) { number(key, std::strcmp("Good", value) == 0); }
    void flag(const char *key, bool v) { number(key, v); }
    void setSerial(OSSymbol *) { number("serial", 1); }
    void setPSProperty(const OSSymbol *k, OSDictionary *d) {
        auto it = dict.find(k->key);
        if (it == dict.end() || it->second != d->entries)
            dirty = true;
        dict[k->key] = d->entries;
    }
    void updateStatus() {
        ++updates;
        if (dirty) {
            ++notifications;
            dirty = false;
        }
    }
    void registerService() { ++registered; }
    bool ucsiExplicitlyDisconnected() {
        ops.push_back(1);
        return usbDown;
    }
    void syncChargeLimit() { ops.push_back(2); }
    void stepChargeThermal(bool v) {
        ops.push_back(v ? 3 : 4);
        chargeThermal.active = v;
    }
    void updateChargeThermalTimer(bool v) { ops.push_back(v ? 5 : 6); }
    void recordRaw() {
        ops.push_back(7);
        ops.push_back(bm.value[BmUsbVoltage]);
    }
    int refreshIntervalMs() {
        ops.push_back(8);
        return 10000;
    }
#define SETTER(name)                                                                                            \
    void name(int64_t v) { number(#name, v); }
    SETTER(setBatteryInstalled)
    SETTER(setExternalConnected) SETTER(setExternalChargeCapable) SETTER(setIsCharging) SETTER(setAtWarnLevel)
        SETTER(setAtCriticalLevel) SETTER(setCurrentCapacity) SETTER(setMaxCapacity) SETTER(setVoltage)
            SETTER(setAmperage) SETTER(setCycleCount) SETTER(setTimeRemaining) SETTER(setAdapterInfo)
#undef SETTER
};
