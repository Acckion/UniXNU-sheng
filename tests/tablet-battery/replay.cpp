// SPDX-License-Identifier: BSD-2-Clause-Patent
void set(ShengBattmgr &b, int key, int val) {
    b.valid |= 1ull << key;
    b.value[key] = val;
}
ShengBattmgr data(int mv = 5111, int port = 1) {
    ShengBattmgr b{};
    sheng_battmgr_init(&b);
    set(b, BmPresent, 1);
    set(b, BmStatus, 1);
    set(b, BmCapacity, 5600);
    set(b, BmCurrent, -700000);
    set(b, BmVoltage, 3800000);
    set(b, BmTemperature, 2680);
    set(b, BmCharge, 4000000);
    set(b, BmFull, 8200000);
    set(b, BmDesign, 8500000);
    set(b, BmCycles, 12);
    set(b, BmUsbOnline, 1);
    set(b, BmUsbType, port);
    set(b, BmUsbAdapter, port);
    set(b, BmRealType, port);
    set(b, BmUsbVoltage, mv * 1000);
    set(b, BmUsbMax, 1000000);
    set(b, BmUsbCurrent, 970000);
    set(b, BmTimeToEmpty, 6000);
    set(b, BmTimeToFull, 3600);
    set(b, BmHealth, 1);
    set(b, BmSoh, 96);
    return b;
}
ShengBatterySnapshot snap(const ShengBattmgr &b) {
    ShengBatterySnapshot s{};
    sheng_battmgr_snapshot(&b, &s);
    return s;
}
struct Pair {
    Original a;
    Candidate c;
    Pair() { c.option(UINT32_MAX); }
    void tick(uint64_t time, ShengBattmgr b, bool hold = false, bool down = false) {
        now = time;
        a.bm = c.bm = b;
        a.usbDown = c.usbDown = down;
        ac.clear();
        a.publish();
        std::vector<int> ac0 = ac, stats(native_battery_stats, native_battery_stats + 16);
        int acPrev = sheng_battery_ac_connected;
        ac.clear();
        c.publish();
        CHECK(ac == ac0);
        CHECK(acPrev == sheng_battery_ac_connected);
        CHECK(std::equal(stats.begin(), stats.end(), native_battery_stats));
        CHECK(a.ops == c.ops);
        CHECK(a.debounceTimer.calls == c.debounceTimer.calls);
        CHECK(a.refreshTimer.calls == c.refreshTimer.calls);
        CHECK(a.registered == c.registered && a.registered <= 1);
        CHECK(a.updates == c.updates);
        CHECK(a.values == c.values);
        CHECK(a.acDebounce.effective == c.acDebounce.effective &&
              a.acDebounce.confirms == c.acDebounce.confirms &&
              a.acDebounce.drop_pending == c.acDebounce.drop_pending);
        auto original = a.dict, candidate = c.dict;
        if (hold) {
            const int64_t v = original.at("adapter").at("mv"), h = candidate.at("adapter").at("mv");
            CHECK(std::abs(v - h) <= 15 && v != h && !c.acDebounce.drop_pending);
            original["adapter"]["mv"] = h;
        }
        if (original != candidate)
            std::fprintf(stderr, "time=%llu mv=%d\n", (unsigned long long)now, b.value[BmUsbVoltage]);
        CHECK(original == candidate);
        CHECK(std::memcmp(&a.bm, &c.bm, sizeof b) == 0);
    }
};
void edges() {
    for (auto t : {0u, 1u, 29999u, 30000u, 30001u}) {
        Pair p;
        p.tick(0, data());
        CHECK(p.c.registered == 1 && p.c.notifications == 1);
        p.tick(t, data(5126), t < 30000);
        CHECK(p.c.notifications == (t < 30000 ? 1 : 2));
    }
    Pair p;
    auto invalid = data();
    invalid.valid &= ~(1ull << BmCapacity);
    p.tick(0, invalid);
    CHECK(!p.c.registered && !p.c.updates && !p.c.notifications);
    p.tick(1, data(5126));
    CHECK(p.c.registered == 1 && p.c.notifications == 1);
    p.tick(2, data(), true);
    CHECK(p.c.notifications == 1);
    p.tick(3, data(5110));
    CHECK(p.c.notifications == 2);
    p.tick(4, data(5125), true);
    p.tick(5, data(5126));
    p.tick(1, data(5111)); // clock rollback
    p.tick(UINT64_MAX - 30000, data(5126));
    p.tick(UINT64_MAX - 1, data(5111), true);
    p.tick(UINT64_MAX, data(5111));
    p.tick(0, data(5126));
    Pair exact;
    exact.tick(0, data());
    exact.tick(30000, data());
    CHECK(exact.c.notifications == 1 && exact.c.updates == 2);
    for (uint32_t val : {0u, 2u, 17u}) {
        Pair raw;
        raw.c.option(val);
        raw.tick(0, data());
        raw.tick(1, data(5126));
        CHECK(raw.c.notifications == raw.a.notifications && raw.c.notifications == 2);
    }
    Pair drift;
    drift.tick(0, data());
    for (int i = 1; i <= 32; i++)
        drift.tick(i, data(5111 + i), i % 16 != 0);
    CHECK(drift.c.notifications == 3);
    Pair f;
    for (int i = 0; i < 30; ++i)
        f.tick(i * 2070, data((i & 1) ? 5126 : 5111), i != 15 && ((i < 15 && (i & 1)) || (i > 15 && !(i & 1))));
    CHECK(f.a.notifications == 30 && f.c.notifications == 2 && f.c.updates == 30);
    std::printf("PASS 30 synthetic samples every 2070 ms, notifications %d -> %d, updateStatus %d -> %d\n",
                f.a.notifications, f.c.notifications, f.a.updates, f.c.updates);
}
void power() {
    for (int mode = 0; mode < 7; ++mode) {
        Pair p;
        p.tick(0, data());
        p.tick(1, data(5126), true);
        switch (mode) {
        case 0:
            native_legacy_panel_off = 1;
            p.tick(2, data(5126));
            native_legacy_panel_off = 0;
            break;
        case 1:
            sheng_system_sleeping = 1;
            p.tick(2, data(5126));
            sheng_system_sleeping = 0;
            break;
        case 2:
            p.c.systemSleeping = true;
            p.tick(2, data(5126));
            p.c.systemSleeping = false;
            break;
        case 3:
            sheng_display_standby_notify(true);
            sheng_display_standby_notify(false);
            break;
        case 4:
            sheng_display_standby_sleep_quiesce();
            sheng_display_standby_wake_async();
            break;
        case 5:
            p.c.channelLost();
            break;
        case 6:
            sheng_display_standby_wake_async();
            break;
        }
        p.tick(3, data(5125));
        p.tick(4, data(5111), true);
    }
    sheng_battery_panel_epoch = UINT32_MAX;
    Pair p;
    p.tick(0, data());
    sheng_display_standby_notify(true);
    CHECK(sheng_battery_panel_epoch == 0);
    p.tick(5, data(5126));
    auto off = data();
    set(off, BmStatus, 2);
    set(off, BmUsbOnline, 0);
    set(off, BmCapacity, 100);
    p.tick(10, off);
    CHECK(p.c.acDebounce.drop_pending && p.c.values.at("setAtCriticalLevel") == 0);
    p.tick(500, data());
    CHECK(!p.c.acDebounce.drop_pending);
    p.tick(501, off);
    p.tick(1001, off);
    p.tick(1501, off);
    CHECK(p.c.values.at("setAtCriticalLevel") == 1 && p.c.values.at("setAtWarnLevel") == 1);
    p.tick(1600, data());
    CHECK(p.c.values.at("setAtCriticalLevel") == 0);
    p.tick(1700, off, false, true);
    CHECK(!p.c.acDebounce.drop_pending && p.c.values.at("setAtCriticalLevel") == 1);
    set(off, BmCapacity, 1000);
    p.tick(1800, off);
    CHECK(p.c.values.at("setAtCriticalLevel") == 0 && p.c.values.at("setAtWarnLevel") == 1);
    set(off, BmCapacity, 1100);
    p.tick(1900, off);
    CHECK(p.c.values.at("setAtWarnLevel") == 0);
    std::puts("PASS display off/on, system sleep/wake, missed cycle, epoch wrap, channel loss, AC debounce, USB "
              "disconnect, alerts");
}
void bounds() {
    for (int port = -1; port <= 10; ++port) {
        Pair p;
        p.tick(0, data(5111, port));
        p.tick(1, data(5126, port), port >= 1 && port <= 3);
    }
    for (int f : {BmUsbAdapter, BmRealType}) {
        for (int port : {0, 2, 3, 4, 5, 6, 7, 8, 9, INT_MIN, INT_MAX}) {
            Pair p;
            auto a = data(), b = data(5126);
            set(a, f, port);
            set(b, f, port);
            p.tick(0, a);
            p.tick(1, b);
        }
    }
    for (int key : {BmStatus, BmUsbOnline, BmUsbType, BmUsbVoltage, BmTemperature, BmVoltage, BmCurrent}) {
        auto b = data(5126);
        b.valid &= ~(1ull << key);
        b.charge_known = (1ull << BmStatus) | (1ull << BmUsbOnline);
        Pair p;
        p.tick(0, data());
        p.tick(1, b);
        CHECK(!p.c.notice.valid);
        p.tick(2, data(5125));
    }
    for (auto [mv, cur, hold] : std::vector<std::tuple<int, int, bool>>{{4399, 4400, false},
                                                                        {4400, 4399, false},
                                                                        {4400, 4415, true},
                                                                        {4400, 4416, false},
                                                                        {5600, 5585, true},
                                                                        {5600, 5584, false},
                                                                        {5601, 5600, false},
                                                                        {5600, 5601, false},
                                                                        {5111, 5096, true},
                                                                        {5111, 5095, false},
                                                                        {5111, 5126, true},
                                                                        {5111, 5127, false},
                                                                        {5000, 9000, false},
                                                                        {9000, 9001, false},
                                                                        {12001, 12002, false},
                                                                        {20000, 20001, false},
                                                                        {0, 1, false}}) {
        Pair p;
        p.tick(0, data(mv));
        p.tick(1, data(cur), hold);
    }
    for (int mv : {INT_MIN, -1, 0, 4399, 5601, INT_MAX}) {
        auto b = data();
        auto s = snap(b);
        s.adapter_mv = mv;
        TabletBatteryNotice gate;
        CHECK(gate.adapterMv(b, s, true, 0, 1) == mv && !gate.valid);
    }
    for (int temp : {INT_MIN, -4001, -4000, -3999, 8999, 9000, 9001, INT_MAX}) {
        Pair p;
        auto a = data(), b = data(5126);
        set(a, BmTemperature, temp);
        set(b, BmTemperature, temp);
        p.tick(0, a);
        p.tick(1, b, temp >= -4000 && temp <= 9000);
    }
    for (int level : {-1, 0, 1, 99, 100, 101, INT_MIN, INT_MAX}) {
        auto b = data();
        auto s = snap(b);
        s.percent = level;
        TabletBatteryNotice gate;
        CHECK(gate.adapterMv(b, s, true, 0, 1) == s.adapter_mv);
        CHECK(gate.valid == (level >= 0 && level <= 100));
    }
    std::puts("PASS thresholds, integer extrema, thermal and time limits, legacy-only filter, PD/PPS, unknown "
              "and contradictory ports");
}
void fields() {
    auto b = data();
    auto start = snap(b);
    CHECK(TabletBatteryNotice::knownPort(b, start));
    int count = 0;
#define FIELD(name)                                                                                             \
    do {                                                                                                        \
        TabletBatteryNotice notice;                                                                             \
        CHECK(notice.adapterMv(b, start, true, 1, 0) == 5111);                                                  \
        auto altered = start;                                                                                   \
        altered.adapter_mv = 5126;                                                                              \
        altered.name ^= 1;                                                                                      \
        CHECK(!notice.sameExceptAdapterMv(altered));                                                            \
        CHECK(notice.adapterMv(b, altered, true, 1, 1) == 5126);                                                \
        ++count;                                                                                                \
    } while (0)
    FIELD(present);
    FIELD(external);
    FIELD(charging);
    FIELD(charge_inhibited);
    FIELD(fully_charged);
    FIELD(warn);
    FIELD(critical);
    FIELD(percent);
    FIELD(charge_known);
    FIELD(external_known);
    FIELD(status_known);
    FIELD(voltage_mv);
    FIELD(current_ma);
    FIELD(temperature);
    FIELD(temperature_valid);
    FIELD(raw_mah);
    FIELD(full_mah);
    FIELD(design_mah);
    FIELD(cycles);
    FIELD(time_to_empty_min);
    FIELD(time_to_full_min);
    FIELD(adapter_family);
    FIELD(adapter_ma);
    FIELD(adapter_watts);
    FIELD(health);
    FIELD(health_valid);
    FIELD(soh);
    FIELD(max_capacity_percent);
    FIELD(health_good);
#undef FIELD
    CHECK(sizeof(start) == sizeof(uint32_t) * (count + 1));
    for (auto [key, val] : std::vector<std::pair<int, int>>{{BmPresent, 0},
                                                            {BmCapacity, 5700},
                                                            {BmStatus, 3},
                                                            {BmStatus, 4},
                                                            {BmTemperature, 2681},
                                                            {BmTemperature, 4500},
                                                            {BmCurrent, -701000},
                                                            {BmCurrent, 60000},
                                                            {BmVoltage, 3801000},
                                                            {BmTimeToFull, 3540},
                                                            {BmTimeToEmpty, 6060},
                                                            {BmCycles, 13},
                                                            {BmCharge, 4001000},
                                                            {BmFull, 8210000},
                                                            {BmDesign, 8501000},
                                                            {BmUsbMax, 500000},
                                                            {BmHealth, 7},
                                                            {BmSoh, 79}}) {
        Pair p;
        auto m = data(5126);
        set(m, key, val);
        p.tick(0, data());
        p.tick(1, m);
        CHECK(p.c.notifications == 2 && p.c.notifications == p.a.notifications);
    }
    Pair inhibit;
    auto m = data(5126);
    m.charge_limit_pct = 55;
    m.charge_suspended_by_us = 1;
    set(m, BmCurrent, -100000);
    inhibit.tick(0, data());
    inhibit.tick(1, m);
    CHECK(inhibit.c.values.at("setExternalChargeCapable") == 0);
    CHECK(inhibit.c.dict.at("ChargerData").at("NotChargingReason") == 0x400000);
    std::printf("PASS all %d non-adapter-mV snapshot fields bypass filtering individually, charging, health and "
                "thermal transitions\n",
                count);
}
int main() {
    edges();
    power();
    bounds();
    fields();
    std::printf("PASS %d replay assertions\n", checks);
}
