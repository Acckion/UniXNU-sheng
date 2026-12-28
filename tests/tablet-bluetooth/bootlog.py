#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host-only replay of the Bluetooth counter publisher and bounded BootLog writer."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
bt = (root / 'package/BluetoothProbe.cpp').read_text()
log = (root / 'package/BootLog.c').read_text()
publisher = bt[bt.index('static uint32_t scanSequence;'):bt.index('\n#endif', bt.index('static uint32_t scanSequence;'))]
put = log[log.index('static size_t put('):log.index('\n}', log.index('static size_t put(')) + 2]
writer = log[log.index('static __attribute__((noinline)) size_t append_bt_discovery('):
             log.index('\n}', log.index('static __attribute__((noinline)) size_t append_bt_discovery(')) + 2]
assert log.index('native_legacy_phase1_snapshot(direct_obs, 40)') < log.index('text = append_bt_discovery(') < log.index('LOG_AT("ufs slot write")')
assert 'sheng_bt_scan_snapshot(bt.core,row);\n            publishScanCounters(row);' in bt
test = r'''
#include "ShengBluetoothScan.h"
#include <atomic>
#include <cassert>
#include <cstring>
#include <cstdio>
#include <string>
#include <thread>
enum { LogSys = 7, Cap = 65536 };
static unsigned log_group_on=1u<<LogSys;
''' + publisher + r'''
static auto readCounters=sheng_bt_discovery_snapshot;
#define sheng_bt_discovery_snapshot readCounters
''' + put + writer.replace('__attribute__((section("__DATA_CONST,__const")))', '') + r'''
int main() {
    uint32_t words[24]={1}, read[24];
    char bytes[Cap+1]={};
    assert(!append_bt_discovery(bytes,0,Cap));
    assert(!readCounters(nullptr,24) && !readCounters(read,23));
    for(unsigned i=1;i<24;++i) words[i]=UINT32_MAX-i;
    std::string expected="[bluetooth discovery] 1";
    for(unsigned i=1;i<24;++i) expected+="/"+std::to_string(words[i]);
    expected+="\n";
    publishScanCounters(words);
    assert(readCounters(read,24) && !memcmp(words,read,sizeof read));
    auto restoreCounters=readCounters; readCounters=nullptr;
    assert(!append_bt_discovery(bytes,0,Cap));
    readCounters=restoreCounters;
    log_group_on=0;
    assert(!append_bt_discovery(bytes,0,Cap));
    log_group_on=1u<<LogSys;
    ++scanSequence;
    assert(!append_bt_discovery(bytes,0,Cap));
    ++scanSequence;
    for(size_t spare=0;spare<=320;++spare) {
        const size_t at=Cap-spare;
        memset(bytes,'x',at);
        memset(bytes+at,0,spare);
        bytes[Cap]='!';
        size_t used=append_bt_discovery(bytes,at,Cap);
        assert(bytes[at-1]=='x' && bytes[Cap]=='!');
        if (spare<=expected.size()) assert(used==at && (!spare || !bytes[at]));
        else assert(used==at+expected.size() && bytes[used]==0 && expected==bytes+at);
    }
    words[0]=2;
    publishScanCounters(words);
    assert(!append_bt_discovery(bytes,0,Cap));
    std::thread producer([] {
        for (unsigned i=1;i<=50000;++i) {
            uint32_t a[24]={1};
            for (unsigned j=1;j<24;++j) a[j]=i;
            publishScanCounters(a);
        }
    });
    for (unsigned i=0;i<100000;++i)
        if(readCounters(read,24) && read[0]==1)
            for(unsigned j=2;j<24;++j) assert(read[j]==read[1]);
    producer.join();
    assert(readCounters(read,24) && read[1]==50000);
    puts("PASS 24 discovery fields, 321 capacity boundaries, absent/off/busy/version gates and concurrent snapshots");
}
'''
with tempfile.TemporaryDirectory(prefix='sheng-bt-log-') as tmp:
    path = Path(tmp) / 'snapshot'
    subprocess.run(['clang++', '-x', 'c++', '-', '-std=c++17', '-pthread', '-Wall', '-Wextra',
                    '-Werror', '-O1', '-I', root / 'package', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-o', path], input=test, text=True, check=True)
    subprocess.run([path], check=True)
