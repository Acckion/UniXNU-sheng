// SPDX-License-Identifier: BSD-2-Clause-Patent
// No network adapter or device data. The shim rejects I/O while the lock is held.
#include "fuxi-wifi/WifiStateMachine.h"
#include "WifiProtocol.h"
static constexpr uint32_t kScanTypeCached = 3;
static uint64_t nowMs = 10000;
static bool locked;
using IOSimpleLock = bool;
static IOSimpleLock *IOSimpleLockAlloc() { return &locked; }
static void IOSimpleLockLock(IOSimpleLock *p) { assert(p == &locked && !locked); locked = true; }
static void IOSimpleLockUnlock(IOSimpleLock *p) { assert(p == &locked && locked); locked = false; }
using thread_call_param_t = void *;
using thread_call_t = void (*)(thread_call_param_t, thread_call_param_t);
static thread_call_t thread_call_allocate(thread_call_t fn, void *) { assert(!locked); return fn; }
static void *lastTimer;
static uint64_t when;
enum { kMillisecondScale = 1000000 };
static void clock_interval_to_deadline(uint32_t ms, unsigned scale, uint64_t *at) {
    assert(!locked && scale == kMillisecondScale);
    *at = nowMs + ms;
}
static void thread_call_enter1_delayed(thread_call_t fn, void *cookie, uint64_t at) {
    assert(!locked && fn && cookie && at > nowMs);
    lastTimer = cookie;
    when = at;
}
static uint32_t lastChannels[NW_WIFI_SCAN_FREQUENCIES_MAX];
static size_t lastCount;
static int numScans, scanError, numBss;
static decltype(nw_wifi_events::scan_done) inlineCompletion;
static int inlineStatus;
static nw_bss_info records[5];
extern "C" int nw_wifi_bss_count() { assert(!locked); return numBss; }
extern "C" int nw_wifi_bss_get(int index, nw_bss_info *out) {
    assert(!locked && index >= 0 && index < numBss);
    *out = records[index];
    return 0;
}
extern "C" int nw_wifi_scan_frequencies(const uint8_t *, size_t, const uint32_t *list, size_t n) {
    assert(!locked && n && n <= NW_WIFI_SCAN_FREQUENCIES_MAX && list);
    ++numScans;
    lastCount = n;
    memcpy(lastChannels, list, n * sizeof(*list));
    if (inlineCompletion) inlineCompletion(inlineStatus);
    return scanError;
}

struct apple80211req { uint32_t req_len; void *req_data; };
static int copy_in(const apple80211req &rq, void *data, size_t count) {
    assert(!locked && count <= rq.req_len);
    memcpy(data, rq.req_data, count);
    return 0;
}
static int copy_out(const apple80211req &rq, const void *data, size_t count) {
    assert(!locked && count <= rq.req_len);
    memcpy(rq.req_data, data, count);
    return 0;
}
