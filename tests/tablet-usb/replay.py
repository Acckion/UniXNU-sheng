#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay the sheng USB startup census against local synthetic wait states."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
probe = (root / 'package/BootUiTraceProbe.c').read_text()
task = probe[probe.index('static void sheng_usb_task('):probe.index('#endif\nstatic int stuck_one(')]
for bad in ('read_user(', 'vm_map_', 'copyin(', 'vm_read', 'get_saved_state_pc',
            'get_saved_state_lr', 'printf(', 'ipc_port_make_send', 'mach_msg('):
    assert bad not in task, bad
assert 'seconds<=180' in probe and 'logging==1' in probe and 'mode==1' in probe
assert probe.count('proc_iterate((1U<<0)|(1U<<2),stuck_one,') == 1
setup = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "ShengUsbService.h"
#if SHENG_USB_CENSUS
enum {TH_WAIT=1,TH_RUN=2,kThreadWaitPortReceive=2,kThreadWaitPortSendInTransit=5,KERN_SUCCESS=0};
typedef struct { int64_t trap; unsigned dst,options; } arm_saved_state_t;
typedef struct { unsigned state,block_hint,c_switch; bool sched_lock;
                 struct {arm_saved_state_t *upcb;} machine; } Th;
typedef Th *thread_t;
typedef int ipc_space_t;
typedef unsigned ipc_port_t;
#define IP_NULL 0u
typedef struct { bool active; ipc_space_t itk_space; Th threads[75]; } Task;
typedef Task *task_t;
#define queue_iterate(q,th,type,link) for ((th)=&(*(q))[0];(th)!=&(*(q))[75];++(th))
static bool irq_on=true,locked=false,task_busy=false,thread_lck_grp=false;
static unsigned refs=0,tries=0,opened=0;
static bool ml_get_interrupts_enabled(void) {return irq_on;}
static bool ml_set_interrupts_enabled(bool v) {bool x=irq_on;irq_on=v;return x;}
static bool task_lock_try(task_t t) {assert(t && !locked); return locked=!task_busy;}
static void task_unlock(task_t t) {assert(t && locked && irq_on);locked=false;}
static bool simple_lock_try(bool *l,bool *g) {assert(g && locked && !irq_on);return !*l;}
static void thread_unlock(thread_t t) {assert(t && locked && !irq_on);}
static bool is_saved_state64(arm_saved_state_t *s) {return s->trap!=0;}
static int64_t get_saved_state_reg(arm_saved_state_t *s,unsigned r) {
    assert(!irq_on && locked && (r==1 || r==3 || r==16));
    return r==16?s->trap:(r==1?s->options:s->dst);
}
static void is_reference(ipc_space_t s) {assert(locked && s);++refs;}
static void is_release(ipc_space_t s) {assert(!locked && irq_on && s && refs);--refs;}
static int ipc_port_translate_send(ipc_space_t s,unsigned n,ipc_port_t *port) {
    assert(s && refs && !locked && irq_on && !opened);
    ++tries;if(n==91) return -1;
    *port=n; ++opened;return 0;
}
static int ipc_port_get_receiver_task_locked(ipc_port_t p,void *t) {
    assert(!t && opened && !locked && irq_on);
    return p==1234?7654321:7654322;
}
static void ip_mq_unlock(ipc_port_t p) {assert(p && opened);--opened;}
"""
checks = r"""
int main(void) {
    struct sheng_usb_round r={.seconds=180};
    char rows[4][120]={{0}};
    assert(sheng_usb_visit(NULL,"configd",42)<0);
    assert(sheng_usb_visit(&r,"untracked",123)<0 && !r.live);
    assert(sheng_usb_visit(&r,"lockdownd",83)==0);
    assert(sheng_usb_visit(&r,"configd",41)==1);
    assert(sheng_usb_visit(&r,"mobileactivationd",91)==2);
    assert(sheng_usb_visit(&r,"notifyd",7654321)<0);
    assert(sheng_usb_visit(&r,"fairplayd.A2",222)<0);
    assert(r.live==0x20f);
    arm_saved_state_t send={-47,1234,3}, receive={-47,1234,2}, missing={-47,91,1},
                      none={-47,0,1}, other={-31,1234,1},unknown={-47,1235,1};
    Task t={.active=true,.itk_space=1};
    for(unsigned i=0;i<75;++i) t.threads[i]=(Th){TH_WAIT,2,100,false,{&receive}};
    t.threads[0].machine.upcb=&send;
    t.threads[1].machine.upcb=&missing;
    t.threads[2].machine.upcb=&other;
    t.threads[3].machine.upcb=&none;
    t.threads[4].state|=TH_RUN;t.threads[4].machine.upcb=&send;
    t.threads[5].machine.upcb=&unknown;
    t.threads[6].sched_lock=true;t.threads[6].machine.upcb=&send;
    t.threads[7].block_hint=44;t.threads[7].machine.upcb=&send;
    t.threads[8].machine.upcb=NULL;
    assert(!sheng_usb_rows(&r,rows,2));
    for(unsigned i=0;i<3;++i) {
       irq_on=i!=0; task_busy=i==1; t.active=i!=2;
       sheng_usb_task(&t,&r.services[0]);
       assert(!locked && !refs && !tries && r.services[0].present==1);
    }
    t.active=true;
    sheng_usb_task(&t,&r.services[0]);
    assert(irq_on && !locked && !refs && !opened && tries==3);
    for(unsigned i=1;i<75;++i) t.threads[i]=t.threads[0];
    sheng_usb_task(&t,&r.services[1]);
    assert(tries==11 && r.services[1].sent==8 && r.services[1].dropped==57);
    t.itk_space=0;
    sheng_usb_task(&t,&r.services[2]);
    assert(tries==11 && !locked && !refs && !opened && irq_on);
    assert(sheng_usb_visit(&r,"configd",43)<0);
    sheng_usb_finish(&r);
    assert(r.services[0].lead_peer==4 && r.services[0].lead==3);
    assert(r.services[0].targets==0x60000008 && r.services[0].hints==0x80000004);
    assert(r.services[0].waiting==62 && r.services[0].busy==1);
    assert(r.services[1].present==3 && !r.services[1].targets);
    assert(r.services[2].lead_peer==31);
    for(unsigned i=0;i<SHENG_USB_JOBS;++i) assert(!r.pid[i]);
    assert(sheng_usb_rows(&r,rows,4)==3 && !rows[3][0]);
    for(unsigned i=0;i<3;++i) {
        assert(!strstr(rows[i],"7654321") && !strstr(rows[i],"1234") && strlen(rows[i])<119);
        assert(!strncmp(rows[i],"[usb svc]",9));
        for(unsigned j=0;j<8;++j)assert(!r.services[i].receiver[j]);
    }
    r.seconds=0;
    assert(!sheng_usb_rows(&r,rows,4));
    return 0;
}
#else
int main(void) { return 0; }
#endif
"""
with tempfile.TemporaryDirectory(prefix='sheng-usb-replay-') as scratch:
    path = Path(scratch)
    c = path / 'sample.c'
    c.write_text(setup + task + checks)
    for release in (0, 260000, 270000, 280000):
        out = path / f'pass-{release}'
        subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-I', root / 'package', '-DXNU_TARGET_OS_IOS=1',
                        '-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__',
                        f'-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__={release}',
                        c, '-o', out], check=True)
        subprocess.run([out], check=True)
        print('PASS USB service wait and lifetime replay', release)
