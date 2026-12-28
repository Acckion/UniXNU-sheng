// SPDX-License-Identifier: BSD-2-Clause-Patent
// iPadOS 27 station adapter. The SM8550 phone and tablet share control states,
// while Ath12kWifi on sheng owns packet I/O, radio power and scan submission.
// Keep callbacks nonblocking. No driver, timer or event API runs under the lock.
static IOSimpleLock *tabletStateLock;
static WifiControlState tabletState;
static WifiScanDedup tabletSeen;
static WifiAppleEventFilter tabletFilter;
static thread_call_t tabletCacheCall;
static bool tabletScanSubmitting;
static constexpr uint32_t tabletScanLimitMs = 22000u;
static uint64_t tabletDrainUntil;
static uint64_t tabletLastScanMs;
// A successful submission can still time out or get cancelled by a join.
// Preserve the requested channels, never a pointer to the caller's stack.
static struct {
  uint64_t started;
  uint32_t generation, count;
  uint32_t channels[NW_WIFI_SCAN_FREQUENCIES_MAX];
  bool pending;
} tabletAirRequest;

static void tabletResetScanHistoryLocked() {
  tabletAirRequest.pending = false;
  tabletLastScanMs = 0;
  tabletState.last_hw_scan_done_ms = 0;
  memset(&tabletState.air, 0, sizeof tabletState.air);
}

struct TabletWifiLock {
  TabletWifiLock() { IOSimpleLockLock(tabletStateLock); }
  ~TabletWifiLock() { IOSimpleLockUnlock(tabletStateLock); }
  TabletWifiLock(const TabletWifiLock &) = delete;
  TabletWifiLock &operator=(const TabletWifiLock &) = delete;
};

static void tabletScanEvent(const WifiActions &action) {
  if (action.bits & WIFI_ACT_POST_SCAN_DONE) post_event(kEvScanDone, nullptr, 0);
}

static void tabletCachedDone(thread_call_param_t, thread_call_param_t value) {
  WifiActions action{};
  {
    TabletWifiLock guard;
    wifi_sm_on_cached_scan_timer(&tabletState, reinterpret_cast<uintptr_t>(value), &action);
    if (action.bits & WIFI_ACT_POST_SCAN_DONE) wifi_scan_dedup_reset(&tabletSeen);
  }
  tabletScanEvent(action);
}

static bool tabletStationInit() {
  static_assert(sizeof(uintptr_t) == sizeof(uint64_t), "scan generation");
  static_assert(sizeof(WifiAppleRssiBounds) == 16 && sizeof(WifiAppleEventFilter) == 33, "station requests");
  if (!tabletStateLock) tabletStateLock = IOSimpleLockAlloc();
  if (!tabletStateLock) return false;
  wifi_sm_init(&tabletState, false);
  tabletState.active_assoc_power_gen = tabletState.power_gen;
  tabletState.allow_auto_reconnect = true;
  if (!tabletCacheCall) tabletCacheCall = thread_call_allocate(tabletCachedDone, nullptr);
  return true;
}

static void tabletSetFilter(const WifiAppleEventFilter &filter) {
  // The Apple80211 kernel event channel is shared by all listeners. Store the
  // subscription as fuxi does, without dropping other listeners' link events.
  bool changed;
  {
    TabletWifiLock guard;
    changed = memcmp(&tabletFilter, &filter, sizeof filter) != 0;
    tabletFilter = filter;
  }
  if (changed) log(6, "wifi-net: event subscription %u, %u bits",
                   static_cast<unsigned>(filter.enable), wifi_proto_event_filter_popcount(&filter));
}

static void tabletDisplayPower(bool on) {
  TabletWifiLock guard;
  wifi_sm_set_display_power(&tabletState, on);
}

