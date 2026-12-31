// SPDX-License-Identifier: BSD-2-Clause-Patent
// Replay production callbacks with a local ifnet model and no real network I/O.
#include "station-guard.inc"
static_assert(SHENG_TABLET_WIFI_27 == EXPECT_STATION_MTU, "unexpected adapter target");
#include <cassert>
#include <cerrno>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <sys/socket.h>
#include <net/if.h>
#include <sys/ioctl.h>
#ifdef __APPLE__
#include <sys/sockio.h>
#endif
#include "WifiQuality.h"

#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
#define SHENG_WIFI_ETHERNET 1
#else
#define SHENG_WIFI_ETHERNET 0
#endif

struct Interface {uint32_t mtu = 1500; bool running = false;};
using ifnet_t = Interface *;
static Interface station, other, sentinel;
static ifnet_t gIf = &station, kKernelRequest = &sentinel;
static unsigned calls;
static int setError;
[[maybe_unused]] static int ifnet_set_mtu(ifnet_t p, uint32_t mtu) {
    assert(p == &station);
    ++calls;
    if (setError) return setError;
    p->mtu = mtu;
    return 0;
}
static int ioctlCase(ifnet_t ifp, void *data, unsigned long cmd = SIOCSIFMTU) {
    (void)ifp;
    (void)data;
    switch (cmd) {
#include "mtu.inc"
    default: return EOPNOTSUPP;
    }
}

#if EXPECT_STATION_MTU
#include "nw_abi.h"
#include "control.inc"
enum {IFNET_FAMILY_ETHERNET = 1, KEV_VENDOR_APPLE, KEV_NETWORK_CLASS};
#ifndef __APPLE__
enum {KEV_DL_SUBCLASS = 2, KEV_DL_LINK_ON, KEV_DL_LINK_OFF};
struct net_event_data {uint32_t if_family, if_unit; char if_name[16];};
#endif
struct kev_msg {
    uint32_t vendor_code, kev_class, kev_subclass, event_code;
    struct {uint32_t data_length; void *data_ptr;} dv[2];
};
static unsigned linkUps, linkDowns, wirelessEvents, powerOff, powerOn;
static uint32_t gConnectionId, gAir;
static uint64_t gLinkUpMs, gLastPsScanMs;
static bool gPower = true, gKeepJoin, gLinkSuppressed, gJoinPending, gAssocModern, gUserJoin;
static bool gLinkUp;
static int linkQuality = -3, linkQualityError;
static unsigned linkQualityCalls;
static int gAssocResult, m3, pending;
static nw_wifi_status radio;
static uint64_t continuous_ms() {assert(!locked); return nowMs;}
static void log(int, const char *, ...) {}
static void IOSleep(unsigned ms) {assert(ms == 10);}
static void sheng_wifi_wake() {}
static void (*sheng_wifi_awdl_radio_power)(int) = nullptr;
static bool awdlPlatformOn=true;
static void sheng_wifi_awdl_platform_power(int on) {
    assert(!on || m3 == NW_M3_AWAKE);
    awdlPlatformOn = on != 0;
}
static bool wifiM3Available() {return true;}
extern "C" void nw_wifi_power(int enabled) {
    assert(!awdlPlatformOn);
    if (enabled) {assert(m3 == NW_M3_AWAKE); ++powerOn;} else ++powerOff;
}
extern "C" void nw_wifi_disconnect() {radio.state = NW_STA_IDLE;}
extern "C" int nw_wifi_teardown_pending() {return pending;}
extern "C" int nw_wifi_m3_request(int enter) {m3 = enter ? NW_M3_SUSPENDED : NW_M3_AWAKE; return 0;}
extern "C" int nw_wifi_m3_state() {return m3;}
extern "C" void nw_wifi_status_get(nw_wifi_status *out) {*out = radio;}
static void ifnet_set_flags(ifnet_t p, unsigned value, unsigned mask) {
    assert(p == &station && mask == IFF_RUNNING);
    p->running = (value & IFF_RUNNING) != 0;
}
static int ifnet_set_link_quality(ifnet_t p, int quality) {
    assert(p == &station);
    ++linkQualityCalls;
    if (linkQualityError) return linkQualityError;
    linkQuality = quality;
    return 0;
}
static int sheng_kev_post(const kev_msg *msg) {
    assert(!locked);
    if (msg->kev_class == KEV_NETWORK_CLASS) {
        auto *ev = static_cast<const net_event_data *>(msg->dv[0].data_ptr);
        assert(ev && ev->if_unit == 0 && strcmp(ev->if_name, "en") == 0);
        if (msg->event_code == KEV_DL_LINK_ON) {assert(station.running); ++linkUps;}
        else {assert(!station.running && msg->event_code == KEV_DL_LINK_OFF); ++linkDowns;}
    } else {
        assert(msg->kev_class == 6 && strcmp(static_cast<const char *>(msg->dv[0].data_ptr), "en0") == 0);
        ++wirelessEvents;
    }
    return 0;
}
#include "link.inc"
#include "replay.inc"

