// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "ShengInteraction.h"
#include <cassert>
#include <initializer_list>
#include <cstdio>

using namespace sheng_interaction;

static const uint32_t table[] = {595200, 1017600, 1497600, 1920000, 2054400, 2188800,
                                  2323200, 2515200, 2707200, 2803200, 2956800};
static uint32_t random32() {
    static uint32_t x = 0x5ae1027bu;
    x = x * 1664525u + 1013904223u;
    return x;
}

int main() {
    for (uint64_t dt : {8*ms, 16*ms, 32*ms}) {
        State state{};
        Inputs slide{dt, 870, 180, 621, 352, 79500, true, true, true, true};
        Decision d{};
        for (uint64_t t = 0; t < 192*ms; t += dt) {
            d = state.update(slide);
            assert(d.sustained == (t + dt >= 192*ms));
            assert(!d.trimTail);
        }
        assert(d.percent(0, 20) == 60 && d.percent(1, 621) == 90 && d.percent(2, 352) == 86);
        slide.hotMC = 82000;
        d = state.update(slide);
        assert(d.warm && d.percent(2, 350) == 78 && d.percent(1, 600) == 82);
        assert(d.percent(2, 700) == 0 && d.percent(1, 999) == 0);
        slide.hotMC = 76000;
        assert(state.update(slide).warm);
        slide.hotMC = 75999;
        assert(!state.update(slide).warm);
        slide.hid = false;
        for (int i=0; i<40; ++i) assert(state.update(slide).sustained);
        slide.hid = true;
        assert(!state.update(slide).sustained);  // fresh gesture
        slide.hid = false;
        slide.prime = slide.gold = slide.little = 50;
        slide.framing = false;
        slide.gpu = 0;
        for (uint64_t t=0; t<240*ms; t += dt) {
            d=state.update(slide);
            assert(d.trimTail == (t+dt>=208*ms));
            assert(!d.sustained);
        }
        assert(lightIdle(d, true, false, 30, 120, 2));
        assert(!lightIdle(d, false, false, 30, 120, 2));
        assert(!lightIdle(d, true, true, 30, 120, 2));
        assert(!lightIdle(d, true, false, 250, 350, 2));
        assert(!lightIdle(d, true, false, 245, 400, 2));
        assert(!lightIdle(d, true, false, 120, 300, 50));
        assert(idleHold(64*ms, true, 32*ms) == 32*ms);
        assert(idleHold(64*ms, false, 32*ms) == 64*ms);
        assert(idleHold(64*ms, true, 120*ms) == 64*ms);
        slide.boost = false;
        d = state.update(slide);
        assert(d.idle && !d.trimTail);
        slide.boost = true;
        slide.hid = true;
        d = state.update(slide);
        assert(!d.trimTail && !d.idle);
        slide.hid = false;
        slide.gold = 500;
        for (int i=0; i<80; ++i) assert(!state.update(slide).trimTail);
        slide.framing = true;
        slide.gpu = 930;
        for (int i=0; i<40; ++i) d=state.update(slide);
        assert(d.sustained);
        slide.eligible = false;
        assert(!state.update(slide).sustained);
        slide.eligible = true;
        assert(!state.update(slide).sustained);
        slide.elapsed = 81*ms;
        assert(!state.update(slide).sustained && !state.active);
        slide.elapsed = dt;
        slide.hotMC = -1;
        for (int i=0; i<40; ++i) {
            d=state.update(slide);
            assert(!d.trimTail && !d.sustained && !state.active);
        }
    }

    for (unsigned old = 1; old<=8; ++old) for (unsigned level=0; level<=9; ++level) {
        unsigned current = old;
        bool changed = syncLevel(level, 8, current);
        unsigned expected = (level && level <= 8) ? level : old;
        assert(current == expected && changed == (expected != old));
        assert(!syncLevel(level, 8, current));
    }

    State state{};
    unsigned checks=0, opportunities=0;
    for (int i=0; i<200000; ++i) {
        Inputs v{(8ull<<(random32()%3))*ms, random32()%1100, random32()%1001, random32()%1001,
                 random32()%1001, (int)(random32()%65000)+36000, random32()%24!=0, random32()%15==0,
                 random32()%4!=0, random32()%5!=0};
        if (i%100<50) { v.gpu=916; v.framing=true; v.eligible=true; v.hid=true; }
        Decision d = state.update(v);
        if (d.sustained) ++opportunities;
        assert(!d.sustained || (v.eligible && v.framing && v.gpu>=400 && v.gpu<=1000));
        assert(!d.trimTail || (v.eligible && !v.framing && !v.hid && v.boost && v.gpu<=80));
        assert(!d.idle || (v.eligible && !v.hid && !v.framing && !d.sustained));
        assert(state.activity <= 320*ms && state.grace <= 144*ms);
        unsigned busy[]={v.little,v.gold,v.prime};
        for (unsigned cluster=0; cluster<3; ++cluster) {
            unsigned last = 1 + random32()%10;
            unsigned demand = random32()%(last+1);
            unsigned vote = demand + random32()%(last+1-demand);
            unsigned pct = d.percent(cluster, busy[cluster]);
            unsigned result=relax(vote, demand, pct, table, last);
            assert(result<=vote && result>=demand);
            if (!v.eligible || !d.sustained || busy[cluster]>=700) assert(result==vote);
            if (result<vote) assert(table[result]*100>=table[last]*pct);
            ++checks;
        }
    }
    assert(opportunities>10000);
    std::printf("PASS %u demand invariants, %u eligible windows, 80 OPP pairs, 8/16/32 ms timing\n",checks,opportunities);
}