static void tabletRadioPower(bool on) {
  WifiActions action{}, finished{};
  const uint64_t now = continuous_ms();
  {
    TabletWifiLock guard;
    // nw_wifi_power queues an untagged cancellation for nw_mainline_run.
    // Preserve that drain across the next power-on, including sleep/wake.
    if (tabletState.scan == WIFI_SCAN_ON_AIR) tabletDrainUntil = now + tabletScanLimitMs;
    wifi_sm_power_begin(&tabletState, on, false, now, &action, nullptr);
    wifi_sm_power_finish(&tabletState, on, &finished);
    tabletState.active_assoc_power_gen = tabletState.power_gen;
    tabletState.allow_auto_reconnect = on;
    tabletResetScanHistoryLocked();
    wifi_scan_dedup_reset(&tabletSeen);
  }
  // sheng already emits the power event, link down and association result.
  tabletScanEvent(action);
}

static void tabletDisconnect() {
  TabletWifiLock guard;
  WifiActions ignored{};
  wifi_sm_disconnect_begin(&tabletState, &ignored, nullptr);
  tabletResetScanHistoryLocked();
}

static void tabletTeardownDone() {
  TabletWifiLock guard;
  wifi_sm_disconnect_finish(&tabletState, tabletState.assoc_gen);
}

static bool tabletJoining(bool modern, uint32_t &generation) {
  WifiActions action{};
  const uint64_t now = continuous_ms();
  {
    TabletWifiLock guard;
    // Link management only. The existing sheng request/driver path retains all
    // negotiated parameters and is the sole source of association outcomes.
    if (wifi_sm_join_begin(&tabletState, modern, false, 0, 0, true, now, &action, &generation))
      return false;
  }
  tabletScanEvent(action);
  return true;
}

static bool tabletSubmitFailed(uint32_t generation) {
  TabletWifiLock guard;
  if (tabletState.assoc_gen != generation || tabletState.link != WIFI_LINK_JOINING) return false;
  wifi_sm_join_submit_failed(&tabletState, generation);
  return true;
}

static bool tabletLinkComplete(int result, const nw_wifi_status &raw) {
  const uint64_t now = continuous_ms();
  const WifiAssocCode code = result == NW_RES_OK ? WIFI_ASSOC_OK :
      result == NW_RES_TIMEOUT ? WIFI_ASSOC_TIMEOUT :
      result == NW_RES_BAD_KEY ? WIFI_ASSOC_BAD_KEY : WIFI_ASSOC_FAILED;
  WifiActions action{};
  TabletWifiLock guard;
  // A failed request clears station state before notifying this driver.
  if (result != NW_RES_OK && raw.state == NW_STA_UP) return false;
  wifi_sm_on_connect_done(&tabletState, code, raw.state == NW_STA_UP, raw.signal_dbm, now, &action);
  return (action.bits & (WIFI_ACT_POST_LINK_UP | WIFI_ACT_POST_IF_LINK_DOWN)) != 0;
}

static bool tabletLinkLost(int reason) {
  WifiActions action{};
  TabletWifiLock guard;
  wifi_sm_on_link_lost(&tabletState, reason, &action);
  if (!(action.bits & WIFI_ACT_POST_LINK_DOWN)) return false;
  tabletResetScanHistoryLocked();
  return true;
}

static void tabletAirDone(bool success) {
  const uint64_t now = continuous_ms();
  WifiActions action{};
  {
    TabletWifiLock guard;
    tabletDrainUntil = 0;
    const bool active = tabletState.radio == WIFI_RADIO_ON && tabletState.scan == WIFI_SCAN_ON_AIR &&
                        tabletState.active_scan_power_gen == tabletState.power_gen;
    if (active && (!success || !tabletAirRequest.pending || tabletAirRequest.generation != tabletState.scan_gen)) {
      // End the current wait once, without extending any scan cooldown.
      wifi_sm_abort_scan(&tabletState, &action);
    } else {
      // The shared state machine also filters stale completions after an
      // abort, a radio change or a new cache timer.
      wifi_sm_on_hw_scan_done(&tabletState, now, &action);
      if (action.bits & WIFI_ACT_POST_SCAN_DONE) {
        tabletLastScanMs = tabletAirRequest.started;
        if (tabletAirRequest.count)
          sheng_wifi_air_mark(&tabletState.air, tabletAirRequest.channels, tabletAirRequest.count, tabletLastScanMs);
      }
    }
    if (action.bits & WIFI_ACT_POST_SCAN_DONE) {
      tabletAirRequest.pending = false;
      wifi_scan_dedup_reset(&tabletSeen);
    }
  }
  tabletScanEvent(action);
}

