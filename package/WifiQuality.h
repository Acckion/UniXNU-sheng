// SPDX-License-Identifier: BSD-2-Clause-Patent
// Link Quality Metric (LQM) mapping for XNU's bsd/net/if_private.h IFNET_LQM_THRESH_* buckets.
// Host-tested by package/tests/wifi_link_host.c.
#ifndef SHENG_WIFI_QUALITY_H
#define SHENG_WIFI_QUALITY_H

#define SHENG_WIFI_LQM_OFF              (-2)
#define SHENG_WIFI_LQM_UNKNOWN          (-1)
#define SHENG_WIFI_LQM_MINIMALLY_VIABLE 20
#define SHENG_WIFI_LQM_POOR             50
#define SHENG_WIFI_LQM_GOOD             100

// RSSI cutoffs are estimates. A quiet, associated station with no RSSI sample is UNKNOWN, not OFF.
// Never infer ABORT from signal alone: it would forcibly close TCP sockets.
static inline int sheng_wifi_link_quality(int powered, int linked, int station_up, int dbm)
{
    if (!powered || !linked || !station_up) {
        return SHENG_WIFI_LQM_OFF;
    }
    if (dbm >= 0 || dbm <= -127) {
        return SHENG_WIFI_LQM_UNKNOWN;
    }
    if (dbm >= -72) {
        return SHENG_WIFI_LQM_GOOD;
    }
    if (dbm >= -82) {
        return SHENG_WIFI_LQM_POOR;
    }
    return SHENG_WIFI_LQM_MINIMALLY_VIABLE;
}

#endif
