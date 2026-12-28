// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the production iPadOS link policy with GLINK packets. Only the
// hardware transactions and the kernel lock/sleep primitives are simulated.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "../ShengDp.h"

struct IOMemoryMap;
struct IOLock { bool held; };
#include "sheng-dp-types.inc"

static unsigned checks;
#define CHECK(x) do { ++checks; if (!(x)) { std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #x); std::exit(1); } } while (0)
#define IOLog(...) ((void)0)
static ShengDpState *gDp;
static volatile uint32_t gDpLevel, gEarlyAltValid, gPanEnSent, gPanEnAcked, gPanEnRetries;
static volatile uint32_t gPanRxCount, gPanLastLen, gPanLastOp, gPanLastRes, gPanAckSent;
static ShengDpAltmodeEvent gEarlyAlt;
static uint32_t arg, probes, trains, releases, rearmed;
static bool usbHost, ready = true, dpcd = true, edid = true, sink = true, training = true, link = true;
static bool PE_parse_boot_argn(const char *, unsigned *v, size_t) {
    if (!arg) return false;
    *v = arg;
    return true;
}
static bool autoSwap() {
    bool dpSwapEnabled = true;
#define SHENG_BAT_DC
#include "sheng-dp-swap.inc"
#undef SHENG_BAT_DC
    return dpSwapEnabled;
}
static void IOLockLock(IOLock *lock) { CHECK(!lock->held); lock->held = true; }
static void IOLockUnlock(IOLock *lock) { CHECK(lock->held); lock->held = false; }
static void IOLockWakeup(IOLock *lock, void *ev, bool one) { CHECK(lock->held && one && ev == &gDp->dirty); }
static int sheng_i2c_hub2_xfer(uint8_t, uint8_t, uint8_t *, int) { return 0; }
static void sheng_battery_pan_reenable() { ++rearmed; }
static bool qcom_dwc3_usb_host_attached() { return usbHost; }
static bool sheng_display_standby_mmio_ready() { return ready; }
static bool dpQuiesceLinkLocked(ShengDpState *st, bool) {
    CHECK(st->lock->held && !st->dpuActive);
    st->linkClkOn = st->pixelClkOn = false;
    return true;
}
static bool dpcdWriteByte(ShengDpState *, uint32_t, uint8_t) { return true; }
static void phyPowerOff(ShengDpState *st, bool) { st->phyAuxReady = st->phyPowered = false; }
static void dispccDisableAuxClk(ShengDpState *st) { st->auxClkOn = false; }
static bool fsaConfigure(ShengDpState *, bool dp, bool) { CHECK(!dp); return true; }
static int qcom_ps5169_set_mode(uint8_t mode, bool, uint16_t *) { CHECK(mode <= SHENG_PS5169_USB); return 0; }
static int qcom_qmp_set_dp_mode(bool dp, bool, bool) { CHECK(!dp); ++releases; return 0; }
static void notifyHotplugUnlocked(ShengDpState *, bool plug) { CHECK(!plug); }
static bool runDpDiscoveryLocked(ShengDpState *st, bool four, bool reverse, bool hpd, bool force) {
    CHECK(st->lock->held && !usbHost && ready && !st->systemSleeping && hpd && !force);
    CHECK(st->snap.dp_active && st->dpActiveFlag && !st->dpuActive && !st->hotplugReported);
    CHECK(four == (st->alt.mux_ctrl == SHENG_DP_MUX_DP4LN) && reverse == (st->alt.orientation == 1u));
    ++probes;
    st->phyAuxReady = st->auxClkOn = true;
    st->snap.dpcd_ok = dpcd;
    st->snap.dpcd.downstream_present = 1u;
    st->snap.sink_count = sink;
    st->snap.edid.valid = edid;
    st->snap.edid.mode_count = edid;
    return dpcd;
}
static bool trainAndStartLocked(ShengDpState *st, bool, bool, bool tpg, bool sendVideo) {
    CHECK(tpg && sendVideo && edid && dpcd && sink && !usbHost && ready);
    ++trains;
    st->linkClkOn = st->pixelClkOn = st->phyPowered = true;
    st->snap.tpg_enabled = tpg;
    st->snap.trained = training;
    st->snap.mainlink_ready = link;
    return training;
}
#include "sheng-dp-tablet.inc"

