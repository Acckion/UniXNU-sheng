// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "ShengUiPolicy.h"
#include "CpuFreqSnapshot.h"
#include <atomic>
#include <cassert>
#include <cstdio>
#include <thread>

using namespace sheng_ui;
constexpr uint64_t ms = 1000000ull;
static const Conditions normal{true, true, true, false, 56000, 41200, 0, 250};

static void checkPublication() {
    Publication pub{};
    Counters c{};
    assert(!pub.read(c));
    assert(c.v[Profile] == kMode && !c.v[Valid]);
    pub.sequence = 0xffffffffu;
    assert(!pub.read(c));
    pub.sequence = 0xfffffffeu;
    c.v[Valid] = 1;
    pub.publish(c);
    assert(!pub.sequence && pub.read(c));
    std::atomic<bool> ready{false}, go{false}, done{false};
    std::thread writer([&]() {
        ready.store(true);
        while (!go.load()) std::this_thread::yield();
        Counters v{};
        v.v[Valid] = 1;
        v.v[Profile] = kMode;
        for (uint32_t i = 1; i <= 150000; ++i) {
            for (unsigned k = Windows; k < Count; ++k) v.v[k] = i;
            pub.publish(v);
        }
        done.store(true);
    });
    while (!ready.load()) std::this_thread::yield();
    go.store(true);
    uint32_t last = 0;
    do {
        const bool ok = pub.read(c);
        assert(c.v[Profile] == kMode);
        if (ok) {
            assert(c.v[Valid] == 1 && last <= c.v[Windows]);
            last = c.v[Windows];
        } else {
            assert(c.v[Valid] == 0);
        }
        for (unsigned k = Windows; k < Count; ++k) assert(c.v[k] == (ok ? last : 0u));
    } while (!done.load());
    writer.join();
    assert(pub.read(c) && c.v[Windows] == 150000);
}

int main() {
    uint64_t combinations = 0;
    for (unsigned mask = 0; mask < 1024; ++mask) {
        auto s = normal;
        s.automatic = !(mask & 1);
        s.lit = !(mask & 2);
        s.fresh = !(mask & 4);
        s.blocked = !!(mask & 8);
        if (mask & 16) s.pressure = 1;
        if (mask & 32) s.hotMC = 84000;
        if (mask & 64) s.memoryMC = 80000;
        if (mask & 128) s.hotMC = -2147483647;
        if (mask & 256) s.memoryMC = 0;
        if (mask & 512) s.pressure = 4;
        assert(allowed(s) == !mask);
        for (unsigned flags = 0; flags < 128; ++flags) {
            MemoryState memory{};
            bool a = memory.possible(s, !(flags & 1), !(flags & 2), flags & 4, flags & 8,
                                     flags & 16, !(flags & 32), flags & 64);
            assert(a == (!mask && !flags));
            ++combinations;
        }
        for (unsigned busy = 0; busy <= 1000; ++busy) {
            for (unsigned flags = 0; flags < 16; ++flags) {
                const bool a = gold(s, !(flags & 1), flags & 2, busy,
                                    (flags & 4) ? 15 : 9, (flags & 8) ? 15 : 10, 15);
                assert(a == (!mask && !flags && busy >= 600 && busy < 700));
                ++combinations;
            }
        }
    }
    for (unsigned gpu = 0; gpu <= 1000; ++gpu) {
        auto s = normal;
        s.gpuBusy = gpu;
        assert(gold(s, true, false, 650, 9, 10, 15) == (gpu && gpu < 500));
    }
    MemoryState memory{};
    memory.requested(true, false);
    assert(memory.temporary && !memory.disabled && memory.cooldownNs == 250*ms);
    memory.tick(249*ms);
    assert(!memory.possible(normal,true,true,false,0,0,2,false));
    assert(memory.hold(960*ms,0,1,normal,false) == 32*ms);
    assert(memory.hold(10*ms,0,1,normal,false) == 10*ms);
    auto hot = normal;
    hot.hotMC = 84000;
    assert(memory.hold(960*ms,0,1,hot,false) == 0);
    memory.tick(ms);
    assert(memory.possible(normal,true,true,false,0,0,2,false));
    assert(memory.hold(960*ms,1,1,normal,false) == 960*ms && !memory.temporary);
    memory.requested(false, true);
    assert(memory.disabled && memory.temporary);
    memory.tick(800*ms);
    assert(memory.hold(960*ms,0,0,normal,true) == 32*ms);
    assert(memory.hold(960*ms,0,1,normal,false) == 32*ms);
    assert(memory.hold(960*ms,0,0,normal,false) == 960*ms && !memory.temporary);
    assert(!memory.possible(normal,true,true,false,0,0,2,false));
    memory.requested(false, false);
    assert(!memory.temporary && memory.disabled);
    uint8_t streak = 0;
    uint64_t holdNs = 0;
    for (unsigned bright = 0; bright < 2; ++bright) {
        for (unsigned render = 0; render < 2; ++render) {
            assert(sheng_mem_bcm_want_tier_ex(&streak,bright,1,render,0,0,0,&holdNs) == 2u);
            assert(sheng_mem_bcm_want_tier_ex(&streak,bright,0,render,0,0,0,&holdNs) == 0u);
        }
    }
    checkPublication();
    std::printf("profile=%u predicate_combinations=%llu snapshot_writes=150000\n",
                unsigned(kMode), static_cast<unsigned long long>(combinations));
}