static void tabletCancelScan() {
  const uint64_t now = continuous_ms();
  WifiActions action{};
  {
    TabletWifiLock guard;
    // The station ABI does not identify a hardware completion by generation.
    // Do not replace an aborted in-flight scan before its callback drains.
    if (tabletState.scan == WIFI_SCAN_ON_AIR) tabletDrainUntil = now + tabletScanLimitMs;
    wifi_sm_abort_scan(&tabletState, &action);
    tabletAirRequest.pending = false;
    wifi_scan_dedup_reset(&tabletSeen);
  }
  tabletScanEvent(action);
}

static void tabletClearScanCache() {
  const uint64_t now = continuous_ms();
  TabletWifiLock guard;
  wifi_sm_clear_cache(&tabletState, now);
  tabletResetScanHistoryLocked();
  wifi_scan_dedup_reset(&tabletSeen);
}

static bool tabletHasFreshBss(uint64_t now) {
  nw_bss_info info{};
  const int n = nw_wifi_bss_count();
  for (int i = 0; i < n; ++i) {
    if (nw_wifi_bss_get(i, &info)) continue;
    TabletWifiLock guard;
    if (!wifi_sm_is_bss_stale(&tabletState, info.age_ms, now)) return true;
  }
  return false;
}

static int tabletNextBss(nw_bss_info &info) {
  const int count = nw_wifi_bss_count();
  for (;;) {
    uint32_t cursor, gen, power;
    uint64_t cleared;
    {
      TabletWifiLock guard;
      if (tabletState.radio != WIFI_RADIO_ON) return ENETDOWN;
      cursor = tabletState.scan_cursor;
      gen = tabletState.scan_gen;
      power = tabletState.power_gen;
      cleared = tabletState.cache_cleared_ms;
      if (count <= 0 || cursor >= static_cast<unsigned>(count)) {
        tabletState.scan_cursor = 0;
        wifi_scan_dedup_reset(&tabletSeen);
        return EIO;
      }
      ++tabletState.scan_cursor;
    }
    if (nw_wifi_bss_get(static_cast<int>(cursor), &info)) continue;
    const uint64_t now = continuous_ms();
    TabletWifiLock guard;
    if (gen != tabletState.scan_gen || power != tabletState.power_gen ||
        cleared != tabletState.cache_cleared_ms) return EIO;
    if (wifi_sm_is_bss_stale(&tabletState, info.age_ms, now) ||
        wifi_scan_dedup_seen_or_add(&tabletSeen, info.bssid)) continue;
    return 0;
  }
}