static void step() {
    CHECK(gDp->dirty && !gDp->systemSleeping);
    IOLockLock(gDp->lock);
    tabletDpStepLocked(gDp);
    IOLockUnlock(gDp->lock);
    CHECK(!gDp->dirty && !gDp->dpuActive && !gDp->hotplugReported);
}
static void cable(unsigned mux = SHENG_DP_MUX_DP4LN, unsigned pin = SHENG_DP_PIN_C,
                  unsigned hpd = 1, unsigned orientation = 0, unsigned port = 0,
                  unsigned svid = SHENG_DP_SVID, unsigned size = 32) {
    uint8_t msg[32] = {}, ack[24] = {};
    sheng_dp_put32(msg, SHENG_DP_ALTMODE_OWNER);
    sheng_dp_put32(msg + 4, SHENG_DP_ALTMODE_MSG_NOTIFY);
    sheng_dp_put32(msg + 8, (svid << 16) | SHENG_DP_ALTMODE_OP_NOTIFY_IND);
    msg[12] = port; msg[13] = orientation; msg[14] = mux; msg[20] = (hpd << 6) | pin;
    CHECK(sheng_dp_altmode_receive(msg, size, ack) == sizeof(ack));
    CHECK(sheng_dp_le32(ack + 12) == SHENG_DP_ALTMODE_CMD_PAN_ACK && sheng_dp_le32(ack + 16) == port);
    if (!gDp->systemSleeping) step();
}
int main() {
    arg = 0; CHECK(!autoSwap());
    arg = 1; CHECK(autoSwap());
    for (arg = 0; arg < 6; ++arg) CHECK(dpBootArgLevel() == (arg == 1 || arg == 2 ? arg : 0));
    IOLock lock{};
    ShengDpState st{};
    st.lock = &lock; st.dpLevel = 1; gDp = &st; gDpLevel = 1;
    CHECK(sheng_dp_control(1, 4) < 0 && sheng_dp_control(1, 2) < 0);
    cable(0, 0, 0); cable(1, 0, 0); cable(2, 3, 0); cable(2, 3, 1, 2);
    cable(2, 3, 1, 0, 1); cable(2, 3, 1, 0, 0, 0x1234); cable(2, 4); cable(3, 5);
    cable(2, 3, 1, 0, 0, SHENG_DP_SVID, 20);
    usbHost = true; cable(); usbHost = false;
    ready = false; cable(); ready = true;
    CHECK(!probes && !trains && !releases && !st.dpActiveFlag && !st.snap.dp_active);
    cable();
    CHECK(probes == 1 && !trains && st.dpActiveFlag && st.phyAuxReady && !st.linkClkOn);
    cable(); CHECK(probes == 1 && !trains && !releases);
    CHECK(sheng_dp_control(1, 4) == 0); step();
    CHECK(trains == 1 && st.snap.tpg_enabled && st.snap.mainlink_ready);
    cable(); CHECK(trains == 1);
    CHECK(sheng_dp_control(1, 5) == 0); step();
    CHECK(trains == 1 && !st.snap.tpg_enabled && !st.linkClkOn && st.dpActiveFlag);
    cable(2, 3, 0);
    CHECK(!st.dpActiveFlag && !st.phyAuxReady && !st.auxClkOn);
    cable(3, 4, 1, 1);
    CHECK(st.dpActiveFlag && !st.appliedFourLane && st.appliedReverse);
    sheng_dp_altmode_reset_link(); step();
    CHECK(!st.dpActiveFlag && !st.snap.alt_valid && !st.auxClkOn);
    for (bool *bad : {&edid, &dpcd, &sink}) {
        *bad = false; cable(); *bad = true;
        CHECK(!st.dpActiveFlag && !st.auxClkOn && !st.phyAuxReady && trains == 1);
    }
    st.dpLevel = 2;
    for (bool *bad : {&training, &link}) {
        cable(0, 0, 0);
        *bad = false; cable(); *bad = true;
        CHECK(!st.dpActiveFlag && !st.linkClkOn && !st.auxClkOn && !st.snap.tpg_enabled);
    }
    cable(); CHECK(st.dpActiveFlag && st.snap.tpg_enabled);
    sheng_dp_sleep_quiesce();
    CHECK(st.systemSleeping && !st.snap.alt_valid && !st.dpActiveFlag);
    sheng_dp_sleep_wake();
    CHECK(!st.systemSleeping && !st.dirty && rearmed == 1 && !st.dpActiveFlag);
    const auto before = probes;
    sheng_dp_sleep_quiesce(); cable(1, 0, 0); sheng_dp_sleep_wake(); step();
    CHECK(probes == before && !st.dpActiveFlag);
    std::printf("PASS sheng iPadOS DP link: %u checks\n", checks);
}
