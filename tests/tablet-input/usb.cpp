// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the board's USB entry with no hardware or kernel services.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "ShengUsbRetry.h"
#define SHENG_TABLET_USB_READY 1
static volatile uint32_t sheng_usb_ready[8];
static unsigned muxLoads;

using thread_t = void *;
using wait_result_t = int;
using OSReturn = int;
constexpr int KERN_SUCCESS = 0, kOSReturnSuccess = 0, kOSKextReturnStartStopError = 1;
static struct { const char *name = "host"; } g_kernel_kmod_info;
static volatile uint32_t native_usb_stats[54];
static unsigned arg, published, hostLoads, diagnostics, workers;
static int loadStatus;
static bool ready = true;
static bool PE_parse_boot_argn(const char *key, void *p, size_t size) {
    assert(strcmp(key, "usb") == 0 && size == sizeof(arg));
    *static_cast<unsigned *>(p) = arg;
    return true;
}
static void IOSleep(unsigned ms) {assert(ms == 3000);}
static bool qcom_dwc3_bring_up() {return ready;}
static int OSKextLoadKextWithIdentifier(const char *name) {
    if (strcmp(name, "com.apple.driver.AppleUSBXDCI") == 0) return loadStatus;
    if (strcmp(name, "com.apple.driver.AppleUSBDeviceMux") == 0) {
        assert(published == muxLoads);
        ++muxLoads;
        return 0;
    }
    assert(strcmp(name, "com.apple.driver.usb.AppleUSBXHCI") == 0);
    return 0;
}
static void qcom_dwc3_host_load(int status) {assert(!status); ++hostLoads;}
static void qcom_dwc3_static_init() {}
static void qcom_dwc3_publish() {++published;}
static void qcom_dwc3_diag(bool) {++diagnostics;}
struct OSMetaClass {
    static void *preModLoad(const char *) {return &arg;}
    static int postModLoad(void *p) {assert(p == &arg); return 0;}
};
struct End {};
static thread_t current_thread() {return &arg;}
static void thread_terminate(thread_t) {throw End{};}
static int kernel_thread_start(void (*worker)(void *, int), void *p, thread_t *thread) {
    ++workers;
    *thread = &arg;
    try {worker(p, 0); assert(false);} catch (End &) {}
    return 0;
}
static void thread_deallocate(thread_t t) {assert(t == &arg);}
#include "usb.inc"

int main() {
    sheng_usb_probe();
    assert(workers == 0);
    arg = 1;
    ready = false;
    sheng_usb_probe();
    assert(workers == 1 && !published);
    ready = true;
    loadStatus = -1;
    sheng_usb_probe();
    assert(!published && !hostLoads && native_usb_stats[0] == (uint32_t)-9);
    loadStatus = 0;
    sheng_usb_probe();
    assert(published == 1 && hostLoads == 1 && !diagnostics);
    loadStatus = kOSKextReturnStartStopError;
    sheng_usb_probe();
    assert(published == 2 && hostLoads == 2 && !diagnostics);
    assert(muxLoads == 2 && sheng_usb_ready[1] == 1 && sheng_usb_ready[0] == 0);
    ShengUsbRetry retry;
    retry.begin(false, 5);
    assert(!retry.waiting(true, 5));
    retry.begin(true, 5);
    assert(!retry.check(true, false, 5));
    assert(retry.check(true, true, 5) && retry.announce() && !retry.announce());
    retry.complete(true);
    assert(retry.check(true, true, 5));
    retry.complete(false);
    assert(!retry.waiting(true, 5));
    retry.begin(true, 5);
    assert(!retry.check(false, true, 5) && !retry.waiting(true, 5));
    retry.begin(true, 6);
    assert(!retry.check(true, true, 7));
    retry.begin(true, 8);
    for (unsigned i=0; i<ShengUsbRetry::MaxChecks; ++i) assert(retry.check(true, true, 8));
    assert(!retry.check(true, true, 8));
    // All presence masks, including stale, partial and inactive states.
    for (uint32_t flags = 0; flags < 0x8000; ++flags) {
        retry.begin(true, 0);
        const bool missing = (flags & 0x7080) == 0x7080 && !(flags & 0x37f);
        assert(!retry.shouldRegister(flags, true, false));
        assert(!retry.shouldRegister(flags, false, true));
        assert(retry.shouldRegister(flags, true, true) == missing);
        assert(!retry.shouldRegister(flags, true, true));
        const bool readyForPM = (flags & 0x40f1) == 0x40b1 && (flags & 0xe);
        assert(ShengUsbRetry::configured(flags) == readyForPM);
    }
    puts("PASS USB discovery and PM: 32768 controller states plus provider and grace guards");
    puts("PASS USB ready: late PM, device role, unplug, power up and expiry");
    puts("PASS USB board entry: disabled, bring-up error, XDCI load error, normal publication");
}
