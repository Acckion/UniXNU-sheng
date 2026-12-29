// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <cassert>
#include "ShengGpuTiming.h"

int main() {
    using namespace sheng_time;
    uint32_t c[NCounts] = {};
    uint64_t s[NSums] = {}, previous = 0;
    static_assert(NCounts == 22 && NSums == 6);
    issue(c, s, previous, true, 10000, 0, 8, 1);
    issue(c, s, previous, false, 11000, 3, 5, 2);
    issue(c, s, previous, true, 32500, 0, 8, 2);
    issue(c, s, previous, true, 232500, 0, 8, 1);
    assert(c[Ws] == 3 && c[TopLevel] == 3 && c[LowRole] == 1);
    assert(c[WsQueued] == 1 && c[MoreThanOne] == 2);
    assert(c[Intervals] == 1 && c[Gap16] == 1 && !c[Gap33] && s[GapUs] == 22500);

    // 40 ms submit to retire, 17 ms since previous retire, 12 ms on CP.
    complete(c,s,true,0,1000,41000,24000,31,5000,235400,1,64);
    assert(c[Timed] == 1 && c[Cp] == 1 && c[WsCp] == 1 && c[WsTimed] == 1);
    assert(s[TotalUs] == 40000 && s[SoftUs] == 17000 && s[CpUs] == 12000);
    assert(c[Total33] == 1 && c[Soft16] == 1 && !c[Soft33] && c[Cp8] == 1 && !c[Cp16]);
    complete(c,s,true,1,1000,41000,0,31,1,101,1,1);
    assert(c[Replayed] == 1 && c[Timed] == 1);
    complete(c,s,false,0,1000,17000,0,31,1,101,1,65);
    complete(c,s,false,0,1000,17000,0,31,200,101,1,1);
    complete(c,s,false,0,1000,17000,0,31,1,1+19200000ull*60,1,1);
    complete(c,s,false,0,1000,17000,0,15,1,101,1,1);
    complete(c,s,false,0,1000,17000,0,31,0,101,1,1);
    assert(c[Ambiguous] == 5 && c[Timed] == 6 && c[Soft16] == 1 && c[Total16] == 1);
    assert(c[Cp] == 1 && s[WsTotalUs] == 40000 && s[WsCpUs] == 12000);
    complete(c,s,false,0,5000,1000,0,31,1,101,1,1);
    complete(c,s,false,0,1000,5000,6000,31,1,101,1,1);
    assert(c[Timed] == 6);
    complete(c,s,false,0,1000,41000,0,31,20,20+19200*34,0xfffffffeu,2);
    assert(c[Cp33] == 1 && c[Timed] == 7 && c[Cp] == 2 && c[WsCp] == 1);
    c[Timed] = UINT32_MAX;
    complete(c,s,false,0,1000,41000,0,31,20,20+19200*34,0xfffffffeu,62);
    assert(!c[Timed] && c[Ambiguous] == 6);
}
