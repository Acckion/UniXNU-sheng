// SPDX-License-Identifier: BSD-2-Clause-Patent
// Real worker loop. Time is measured in microseconds by the fake clock.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <utility>
#include <vector>
#include "ShengKeyPath.h"

#if SHENG_TABLET_KEY_PATH
extern "C" bool sheng_buttons_sleep_ready(void);
#endif

using event_t = volatile uint32_t *;
using wait_result_t = int;
constexpr int THREAD_UNINT = 0, THREAD_AWAKENED = 1;
constexpr auto THREAD_CONTINUE_NULL = nullptr;
constexpr uint64_t NSEC_PER_MSEC = 1000000;
constexpr uint32_t kReportPower = 2;
static volatile uint32_t gEvents;
static volatile int32_t native_buttons_stats[10];
static int gSwallowPower;
#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
static int gWakeUserActive;
struct IOPMrootDomain {void requestUserActive(IOPMrootDomain *, const char *) {}};
struct IOService {static IOPMrootDomain *getPMRootDomain() {return nullptr;}};
#endif
static void (*volatile gSink)(void *, uint32_t);
static void *volatile gSinkContext;
struct Event {uint64_t us; uint32_t mask; bool reliable = true;};
using Report = std::pair<uint64_t, uint32_t>;
static std::vector<Event> inputs;
static std::vector<Report> output;
static Event level;
static size_t nextInput;
static uint64_t now, alarmAt;
static bool waiting, injected;
static unsigned samples, alarms;
enum Mode {Normal, Race, Spurious, Detach, Replace, Swallow};
static Mode variant;
static const char *option;
static int ctx[2];
static void capture(void *p, uint32_t mask) {assert(p == ctx); output.emplace_back(now, mask);}
static void replacement(void *, uint32_t) {assert(false && "old release delivered to new endpoint");}
static int current_thread() {return 0;}
static void thread_set_thread_name(int, const char *) {}
static bool setup() {return true;}
static bool sheng_sleep_swallow(int *s, bool held) {if (!held) *s = 0; return false;}
static bool PE_parse_boot_arg_str(const char *key, char *val, int length) {
    assert(!strcmp(key, "sheng-tap-ms"));
    if (!option) return false;
    snprintf(val, length, "%s", option);
    return true;
}
static void nanoseconds_to_absolutetime(uint64_t n, uint64_t *o) {*o = n / 1000;}
static uint64_t mach_absolute_time() {return now;}
static uint32_t pressed(bool &ok) {samples++; ok = level.reliable; return level.mask;}
static void irq() {
    assert(nextInput < inputs.size());
    level = inputs[nextInput++];
    assert(level.us >= now);
    now = level.us;
    gEvents = gEvents + 1;
#if SHENG_TABLET_KEY_PATH
    assert(!sheng_buttons_sleep_ready()); // An IRQ invalidates the previous release.
#endif
    if (variant == Swallow && nextInput == 1) gSwallowPower = 1;
    waiting = false;
}
static void assert_wait(event_t e, int) {assert(e == &gEvents && !waiting); waiting = true; alarmAt = 0;}
static void assert_wait_deadline(event_t e, int k, uint64_t t) {
    assert_wait(e, k);
    assert(t > now);
    alarmAt = t;
    alarms++;
    if (variant == Race && !injected && nextInput < inputs.size() && inputs[nextInput].us < t) {
        injected = true;
        irq();
    }
}
static void clear_wait(int, int) {waiting = false; alarmAt = 0;}
struct End {};
static void thread_block(void *) {
    assert(waiting);
#if SHENG_TABLET_KEY_PATH
    if (alarmAt || level.mask || !level.reliable) assert(!sheng_buttons_sleep_ready());
#endif
    if (variant == Spurious && alarmAt && !injected && now + 1 < alarmAt) {
        waiting = false;
        injected = true;
        now++;
        return;
    }
    if (alarmAt && (nextInput == inputs.size() || alarmAt < inputs[nextInput].us)) {
        if (variant == Replace) {gSinkContext = ctx + 1; gSink = replacement;}
        if (variant == Detach) {gSinkContext = nullptr; gSink = nullptr;}
        now = alarmAt;
        alarmAt = 0;
        waiting = false;
        return;
    }
    if (nextInput < inputs.size()) {irq(); return;}
    assert(!alarmAt);
    throw End{};
}
#include "buttons.inc"
#if SHENG_TABLET_KEY_PATH
static bool canWake;
static unsigned notices;
extern "C" bool sheng_display_key_wake_eligible(void) {return canWake;}
extern "C" void sheng_request_key_activity(void) {
    assert(!output.empty() && !output.back().second);
    ++notices;
}
static ShengKeyHistory buttonHistory = {};
extern "C" void sheng_key_path_record(unsigned code) {
    buttonHistory.record(code, (unsigned)(mach_absolute_time()/1000));
}
#endif

