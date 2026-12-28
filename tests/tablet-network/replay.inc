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
    on_scan_done(1);
    on_scan_done(1);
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
    on_scan_done(1);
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
    on_scan_done(1);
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
    on_scan_done(1);
    nowMs += 15000;
    tabletDisplayPower(false);
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_CACHED && tabletState.sleep_scans_suppressed);
    tabletCachedDone(nullptr, lastTimer);
    tabletDisplayPower(true);
    assert(tabletRequestScan(1,nullptr,0,nullptr,0,radio,1) == 0 && tabletState.scan == WIFI_SCAN_CACHED);
    tabletCachedDone(nullptr, lastTimer);
    nowMs += 61000;
    assert(scan(1) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    on_scan_done(1);
    assert(!locked && tabletState.scan == WIFI_SCAN_IDLE);
}

// The actual Ath12kWifi callback is the sole source of the scan outcome.
// Supply only invented records to the real sheng state transitions.
static void testScanOutcomes() {
    const decltype(nw_wifi_events::scan_done) complete = on_scan_done;
    auto start = [](bool up) {
        tabletRadioPower(false);
        tabletRadioPower(true);
        nowMs += 62000;
        numBss = 1;
        records[0].age_ms = 1;
        radio.state = NW_STA_IDLE;
        if (up) {
            beginJoin();
            radio.state = NW_STA_UP;
            on_connect_done(NW_RES_OK);
            nowMs += 65000;
        }
    };
    auto scan = [](uint32_t kind, uint32_t save, uint32_t channel = 2462) {
        return tabletRequestScan(kind, nullptr, 0, &channel, 1, radio, save);
    };
    // Passive disconnected, same-channel connected, power-save and max PS.
    for (int mode = 0; mode < 4; ++mode) {
        for (int result : {0, 1}) {
            start(mode != 0);
            const unsigned events = wirelessEvents;
            assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
            assert(!tabletLastScanMs && !tabletState.last_hw_scan_done_ms);
            nowMs += 230;
            complete(result);
            complete(!result);
            assert(wirelessEvents == events + 1 && tabletState.scan == WIFI_SCAN_IDLE);
            assert(!!tabletLastScanMs == !!result && !!tabletState.last_hw_scan_done_ms == !!result);
            nowMs += 10;
            const int previous = numScans;
            assert(scan(mode ? 1u : 2u, mode > 1 ? mode-1 : 0) == 0);
            if (result) {
                assert(numScans == previous && tabletState.scan == WIFI_SCAN_CACHED);
                complete(0);
                assert(wirelessEvents == events + 1 && tabletState.scan == WIFI_SCAN_CACHED);
                tabletCachedDone(nullptr, lastTimer);
            } else {
                assert(numScans == previous + 1 && tabletState.scan == WIFI_SCAN_ON_AIR);
                complete(1);
            }
            assert(wirelessEvents == events + 2 && tabletState.scan == WIFI_SCAN_IDLE);
        }
    }
    // A failed second scan cannot invalidate a previously confirmed channel.
    start(true);
    uint32_t mhz = 2412;
    assert(tabletRequestScan(1, nullptr, 0, &mhz, 1, radio, 0) == 0);
    mhz = 2462;
    complete(1);
    const auto good = tabletState.last_hw_scan_done_ms;
    const auto goodStart = tabletLastScanMs;
    nowMs += 40;
    assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    complete(0);
    assert(good && tabletState.last_hw_scan_done_ms == good && tabletLastScanMs == goodStart);
    assert(scan(1, 0, 2412) == 0 && tabletState.scan == WIFI_SCAN_CACHED);
    tabletCachedDone(nullptr, lastTimer);
    assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    tabletCancelScan();
    const unsigned afterCancel = wirelessEvents;
    complete(0);
    assert(wirelessEvents == afterCancel && tabletState.last_hw_scan_done_ms == good);
    // The watchdog releases the wait without extending any freshness window.
    start(true);
    assert(scan(1, 0) == 0);
    nowMs += 22000;
    tabletScanTick();
    const unsigned afterTimeout = wirelessEvents;
    complete(1);
    assert(!tabletLastScanMs && !tabletState.last_hw_scan_done_ms && wirelessEvents == afterTimeout);
    assert(scan(1, 1) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    tabletClearScanCache();
    complete(1);
    assert(!tabletLastScanMs && !tabletState.last_hw_scan_done_ms);
    scanError = -1;
    assert(scan(1, 0) == ENETDOWN && !tabletAirRequest.pending && !tabletLastScanMs);
    scanError = 0;
    // The radio can be back before nw_mainline_run acknowledges the
    // cancellation. Do not let that untagged callback finish a new scan.
    for (int i = 0; i < 32; ++i) {
        start(false);
        numBss = 0;
        const unsigned before = wirelessEvents;
        assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
        if (i & 1) tabletCancelScan();
        tabletDisconnect();
        tabletRadioPower(false);
        tabletRadioPower(true);
        tabletTeardownDone();
        assert(wirelessEvents == before + 1 && scan(1, 0) == EBUSY);
        complete(0);
        assert(wirelessEvents == before + 1 && !tabletLastScanMs);
        assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
        complete(1);
        assert(wirelessEvents == before + 2 && tabletLastScanMs);
    }
    // If the old acknowledgement is lost, the drain must still be bounded.
    start(false);
    numBss = 0;
    assert(scan(1, 0) == 0);
    tabletRadioPower(false);
    tabletRadioPower(true);
    nowMs += 21999;
    assert(scan(1, 0) == EBUSY);
    ++nowMs;
    assert(scan(1, 0) == 0 && tabletState.scan == WIFI_SCAN_ON_AIR);
    complete(1);
    // A completion may arrive during submission. It must see a complete
    // request and cannot be overwritten on return from the transport.
    for (int result : {0, 1}) {
        start(true);
        inlineCompletion = complete;
        inlineStatus = result;
        const unsigned before = wirelessEvents;
        assert(scan(1, 0) == 0 && !tabletAirRequest.pending);
        inlineCompletion = nullptr;
        assert(wirelessEvents == before + 1 && tabletState.scan == WIFI_SCAN_IDLE);
        assert(!!tabletLastScanMs == !!result && !!tabletState.last_hw_scan_done_ms == !!result);
    }
    assert(!locked);
}
