// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "station-requests.inc"

static uint32_t beginJoin() {
    uint32_t generation;
    gPower = true;
    gLinkSuppressed = false;
    gAssocModern = true;
    assert(tabletJoining(true, generation));
    gJoinPending = true;
    return generation;
}

static void testSwitch() {
    tabletRadioPower(true);
    beginJoin();
    radio.state = NW_STA_UP;
    on_connect_done(NW_RES_OK);
    assert(station.running && !gJoinPending && gAssocResult == kAssocOk);
    for (unsigned cycle = 0; cycle < 32; ++cycle) {
        unsigned down = linkDowns;
        disconnect_user();
        assert(gLinkSuppressed && !station.running && linkDowns == down + 1);
        unsigned events = wirelessEvents;
        on_link_lost(3);
        on_connect_done(NW_RES_TIMEOUT);
        assert(!station.running && linkDowns == down + 1 && wirelessEvents == events);
        assert(wait_teardown() == 0 && !gLinkSuppressed);
        beginJoin();
        radio.state = NW_STA_UP;
        on_connect_done(NW_RES_OK);
        assert(station.running && !gJoinPending && gAssocResult == kAssocOk);
        const unsigned up = linkUps;
        events = wirelessEvents;
        for (int error : {NW_RES_TIMEOUT, NW_RES_REJECTED, NW_RES_OK}) {
            on_connect_done(error);
            assert(station.running && linkDowns == down + 1 && linkUps == up);
            assert(gAssocResult == kAssocOk && wirelessEvents == events && gLinkUpMs);
        }
    }
    radio.state = NW_STA_IDLE;
    unsigned down = linkDowns;
    on_link_lost(4);
    assert(!station.running && !gLinkUpMs && linkDowns == down + 1);
    on_link_lost(4);
    assert(linkDowns == down + 1);
    radio.state = NW_STA_UP;
    on_connect_done(NW_RES_OK);
    assert(station.running);
    radio.state = NW_STA_IDLE;
    on_link_lost(4);
    const uint32_t previous = beginJoin();
    unsigned events = wirelessEvents;
    on_link_lost(5);
    assert(!gJoinPending && gAssocResult == kAssocFailed && wirelessEvents == events + 4);
    beginJoin();
    assert(!tabletSubmitFailed(previous));
    events = wirelessEvents;
    on_connect_done(NW_RES_TIMEOUT);
    assert(!gJoinPending && gAssocResult == kAssocTimeout && wirelessEvents == events + 1 && !station.running);
    const uint32_t rejected = beginJoin();
    assert(tabletSubmitFailed(rejected));
    gJoinPending = false;
    assert(tabletState.link == WIFI_LINK_IDLE);
    events = wirelessEvents;
    down = linkDowns;
    tabletRadioPower(false);
    on_link_lost(6);
    on_connect_done(NW_RES_OK);
    assert(wirelessEvents == events && linkDowns == down && !locked);
    tabletRadioPower(true);
}

static void testQuality() {
    gPower = true;
    gLinkSuppressed = false;
    gLinkUp = false;
    gLinkUpMs = 0;
    linkQuality = -3;
    linkQualityError = 0;
    linkQualityCalls = 0;
    radio = {};
    radio.state = NW_STA_IDLE;
    radio.signal_dbm = -50;
    tabletRadioPower(true);
    beginJoin();
    radio.state = NW_STA_UP;
    on_connect_done(NW_RES_OK);
    assert(station.running && linkQuality == SHENG_WIFI_LQM_GOOD && linkQualityCalls > 0);
    const struct { int dbm, want; } buckets[] = {
        {-52, SHENG_WIFI_LQM_GOOD}, {-72, SHENG_WIFI_LQM_GOOD}, {-73, SHENG_WIFI_LQM_POOR},
        {-82, SHENG_WIFI_LQM_POOR}, {-83, SHENG_WIFI_LQM_MINIMALLY_VIABLE},
    };
    for (const auto &b : buckets) {
        radio.signal_dbm = b.dbm;
        on_link_update(&radio);
        assert(linkQuality == b.want);
    }
    radio.signal_dbm = 0;
    on_link_update(&radio);
    assert(linkQuality == SHENG_WIFI_LQM_UNKNOWN);
    radio.signal_dbm = -127;
    on_link_update(&radio);
    assert(linkQuality == SHENG_WIFI_LQM_UNKNOWN);
    // An ifnet that is not fully attached yet reports ENXIO; the next update retries and applies.
    linkQualityError = ENXIO;
    radio.signal_dbm = -50;
    on_link_update(&radio);
    assert(linkQuality == SHENG_WIFI_LQM_UNKNOWN);
    linkQualityError = 0;
    on_link_update(&radio);
    assert(linkQuality == SHENG_WIFI_LQM_GOOD);
    on_link_lost(4);
    assert(!station.running && linkQuality == SHENG_WIFI_LQM_OFF);
}

static void testIoctls() {
    WifiAppleRssiBounds bounds{};
    assert(boundsRequest(106, {sizeof bounds, &bounds}) == 0);
    assert(bounds.version == 1 && bounds.rssi_min == -100 && bounds.rssi_max == 0 && bounds.rssi_threshold == -80);
    assert(boundsRequest(106, {sizeof bounds - 1, &bounds}) == EINVAL);
    assert(boundsRequest(106, {sizeof bounds, nullptr}) == EINVAL);
    WifiAppleEventFilter filter{};
    filter.enable = 1;
    filter.mask[0] = 0x83;
    filter.mask[31] = 0x80;
    assert(filterRequest(564, {sizeof filter, &filter}) == 0);
    assert(tabletFilter.enable && wifi_proto_event_filter_popcount(&tabletFilter) == 4);
    filter.enable = 2;
    assert(filterRequest(564, {sizeof filter, &filter}) == EINVAL && tabletFilter.enable == 1);
    assert(filterRequest(564, {sizeof filter+1, &filter}) == EINVAL);
    assert(filterRequest(564, {sizeof filter-1, &filter}) == EINVAL);
    assert(filterRequest(564, {sizeof filter, nullptr}) == EINVAL);
    filter = {};
    assert(filterRequest(564, {sizeof filter, &filter}) == 0 && !tabletFilter.enable);
}