static void run(const std::vector<Event> &events, const char *arg = "175", Mode mode = Normal) {
    inputs = events;
    option = arg;
    variant = mode;
    waiting = injected = false;
    alarmAt = alarms = samples = nextInput = 0;
    gEvents = 0;
    level = Event{0, 0};
    now = 0;
    gSink = capture;
    gSinkContext = ctx;
    gSwallowPower = 0;
    native_buttons_stats[2] = native_buttons_stats[3] = 0;
    output.clear();
    try {buttonsThread(nullptr, 0); assert(false);} catch (End &) {}
#ifdef CHECK_LEGACY
    static_assert(!SHENG_IPADOS27_BUTTONS, "K2 must be off outside iPadOS 27");
    return;
#endif
    assert(nextInput == inputs.size() && samples == inputs.size() + 1);
    assert(native_buttons_stats[3] == (int32_t)level.mask && native_buttons_stats[2] == (int)output.size());
#if SHENG_TABLET_KEY_PATH
    assert(sheng_buttons_sleep_ready() == (!level.mask && level.reliable && gSink && !gSwallowPower));
#endif
    if (mode == Swallow) {assert(output.empty() && !alarms); return;}
    if (mode == Replace || mode == Detach) {assert(output.size() == 1 && output[0].second == 2); return;}

    // Independent oracle looks ahead for the next physical edge or an unreliable read.
    std::vector<Report> expected;
    const bool enabled = arg && !strcmp(arg, "175");
    uint32_t last = 0;
    for (size_t i = 0; i < events.size(); ++i) {
        const auto e = events[i];
        if (e.mask == last) continue;
        uint64_t when = e.us;
        if (enabled && last == 2 && !e.mask && e.reliable) {
            auto start = i - 1;
            while (start && events[start - 1].mask == 2) start--;
            bool eligible = start == 0 || events[start - 1].mask == 0;
            for (auto j = start; j < i; ++j) eligible &= events[j].reliable;
            if (eligible) {
                when = std::max(e.us, events[start].us + 175000);
                for (auto j = i + 1; j < events.size() && events[j].us < when; ++j) {
                    if (events[j].mask || !events[j].reliable) {when = events[j].us; break;}
                }
            }
        }
        expected.emplace_back(when, e.mask);
        last = e.mask;
    }
    assert(output == expected);
}