static void testSleep() {
    // MTU changes alone must not report a fresh association or disconnect.
    assert(!linkUps && !linkDowns && !wirelessEvents);
    const unsigned initialCalls = calls;
    radio.state = NW_STA_UP;
    on_connect_done(NW_RES_OK);
    assert(linkUps == 1 && station.running && wirelessEvents == 3);
    sheng_wifi_sleep_radio(1);
    assert(!awdlPlatformOn);
    sheng_wifi_sleep_radio(0);
    assert(awdlPlatformOn && !powerOn && !powerOff && station.running && !linkDowns);
    for (unsigned mode : {1u, 2u}) {
        sheng_wifi_sleep_off_enabled = mode;
        sheng_wifi_sleep_radio(1);
        sheng_wifi_sleep_radio(1);
        assert(!awdlPlatformOn && powerOff == mode && gPower && !station.running && linkDowns == mode);
        assert(m3 == (mode == 2 ? NW_M3_SUSPENDED : NW_M3_AWAKE));
        sheng_wifi_sleep_radio(0);
        sheng_wifi_sleep_radio(0);
        assert(awdlPlatformOn && powerOn == mode && !station.running && m3 == NW_M3_AWAKE);
        on_connect_done(NW_RES_OK);
        assert(!station.running); // Stale completion during explicit teardown.
        pending = 1;
        assert(wait_teardown() == ETIMEDOUT && gLinkSuppressed);
        pending = 0;
        assert(wait_teardown() == 0 && !gLinkSuppressed);
        on_connect_done(NW_RES_OK);
        assert(!station.running); // The station has no active link yet.
        radio.state = NW_STA_UP;
        on_connect_done(NW_RES_OK);
        assert(station.running && linkUps == mode + 1 && station.mtu == 1400);
    }
    on_link_lost(1);
    assert(!station.running && linkDowns == 3);
    gPower = false;
    sheng_wifi_sleep_radio(1);
    sheng_wifi_sleep_radio(0);
    assert(!gPower && awdlPlatformOn && powerOn == 2 && powerOff == 2 && calls == initialCalls && station.mtu == 1400);
    assert(!other.running && other.mtu == 1500);
}
#endif

int main(int argc, char **argv) {
    assert(argc == 2);
    struct ifreq request{};
    request.ifr_mtu = 1400;
#if EXPECT_STATION_MTU
    // XNU dispatches both families to the same station callback.
    for (int family : {AF_INET, AF_INET6}) {
        for (int step = 0; step <= 220; ++step) {
            const int n = family == AF_INET ? 1500 - step : 1280 + step;
            request.ifr_mtu = n;
            assert(ioctlCase(gIf, &request) == 0 && station.mtu == static_cast<unsigned>(n));
        }
    }
    assert(calls == 442);
    for (int n : {INT_MIN, -1, 0, 576, 1279, 1501, 9000, INT_MAX}) {
        request.ifr_mtu = n;
        assert(ioctlCase(gIf, &request) == EINVAL && station.mtu == 1500);
    }
    request.ifr_mtu = 1400;
    assert(ioctlCase(nullptr, &request) == EINVAL && ioctlCase(gIf, nullptr) == EINVAL);
    assert(ioctlCase(kKernelRequest, &request) == EINVAL && ioctlCase(&other, &request) == ENXIO);
    gIf = nullptr;
    assert(ioctlCase(&station, &request) == ENXIO);
    gIf = &station;
    assert(calls == 442 && other.mtu == 1500 && sentinel.mtu == 1500);
    for (int error : {EIO, EBUSY, EINVAL}) {
        setError = error;
        assert(ioctlCase(gIf, &request) == error && station.mtu == 1500);
    }
    setError = 0;
    assert(ioctlCase(gIf, &request) == 0 && station.mtu == 1400);
    assert(tabletStationInit());
    testSleep();
    testSwitch();
    testQuality();
    testIoctls();
    testScan();
    printf("PASS %s: 442 valid MTUs, bounds, interface ownership, errors, link events, LQM buckets, wake, request sizes, scan generations and 32 network switches\n", argv[1]);
#else
    assert(ioctlCase(gIf, &request) == 0 && !calls && station.mtu == 1500);
    assert(sentinel.mtu == 1500 && other.mtu == 1500 && !setError && kKernelRequest == &sentinel);
    printf("PASS %s: inherited MTU handling\n", argv[1]);
#endif
}
