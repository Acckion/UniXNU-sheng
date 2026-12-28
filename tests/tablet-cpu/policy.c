/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define PSET_AMP_P 2
#define BASEPRI_RTQUEUES 96
#define PROCESSOR_SET_NULL NULL
#define os_atomic_load(x, order) (*(x))
struct pset { unsigned pset_type; uint64_t recommended_bitmask; };
typedef struct pset *processor_set_t;
struct thread { int sched_pri; };
typedef struct thread *thread_t;
static int sheng_edge_prime_cpu = 7;
static bool sheng_edge_gpu_render_boost = true, active = true;
extern uint32_t sheng_gpu_busy_pm __attribute__((weak_import));
static bool sheng_sched_has_active_gpu_render(void) { return active; }
static struct { uint64_t timebase_frequency_hz; } gPEClockFrequencyInfo;
static uint32_t override;
static bool PE_parse_boot_argn(const char *arg, uint32_t *p, size_t n) {
    assert(strcmp(arg,"timebase-hz")==0 && n == sizeof(*p));
    if (override == UINT32_MAX) return false;
    *p = override; return true;
}
#define __probable(x) (x)
#include "production.inc"

static void test_prime(void) {
    struct pset p = { PSET_AMP_P, 0xf8 };
    struct thread t = { 50 };
    assert(!sheng_prime_reserved_for_render(NULL, &t, 0));
    for (unsigned i=0; i<=1000; ++i) {
        sheng_gpu_busy_pm = i;
        for (unsigned role=0; role<5; ++role)
            assert(sheng_prime_reserved_for_render(&p,&t,role) == (role<3 && i>=250));
    }
    active=false; assert(!sheng_prime_reserved_for_render(&p,&t,1)); active=true;
    sheng_edge_gpu_render_boost=false; assert(!sheng_prime_reserved_for_render(&p,&t,2));
    sheng_edge_gpu_render_boost=true;
    t.sched_pri=96; assert(!sheng_prime_reserved_for_render(&p,&t,0));
    t.sched_pri=95; assert(sheng_prime_reserved_for_render(&p,&t,0));
    p.recommended_bitmask=0x80; assert(!sheng_prime_reserved_for_render(&p,&t,1));
    p.recommended_bitmask=0x88; assert(sheng_prime_reserved_for_render(&p,&t,1));
    p.pset_type=1; assert(!sheng_prime_reserved_for_render(&p,&t,1)); p.pset_type=2;
    sheng_edge_prime_cpu=-1; assert(!sheng_prime_reserved_for_render(&p,&t,1));
    sheng_edge_prime_cpu=64; assert(!sheng_prime_reserved_for_render(&p,&t,1));
}

static void test_clock(uint32_t physical, uint32_t target, uint64_t num, uint64_t den) {
    gPEClockFrequencyInfo.timebase_frequency_hz = physical;
    ml_timebase_scale_num=ml_timebase_scale_den=1;
    ml_timebase_scale_den_shift=0;
    ml_timebase_scale_num_inverse=0;
    override=target;
    native_virtual_timebase();
    assert(gPEClockFrequencyInfo.timebase_frequency_hz == physical*num/den);
    assert(timebase_scaled() == (num != den));
    assert(ml_timebase_scale_num == num && ml_timebase_scale_den == den);
    uint64_t seed=71;
    for(unsigned i=0;i<100000;i++) {
        seed=seed*6364136223846793005ULL+1;
        uint64_t raw=i<8 ? i : seed>>4;
        uint32_t wait=i<8 ? i : i==8 ? UINT32_MAX : (uint32_t)seed;
        assert(timebase_from_counter(raw) == ((__uint128_t)raw*num)/den);
        uint64_t delta=timebase_decrementer_to_counter(wait);
        assert(delta == ((uint64_t)wait*den + num-1)/num);
        assert(timebase_from_counter(delta) >= wait);
        if (delta) assert(timebase_from_counter(delta-1)<wait);
    }
}

int main(void) {
    test_prime();
    test_clock(19200000,UINT32_MAX,5,4);
    test_clock(19200000,24000000,5,4);
    test_clock(19200000,0,1,1);
    test_clock(24000000,24000000,1,1);
    test_clock(19200000,16000000,5,6);
    test_clock(19200000,123456789,1,1);
    puts("PASS: Prime core reservation and 600000 counter/deadline pairs");
    return 0;
}