static int tabletRequestScan(uint32_t kind, const uint8_t *name, uint32_t length, const uint32_t *mhz,
                             uint32_t count, const nw_wifi_status &raw, uint32_t powerSave) {
  if (length > 32 || (length && !name) || count > NW_WIFI_SCAN_FREQUENCIES_MAX || (count && !mhz)) return EINVAL;
  const uint64_t now = continuous_ms();
  const bool fresh = tabletHasFreshBss(now);
  // Keep the original request for the cache policy. A whole-band request
  // actually goes on the air on the 32 common frequencies.
  uint32_t fallback[FUXI_WIFI_SUPPORTED_CHANNEL_COUNT];
  static_assert(FUXI_WIFI_SUPPORTED_CHANNEL_COUNT <= NW_WIFI_SCAN_FREQUENCIES_MAX, "station scan capacity");
  const uint32_t *submitted = mhz;
  size_t submittedCount = count;
  if (!count) {
    const uint16_t *list = wifi_proto_supported_mhz(&submittedCount);
    for (size_t i = 0; i < submittedCount; ++i) fallback[i] = list[i];
    submitted = fallback;
  }
  bool air = false, merged = false;
  uint32_t generation;
  WifiActions action{};
  {
    TabletWifiLock guard;
    if (tabletScanSubmitting) return EBUSY;
    const bool draining = tabletDrainUntil && now < tabletDrainUntil;
    if (draining && !fresh) return EBUSY;
    const bool up = raw.state == NW_STA_UP;
    const bool throttle = up && (powerSave == 1u || powerSave == 2u) && tabletLastScanMs &&
                          now >= tabletLastScanMs && now - tabletLastScanMs < 60000u;
    const bool held = fresh && (kind == kScanTypeCached || throttle || draining);
    // An outstanding hardware scan owns its one completion. An overlapping
    // background request must not replace it with a cached timer.
    const bool running = tabletState.scan == WIFI_SCAN_ON_AIR;
    const int result = wifi_sm_scan_begin_ex(&tabletState, held || running, length != 0,
        kind == 2, !up && raw.state >= NW_STA_AUTH, up, fresh, mhz, count, now, &action, &air, &merged);
    if (result) return result == -1 ? ENETDOWN : EBUSY;
    wifi_scan_dedup_reset(&tabletSeen);
    generation = tabletState.scan_gen;
    if (air && !merged) {
      tabletAirRequest.generation = generation;
      tabletAirRequest.started = now;
      tabletAirRequest.count = kind == 2 ? 0 : static_cast<uint32_t>(submittedCount);
      if (tabletAirRequest.count)
        memcpy(tabletAirRequest.channels, submitted, tabletAirRequest.count * sizeof(*submitted));
      tabletAirRequest.pending = true;
    }
    tabletScanSubmitting = true;
  }
  int status = 0;
  if (air) {
    status = nw_wifi_scan_frequencies(length ? name : nullptr, length, submitted, submittedCount);
    if (status) {
      TabletWifiLock guard;
      if (generation == tabletState.scan_gen && tabletState.scan == WIFI_SCAN_ON_AIR) {
        wifi_sm_scan_on_air_result_ex(&tabletState, status, merged, submitted, submittedCount, now, false);
        if (!merged) tabletAirRequest.pending = false;
      } else tabletDrainUntil = 0;
    }
    if (!status) sheng_wifi_wake();
  } else if (action.bits & WIFI_ACT_SCHED_CACHED_TIMER) {
    auto token = reinterpret_cast<thread_call_param_t>(static_cast<uintptr_t>(action.cached_token));
    if (tabletCacheCall) {
      uint64_t deadline;
      clock_interval_to_deadline(action.cached_delay_ms, kMillisecondScale, &deadline);
      thread_call_enter1_delayed(tabletCacheCall, token, deadline);
    } else tabletCachedDone(nullptr, token);
  }
  {
    TabletWifiLock guard;
    tabletScanSubmitting = false;
  }
  return status ? ENETDOWN : 0;
}

static void tabletScanTick() {
  const uint64_t now = continuous_ms();
  WifiActions action{};
  {
    TabletWifiLock guard;
    const uint64_t lastSuccess = tabletState.last_hw_scan_done_ms;
    if (wifi_sm_on_scan_watchdog(&tabletState, now, tabletScanLimitMs, &action)) {
      tabletState.last_hw_scan_done_ms = lastSuccess;
      tabletAirRequest.pending = false;
      wifi_scan_dedup_reset(&tabletSeen);
    }
  }
  tabletScanEvent(action);
}
