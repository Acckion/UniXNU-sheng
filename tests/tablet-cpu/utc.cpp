/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include "ShengUtcAnchor.h"
#include <cassert>
#include <cstdio>
int main() {
    const uint64_t day=86400, floor=1750000000;
    ShengUtcAnchor time = {};
    uint64_t utc=0;
    assert(!time.read(0,&utc) && !time.initial(0,floor) && !time.initial(floor,floor-1));
    assert(!time.initial(floor,floor+3*day+1));
    assert(time.initial(floor,floor+day));
    assert(!time.initial(floor,floor+day+2));
    assert(!time.read(9,nullptr) && time.read(9,&utc) && utc==floor+day+9);
    time.update(floor+2*day,10);
    assert(!time.read(9,&utc) && time.read(20,&utc) && utc==floor+2*day+10);
    time.update(0,11);
    time.update(UINT64_MAX,12);
    assert(time.read(20,&utc) && utc==floor+2*day+10);
    time.update(floor,21);
    assert(time.read(30,&utc) && utc==floor+9);
    time.update(UINT32_MAX,40);
    assert(!time.read(41,&utc));
    puts("PASS: boot hint, continuous time, correction and invalid clock inputs");
}
