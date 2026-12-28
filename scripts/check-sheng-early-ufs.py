#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real pre-Data writer and the normal writer's open path against a fake UFS window."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'package/BootLog.c').read_text()
def between(start, end, text=source):
    return text[text.index(start):text.index(end, text.index(start))]

# Only the ARM register reads and kernel/platform primitives are substituted.
body = between('static uint64_t early_log_first', 'void boot_log_startup_stage(')
body, n = re.subn(r'__asm__ volatile\("mrs [^;]+?"=r"\((\w+)\)\);', r'\1 = 0;', body)
assert n == 7 and '__asm__' not in body
take = between('  uint64_t first = 0, blocks = 0;', '  if (&native_ufs_part_read)',
               source[source.index('static void writer(void *arg, wait_result_t result) {'):])
fmt = next(line for line in source.splitlines() if 'static const char boot_log_dc_fmt_04[' in line)
fmt = re.sub(r'__attribute__\(\(section\(.*?\)\)\)', '', fmt)
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum {LogBlock=4096, LogSlotFirst=33, LogSlotBlocks=16};
#define HEAD 257737472ULL
static int boot_log_started, boot_log_state, lock, *checkpoint_lock;
static char buffer[LogBlock], *checkpoint_buffer;
static uint64_t checkpoint_sequence, checkpoint_role_sequence[2], boot_log_first_lba;
static struct boot_log_header {uint32_t window_blocks;} *boot_log_live, header={8192};
static const char *boot_log_open_refusal;
static int enabled, probe, bad_gpt, refuse, opened, writes, synced, alloc_fail, role, fail_write;
static unsigned attempts;
static uint64_t lba, size;
static int PE_parse_boot_argn(const char *name,void *dst,int length) {
    if (!strcmp(name,"build-tag")) {assert(length>=8); strcpy(dst,"dual-t0"); return 1;}
    assert(!strcmp(name,"log")||!strcmp(name,"storage-probe"));
    *(unsigned *)dst=!strcmp(name,"log")?enabled:probe;
    return 1;
}
static unsigned native_ufs_store_gpt_check(void) {return bad_gpt;}
static int native_ufs_log_open(uint64_t *first,uint64_t *blocks,const char **why) {
    attempts++;
    if (opened || refuse) {*why="window refused";return 0;}
    *first=lba; *blocks=size; opened=1; return 1;
}
static int native_ufs_log_write(uint64_t pos,uint32_t count, const void *ptr) {
    assert(lock==1 && ptr==buffer && count==1 && opened && pos>=8177 && pos<8192);
    assert((pos>=8184)==(role==1));
    assert(strstr(buffer,"SHSTG001\ntag=dual-t0\n")==buffer);
    assert(strstr(buffer,writes ? "stage=next\n" : "stage=root-plan-ready\n"));
    assert(buffer[sizeof buffer-1]==0);
    writes++;
    return !fail_write;
}
static int native_ufs_log_sync(void) {synced++;return 1;}
static int *IOLockAlloc(void) {return alloc_fail==1?NULL:&lock;}
static void *IOMallocAligned(unsigned bytes,unsigned align) {
    assert(bytes==LogBlock && align==LogBlock);
    return alloc_fail==2?NULL:buffer;
}
static void IOLockLock(int *l) {assert(l==&lock && !*l);*l=1;}
static void IOLockUnlock(int *l) {assert(l==&lock && *l);*l=0;}
static int proc_selfpid(void) {return role;}
#define current_thread() 0
#define thread_tid(x) 1
#define mach_absolute_time() 0
#define IOSleep(ms) assert(0)
''' + fmt + '\n' + body + '\nstatic void take(void) {\n' + take + r'''
}
static void reset(void) {
    boot_log_started=boot_log_state=lock=opened=writes=synced=refuse=attempts=alloc_fail=role=fail_write=bad_gpt=0;
    boot_log_live=NULL; checkpoint_lock=NULL; checkpoint_buffer=NULL;
    early_log_first=early_log_blocks=boot_log_first_lba=checkpoint_sequence=0;
    checkpoint_role_sequence[0]=checkpoint_role_sequence[1]=0;
    lba=HEAD; size=8192; enabled=probe=1;
}
int main(void) {
    for(int i=0;i<13;i++) {
        reset();
        switch(i) {
            case 0: enabled=0;break; case 1:probe=0;break;
            case 2: bad_gpt=1;break; case 3:refuse=1;break;
            case 4: lba--;break; case 5: size--;break;
            case 6: boot_log_started=1;break; case 7:boot_log_started=-1;break;
            case 8: alloc_fail=1;break; case 9:alloc_fail=2;break;
            case 10: probe=2;break; case 11: enabled=2;break;
            default: break;
        }
        boot_log_root_ready(HEAD,i==12?8191:8192);
        assert(!early_log_blocks && !writes && !synced && !lock);
        assert(attempts==((i>=3 && i<=5)?1:0));
    }
    reset();take();assert(attempts==1 && boot_log_first_lba==HEAD && !writes);
    reset();fail_write=1;boot_log_root_ready(HEAD,8192);assert(writes==1 && !synced && !lock);
    take();assert(attempts==1 && boot_log_first_lba==HEAD);
    reset();boot_log_root_ready(HEAD,8192);boot_log_root_ready(HEAD,8192);
    assert(attempts==1 && writes==1 && synced==1 && !boot_log_live);
    for(int i=0;i<100;i++) {
        if(i==35) {take(); assert(boot_log_first_lba==HEAD); boot_log_live=&header;}
        role=i%2;boot_log_checkpoint("next");
    }
    assert(writes==101 && synced==writes && !lock && attempts==1);
    puts("PASS: 13 refusals, early write fault, v5 tail bounds and one open across handoff");
}
'''
with tempfile.TemporaryDirectory(prefix="early-window-") as tmp:
    out = Path(tmp) / 'probe'
    subprocess.run([os.environ.get('CC','cc'), '-x', 'c', '-std=gnu11', '-O1',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-Wno-pointer-bool-conversion', '-UNDEBUG', '-o', out, '-'],
                   input=harness, text=True, check=True)
    subprocess.run([out], check=True)