int main() {
#if SHENG_TABLET_KEY_PATH
    static_assert(SHENG_IPADOS27_BUTTONS, "button target mismatch");
    unsigned tmp[34] = {};
    ShengKeyHistory history = {};
    assert(!history.copy(nullptr, 34) && !history.copy(tmp, 33));
    assert(!history.copy(tmp, 34));
    for (unsigned i = 0; i < 40; ++i) history.record(ShengKeyHidOK, 100 + i);
    assert(history.copy(tmp, 34) == 16 && tmp[0] == 40 && tmp[1] == 0);
    for (unsigned i = 0; i < 16; ++i)
        assert(tmp[2+2*i] == 124+i && tmp[3+2*i] == ShengKeyHidOK);
    history.busy = 1;
    history.record(ShengKeyUp, 999);
    assert(!history.copy(tmp, 34));
    history.busy = 0;
    assert(history.copy(tmp, 34) == 16 && tmp[1] == 1 && tmp[0] == 40);
    run({{1000, 2}, {41000, 0}});
    assert(buttonHistory.copy(tmp, 34) == 4);
    assert(tmp[3] == ShengKeyDown && tmp[5] == ShengKeySentDown);
    assert(tmp[7] == ShengKeyUp && tmp[9] == ShengKeySentUp);
    assert(tmp[2] == 1 && tmp[4] == 1 && tmp[6] == 41 && tmp[8] == 176);
    assert(!notices);
    canWake = true;
    run({{1000, 2}, {41000, 0}});
    assert(notices == 1 && output.size() == 2 && output[1] == Report(176000, 0));
    run({{1000, 2}, {259000, 0}});
    assert(notices == 2);
    run({{1000, 2}, {555000, 0}});
    run({{1000, 2}, {20000, 6}, {30000, 2}, {61000, 0}});
    run({{1000, 2}, {30000, 0, false}});
    run({{1000, 2}, {30000, 0}}, "0");
    assert(notices == 2);
    canWake = false;
    puts("PASS power-only edge timing, immediate down, K2 release and bounded history");
    puts("PASS platform sleep waits for K2 release, reliable idle and a current event");
    puts("PASS wake notice after physical release, suppress chords and unreliable edges");
#else
    static_assert(!SHENG_IPADOS27_BUTTONS, "key path not active on iPadOS 27");
#endif
#ifdef CHECK_LEGACY
    run({{1000, 2}, {41000, 0}}, "175");
    assert(output.size() == 2 && output[0] == Report(1000, 2));
#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
    assert(output[1] == Report(421000, 0));
    puts("PASS macOS retains the 420 ms hold");
#else
    assert(output[1] == Report(41000, 0) && !alarms);
    puts("PASS raw power tap despite 175 ms option");
#endif
    return 0;
#endif
    // Relative W1 and K1 press lengths only. Hold, then interval to the next press.
    const unsigned timing[][2] = {
        {100980,3988418},{110048,3360446},{164313,2880598},{199750,1564569},
        {125259,193057580},{68370,2720510},{156836,22232565},{144931,2023455},
        {424691,11281332},{250375,1383423},{357529,10614961},{159846,1000000},
        {131403,2665081},{101329,1527038},{62348,1239164},{329699,1294277},
        {344086,32558463},{105889,1434405},{123693,753311},{127395,782786},
        {133900,566028},{224073,1109098},{140511,0}
    };
    std::vector<Event> historical;
    uint64_t t = 1000;
    for (auto &entry : timing) {
        historical.push_back({t, 2});
        historical.push_back({t + entry[0], 0});
        t += entry[1];
    }
    for (auto arg : {(const char *)nullptr, "175", "0", "174", "176", "175x", "1000"}) {
        run(historical, arg);
        for (uint64_t held : {1000, 62000, 150000, 174999, 175000, 175001, 250000, 400000, 2800000, 8000000}) {
            run({{1000, 2}, {1000 + held, 0}}, arg);
            for (unsigned key : {4, 8, 12}) {
                run({{1000, 2}, {1000 + held, 0}, {1001 + held, key}, {1002 + held, 0}}, arg);
                run({{1000, 2}, {1000 + held, 2 | key}, {1001 + held, 2}, {1003 + held, 0}}, arg);
                run({{1000, key}, {1000 + held, 2 | key}, {1001 + held, 2}, {1003 + held, 0}}, arg);
                run({{1000, key}, {1000 + held, 2}, {1003 + held, 0}}, arg);
                run({{1000, 2 | key}, {1000 + held, key}, {1001 + held, 0}}, arg);
            }
        }
    }
    run({{100, 2}, {4000, 0}, {8000, 2}, {500000, 0}}, "175", Race);
    assert(injected);
    run({{100, 2}, {4000, 0}}, "175", Spurious);
    assert(injected && alarms == 2);
    for (auto mode : {Replace, Detach, Swallow}) run({{100, 2}, {4000, 0}}, "175", mode);
    run({{100, 2, false}, {200, 0}}); assert(!alarms);
    run({{100, 2}, {200, 0, false}}); assert(!alarms);
    run({{100, 2}, {200, 2, false}, {300, 0}}); assert(!alarms);
    run({{100, 2}, {200, 0}, {300, 0, false}});
    std::mt19937 rng(1042);
    for (int j = 0; j < 25000; ++j) {
        std::vector<Event> v;
        t = 1;
        for (int i = 0; i < 40; ++i) {
            t += 1 + rng() % 240000;
            unsigned mask = (rng() % 3 == 0) ? unsigned((rng() % 8) * 2) : unsigned(rng() % 2) * 2;
            v.push_back({t, mask, rng() % 41 != 0});
        }
        v.push_back({t + 1, 0});
        run(v);
        run(v, nullptr);
    }
    puts("PASS button worker: 23 relative samples, long presses, chords, races and 25000 random traces per mode");
}