static void testScan() {
    assert(!locked && tabletState.radio == WIFI_RADIO_ON);
    radio.state = NW_STA_IDLE;
    auto scan = [](uint32_t kind) { return tabletRequestScan(kind, nullptr, 0, nullptr, 0, radio, 0); };
    assert(scan(1) == 0 && numScans == 1 && lastCount == 32);
    assert(lastChannels[0] == 2412 && lastChannels[31] == 5825);
    assert(scan(1) == 0 && numScans == 1);
    unsigned events = wirelessEvents;
    on_scan_done();
    on_scan_done();
    assert(wirelessEvents == events + 1 && tabletState.scan == WIFI_SCAN_IDLE);
    nowMs += 1000;
    numBss = 4;
    for (int i = 0; i < numBss; ++i) {
        records[i].age_ms = 10;
        records[i].bssid[5] = static_cast<uint8_t>(i+1);
    }
    records[1] = records[0];
    records[2].age_ms = 61000;
    nw_bss_info b{};
    assert(tabletNextBss(b) == 0 && b.bssid[5] == 1);
    assert(tabletNextBss(b) == 0 && b.bssid[5] == 4);
    assert(tabletNextBss(b) == EIO);
    assert(tabletNextBss(b) == 0 && b.bssid[5] == 1);
    assert(scan(3) == 0 && when == nowMs + 20);
    void *old = lastTimer;
    assert(scan(3) == 0 && old != lastTimer);
    events = wirelessEvents;
    tabletCachedDone(nullptr, old);
    assert(wirelessEvents == events && tabletState.scan == WIFI_SCAN_CACHED);
    tabletCachedDone(nullptr, lastTimer);
    tabletCachedDone(nullptr, lastTimer);
    assert(wirelessEvents == events + 1 && tabletState.scan == WIFI_SCAN_IDLE);
    assert(scan(2) == 0 && when == nowMs + 350 && numScans == 1);
    old = lastTimer;
    tabletCancelScan();
    events = wirelessEvents;
    tabletCachedDone(nullptr, old);
    assert(wirelessEvents == events && tabletState.scan == WIFI_SCAN_IDLE);
    tabletClearScanCache();
    for (int i = 0; i < numBss; ++i) records[i].age_ms = 600;
    assert(!tabletHasFreshBss(nowMs) && tabletNextBss(b) == EIO);
    assert(scan(3) == 0 && numScans == 2);
    tabletCancelScan();
    events = wirelessEvents;
    assert(scan(1) == EBUSY);
    on_scan_done();
    assert(wirelessEvents == events);
    uint32_t list[NW_WIFI_SCAN_FREQUENCIES_MAX];
    for (unsigned i = 0; i < NW_WIFI_SCAN_FREQUENCIES_MAX; ++i) list[i] = 2412 + i;
    assert(tabletRequestScan(1, nullptr, 0, list, NW_WIFI_SCAN_FREQUENCIES_MAX, radio, 0) == 0);
    assert(lastCount == NW_WIFI_SCAN_FREQUENCIES_MAX && !memcmp(list, lastChannels, sizeof list));
    nowMs += 21999;
    tabletScanTick();
    assert(tabletState.scan == WIFI_SCAN_ON_AIR);
    ++nowMs;
    tabletScanTick();
    assert(tabletState.scan == WIFI_SCAN_IDLE && tabletState.scan_timeouts == 1);
    events = wirelessEvents;
    on_scan_done();
    assert(events == wirelessEvents);
    scanError = -1;
    assert(scan(1) == ENETDOWN && tabletState.scan == WIFI_SCAN_IDLE);
    scanError = 0;
    assert(scan(3) == 0);
    old = lastTimer;
    tabletRadioPower(false);
    events = wirelessEvents;
    tabletCachedDone(nullptr, old);
    assert(events == wirelessEvents && tabletNextBss(b) == ENETDOWN && scan(1) == ENETDOWN);
    tabletRadioPower(true);
    records[0].age_ms = 1;
    assert(scan(3) == 0);
    old = lastTimer;
    beginJoin();
    events = wirelessEvents;
    tabletCachedDone(nullptr, old);
    assert(events == wirelessEvents);
    radio.state = NW_STA_UP;
    on_connect_done(NW_RES_OK);
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_CACHED);
    tabletCachedDone(nullptr, lastTimer);
    nowMs += 6001;
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    on_scan_done();
    nowMs += 15000;
    tabletDisplayPower(false);
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_CACHED && tabletState.sleep_scans_suppressed);
    tabletCachedDone(nullptr, lastTimer);
    tabletDisplayPower(true);
    assert(tabletRequestScan(1,nullptr,0,nullptr,0,radio,1) == 0 && tabletState.scan == WIFI_SCAN_CACHED);
    tabletCachedDone(nullptr, lastTimer);
    nowMs += 61000;
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    on_scan_done();
    assert(!locked && tabletState.scan == WIFI_SCAN_IDLE);
}
