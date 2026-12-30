/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Opt-in SM8550 ADSP QSH Ambient Light Sensor (ALS) auto-brightness client over QRTR.
 * Controlled by boot-arg als=0|1|2 (default 0, completely disabled):
 *   als=0  disabled (zero QRTR port registration, zero ADSP traffic, servloc unchanged)
 *   als=1  observe ambient_light and report valid readings to the system on iPadOS 27
 *   als=2  closed loop on legacy targets only. iPadOS 27 treats it as als=1.
 * On iPadOS 27 only system brightness requests may control the display.
 *
 * iPadOS 27 only: qsh-ro=1 with als absent or zero subscribes to ambient_light
 * only when the existing DSP advertises svc 400. No sensor registry, FastRPC,
 * backlight control, HID publication, or raw payload logging on this path.
 *
 * NOTE: On sheng, ADSP SNS_CLIENT_SVC (400) may also require TFTP-over-QRTR (svc 4096) or
 * FastRPC sensorspd registry access (Phase 2) if ADSP does not advertise svc 400 after servloc. */
#include <stddef.h>
#include <stdint.h>
#include "QcomQrtr.h"
#include "QcomQshAls.h"

#if defined(XNU_TARGET_OS_IOS) && XNU_TARGET_OS_IOS && \
    !(defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX) && \
    defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__) && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ >= 270000 && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ < 280000
#define SHENG_TABLET_ALS 1
#else
#define SHENG_TABLET_ALS 0
#endif

/* [0] mode (0 off, 1 observe, 2 active, 3 QRTR-only diagnostic), [1] stage (0 idle, 1 hooked, 2 svc400 seen, 3 suid req sent,
 *     4 suid found, 5 enabled, 6 streaming, <0 error), [2] remote node, [3] remote port,
 * [4] rx indications, [5] parse errors, [6] samples accepted, [7] tx requests,
 * [8] last millilux, [9..11] reserved on iPadOS 27 (legacy: filtered millinits, target nits and fades),
 * [12] suppressed samples (display off), [13] positive system requests, [14] display active, [15] tx errors. */
volatile int32_t native_als_stats[16];
/* [0] qmi resp count, [1] last qmi resp (result<<16|error), [2] als_suid.low lo32,
 * [3] als_suid.high lo32, [4] last ind src_suid.low lo32, [5] suid mismatch count,
 * [6] total sub-events seen, [7] last error event code, [8..15] ring of last 8 msg_ids. */
volatile uint32_t native_als_ev_stats[16];
char native_als_pkt_log[640];
#if !SHENG_TABLET_ALS
static uint32_t gAlsPktPos;
static uint32_t gAlsPktCount;
#endif

extern int PE_parse_boot_argn(const char *arg_string, void *arg_ptr, int max_arg) __attribute__((weak_import));
extern int sheng_qrtr_register_port(uint32_t service, uint32_t instance, uint32_t port, QcomQrtrReceive receive, void *context);
extern int sheng_qrtr_send_data(uint32_t from_port, uint32_t node, uint32_t port, const uint8_t *data, uint32_t length);
extern void sheng_qrtr_set_service_hook(QcomQrtrServiceEvent hook, void *context);
#if !SHENG_TABLET_ALS
extern void sheng_backlight_set_als(int32_t nits_16_16) __attribute__((weak_import));
extern uint64_t sheng_als_now_ms(void) __attribute__((weak_import));
#endif
#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
extern int sheng_als_hid_active(void) __attribute__((weak_import));
extern void sheng_als_hid_report_lux(uint32_t mlux) __attribute__((weak_import));
#endif

#define SHENG_ALS_CLIENT_PORT 0x4001u
#define SHENG_ALS_DATA_TYPE   "ambient_light"

typedef struct {
    uint32_t mode;
    uint32_t remote_node;
    uint32_t remote_port;
    uint16_t txn;
    uint8_t svc_up;
    uint8_t suid_req_sent;
    uint8_t has_suid;
    uint8_t sensor_enabled;
    QshSuid als_suid;
    volatile uint32_t display_active;
#if !SHENG_TABLET_ALS
    ShengAlsController ctrl;
    volatile uint32_t manual_seq;
    volatile int32_t manual_nits;
    uint32_t seen_manual_seq;
#endif
} ShengAlsState;

static ShengAlsState gAls;

#if SHENG_TABLET_ALS
enum { kQrtrOnly = 3 }; /* internal only, never accepted through als= */
static uint32_t gAlsInstance;
/* Upper word invalidates in-flight reports across screen/link transitions.
 * Low word is millilux + 1. A real zero must not mean "sensor missing". */
static uint64_t gAlsReading;
extern void sheng_tablet_als_changed(void);
uint32_t sheng_tablet_als_reading(void);
uint32_t sheng_tablet_als_reading(void)
{
    return (uint32_t)__atomic_load_n(&gAlsReading, __ATOMIC_ACQUIRE);
}

static void clear_reading(void)
{
    uint64_t old = __atomic_load_n(&gAlsReading, __ATOMIC_ACQUIRE);
    while (!__atomic_compare_exchange_n(&gAlsReading, &old, (old | 0xffffffffull) + 1ull,
                                         0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {}
    if ((uint32_t)old) sheng_tablet_als_changed();
}
void sheng_als_link_down(void);
void sheng_als_link_down(void)
{
    if (!gAls.mode || !gAls.svc_up) return;
    clear_reading();
    gAls.svc_up = gAls.suid_req_sent = gAls.has_suid = gAls.sensor_enabled = 0u;
    gAls.als_suid = (QshSuid){0};
    native_als_stats[1] = 1;
    native_als_stats[2] = native_als_stats[3] = native_als_stats[8] = -1;
    native_als_stats[9] = native_als_stats[10] = 0;
}
#else

static void pkt_put_ch(char c)
{
    if (gAlsPktPos + 1u < sizeof(native_als_pkt_log)) {
        native_als_pkt_log[gAlsPktPos++] = c;
        native_als_pkt_log[gAlsPktPos] = '\0';
    }
}

static void pkt_put_dec(uint32_t v)
{
    char tmp[12];
    unsigned n = 0;
    if (v == 0u) { pkt_put_ch('0'); return; }
    while (v > 0u && n < sizeof tmp) { tmp[n++] = (char)('0' + (v % 10u)); v /= 10u; }
    while (n > 0u) pkt_put_ch(tmp[--n]);
}

static void pkt_put_hex32(uint32_t v)
{
    static const char hex[] = "0123456789abcdef";
    for (int i = 28; i >= 0; i -= 4) pkt_put_ch(hex[(v >> i) & 0xfu]);
}

static void pkt_put_hex_bytes(const uint8_t *p, uint32_t n)
{
    static const char hex[] = "0123456789abcdef";
    for (uint32_t i = 0; i < n; i++) {
        pkt_put_ch(hex[p[i] >> 4]);
        pkt_put_ch(hex[p[i] & 0xfu]);
    }
}

static void pkt_log_event(uint32_t msg_id, uint32_t src_lo, uint32_t plen, const uint8_t *pay)
{
    if (gAlsPktCount >= 16u || gAlsPktPos + 48u >= sizeof(native_als_pkt_log)) return;
    if (gAlsPktCount > 0u) pkt_put_ch(' ');
    pkt_put_dec(msg_id);
    pkt_put_ch(':');
    pkt_put_hex32(src_lo);
    pkt_put_ch(':');
    pkt_put_dec(plen);
    pkt_put_ch(':');
    const uint32_t cpy = plen < 12u ? plen : 12u;
    pkt_put_hex_bytes(pay, cpy);
    gAlsPktCount++;
}

#endif

static int str_eq(const char *a, const char *b)
{
    while (*a && *b) {
        if (*a != *b) return 0;
        ++a;
        ++b;
    }
    return *a == *b;
}

#if !SHENG_TABLET_ALS
static uint64_t now_ms(void)
{
    return &sheng_als_now_ms ? sheng_als_now_ms() : 0u;
}
#endif

static int send_pb(const uint8_t *pb, size_t pb_len)
{
    uint8_t qmi[384];
    if (!gAls.svc_up || !pb || !pb_len || pb_len > 360u) return -1;
    const size_t qlen = qsh_qmi_encode_sns_req(qmi, sizeof qmi, ++gAls.txn, pb, (uint16_t)pb_len);
    if (!qlen) {
        native_als_stats[15]++;
        return -1;
    }
    if (sheng_qrtr_send_data(SHENG_ALS_CLIENT_PORT, gAls.remote_node, gAls.remote_port, qmi, (uint32_t)qlen) != 0) {
        native_als_stats[15]++;
        return -1;
    }
    native_als_stats[7]++;
    return 0;
}

static void send_suid_lookup(void)
{
    uint8_t pb[160];
    const size_t n =
#if SHENG_TABLET_ALS
        /* QcomQshSensors 6fd6328 (BSD-2-Clause-Patent), SensorsSsc.c: APSS.
         * Retain the tablet's NO_WAKEUP policy for this measurement. */
        gAls.mode == kQrtrOnly ?
            qsh_pb_encode_suid_lookup_ex(pb, sizeof pb, SHENG_ALS_DATA_TYPE, 1,
                                         QSH_CLIENT_PROC_APSS, QSH_DELIVERY_NO_WAKEUP) :
#endif
            qsh_pb_encode_suid_lookup(pb, sizeof pb, SHENG_ALS_DATA_TYPE);
    if (!n || send_pb(pb, n) != 0) {
        native_als_stats[1] = -3;
        return;
    }
    gAls.suid_req_sent = 1;
    native_als_stats[1] = 3;
}

static void send_enable(void)
{
    uint8_t pb[128];
    if (!gAls.svc_up || !gAls.has_suid || gAls.sensor_enabled) return;
    const size_t n =
#if SHENG_TABLET_ALS
        /* QcomQshSensors 6fd6328 (BSD-2-Clause-Patent), SensorsSsc.c: APSS.
         * Retain the tablet's NO_WAKEUP policy for this measurement. */
        gAls.mode == kQrtrOnly ?
            qsh_pb_encode_client_req_ex(pb, sizeof pb, gAls.als_suid, QSH_MSGID_STD_ON_CHANGE_CFG,
                                        QSH_CLIENT_PROC_APSS, QSH_DELIVERY_NO_WAKEUP, NULL, 0u) :
#endif
            qsh_pb_encode_on_change_enable(pb, sizeof pb, gAls.als_suid);
    if (!n || send_pb(pb, n) != 0) {
        native_als_stats[1] = -5;
        return;
    }
    gAls.sensor_enabled = 1;
    native_als_stats[1] = 5;
}

/* Keep the sensor stream alive under APSS NO_WAKEUP delivery when the panel turns off so
 * ALS resumes immediately on wake without a separate ADSP-thread timer or polling loop. */

static void als_receive(void *ctx, QcomQrtr *q, uint32_t port, uint32_t node, uint32_t from_port,
                        const uint8_t *data, uint32_t length)
{
    (void)ctx;
    (void)q;
    (void)port;
    (void)node;
    (void)from_port;
    if (!gAls.mode || !data || !length) return;
#if SHENG_TABLET_ALS
    uint64_t reading = __atomic_load_n(&gAlsReading, __ATOMIC_ACQUIRE);
    if (!gAls.svc_up || !gAls.suid_req_sent ||
        port != SHENG_ALS_CLIENT_PORT || node != gAls.remote_node || from_port != gAls.remote_port ||
        length < 7u || length != 7u + (uint32_t)qsh_rd16(data + 5) ||
        (data[0] == QSH_QMI_TYPE_RESP && (qsh_rd16(data + 3) != QSH_SNS_CLIENT_REQ_MSG ||
                                          qsh_rd16(data + 1) != gAls.txn))) return;
#endif
    if (data[0] == QSH_QMI_TYPE_RESP) {
        uint32_t res_err = 0;
        native_als_ev_stats[0] = native_als_ev_stats[0] + 1u;
        if (qsh_qmi_extract_resp_err(data, length, &res_err) == 0) {
            native_als_ev_stats[1] = res_err;
#if SHENG_TABLET_ALS
            if (res_err) {
                clear_reading();
                gAls.suid_req_sent = gAls.sensor_enabled = 0u;
                native_als_stats[1] = -6;
                native_als_stats[8] = -1;
                native_als_stats[9] = native_als_stats[10] = 0;
            }
#endif
        }
        return;
    }
    if (data[0] != QSH_QMI_TYPE_IND) return;

    const uint8_t *pb = NULL;
    size_t pb_len = 0;
    uint64_t client_id = 0;
    if (qsh_qmi_extract_ind_pb(data, length, &client_id, &pb, &pb_len) != 0) {
        native_als_stats[5]++;
        return;
    }
    native_als_stats[4]++;

    QshEventParsed ev;
    if (qsh_pb_parse_client_event(pb, pb_len, &ev) != 0) {
        native_als_stats[5]++;
        return;
    }
#if SHENG_TABLET_ALS
    /* Accept exactly one lookup result for this session, then only samples
     * from its SUID. Never turn off a good subscription on a late reply. */
    if (ev.has_suid_resp && (gAls.has_suid || ev.has_sensor_data || ev.error_code ||
        ev.src_suid.low != QSH_SUID_LOOKUP_LOW || ev.src_suid.high != QSH_SUID_LOOKUP_HIGH ||
        (ev.found_suid.low == QSH_SUID_LOOKUP_LOW && ev.found_suid.high == QSH_SUID_LOOKUP_HIGH))) return;
    if (ev.has_sensor_data && (!gAls.sensor_enabled || ev.error_code || ev.accuracy > 3u)) return;
#endif
    native_als_ev_stats[4] = (uint32_t)ev.src_suid.low;
    if (ev.error_code) native_als_ev_stats[7] = ev.error_code;
    const uint32_t rec = ev.ev_count < 8u ? ev.ev_count : 8u;
    for (uint32_t i = 0; i < rec; i++) {
        const uint32_t seq = native_als_ev_stats[6];
        native_als_ev_stats[8u + (seq & 7u)] = ev.ev_msg_ids[i];
        native_als_ev_stats[6] = seq + 1u;
#if !SHENG_TABLET_ALS
        pkt_log_event(ev.ev_msg_ids[i], (uint32_t)ev.src_suid.low, ev.ev_plens[i], ev.ev_pay[i]);
#endif
    }

    const int active = __atomic_load_n(&gAls.display_active, __ATOMIC_ACQUIRE) != 0u;
#if !SHENG_TABLET_ALS
    const uint32_t mseq = __atomic_load_n(&gAls.manual_seq, __ATOMIC_ACQUIRE);
    if (mseq != gAls.seen_manual_seq) {
        gAls.seen_manual_seq = mseq;
        const int32_t mn = __atomic_load_n(&gAls.manual_nits, __ATOMIC_RELAXED);
        sheng_als_ctrl_manual(&gAls.ctrl, mn, now_ms());
    }

    gAls.ctrl.display_active = (uint8_t)active;
#endif

    if (ev.has_suid_resp && str_eq(ev.suid_data_type, SHENG_ALS_DATA_TYPE)) {
        native_als_ev_stats[2] = (uint32_t)ev.found_suid.low;
        native_als_ev_stats[3] = (uint32_t)ev.found_suid.high;
        if (ev.found_suid.low == 0u && ev.found_suid.high == 0u) return;
        gAls.als_suid = ev.found_suid;
        gAls.has_suid = 1;
        native_als_stats[1] = 4;
        send_enable();
        return;
    }

    if (ev.has_sensor_data && ev.data_count >= 1u && gAls.has_suid && !qsh_suid_eq(ev.src_suid, gAls.als_suid)) {
        native_als_ev_stats[5] = native_als_ev_stats[5] + 1u;
        return;
    }
    if (ev.has_sensor_data && ev.data_count >= 1u && gAls.has_suid && qsh_suid_eq(ev.src_suid, gAls.als_suid)) {
        if (!active) {
            native_als_stats[12]++;
            return;
        }
#if SHENG_TABLET_ALS
        /* An absent/unreliable status or a saturated float must never be
         * treated as sunlight. 0 lux with a reliable status is real darkness.
         * Positive IEEE-754 values sort in unsigned order (100000.f below). */
        if (gAls.mode != kQrtrOnly && (!ev.accuracy || ev.data_bits[0] > 0x47c35000u)) {
            native_als_stats[5]++;
            clear_reading();
            return;
        }
#endif
        uint32_t mlux = 0;
        if (!qsh_f32_bits_to_millilux(ev.data_bits[0], &mlux)) {
            native_als_stats[5]++;
            return;
        }
        native_als_stats[1] = 6;
        native_als_stats[6]++;
        native_als_stats[8] = (int32_t)mlux;
#if SHENG_TABLET_ALS
        const uint64_t next = (reading & 0xffffffff00000000ull) | (mlux + 1u);
        if (gAls.mode == 1u && __atomic_compare_exchange_n(&gAlsReading, &reading, next,
                0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) sheng_tablet_als_changed();
        return; /* System policy owns brightness, even if no HID client is present. */
#else
#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
        if (&sheng_als_hid_report_lux) sheng_als_hid_report_lux(mlux);
#endif

        int32_t target_16_16 = 0;
        const int update = sheng_als_ctrl_sample(&gAls.ctrl, mlux, now_ms(), &target_16_16);
        native_als_stats[9] = (int32_t)gAls.ctrl.smoothed_mnits;
#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX
        const int hid_owned = (&sheng_als_hid_active && sheng_als_hid_active());
#else
        const int hid_owned = 0;  // The macOS-only HID observer does not own the panel.
#endif
        if (update) {
            native_als_stats[10] = (int32_t)((uint32_t)target_16_16 >> 16);
            if (gAls.mode == 2u && !hid_owned && &sheng_backlight_set_als && gAls.ctrl.display_active) {
                sheng_backlight_set_als(target_16_16);
                native_als_stats[11]++;
            }
        }
#endif
    }
}

static void als_service_event(void *ctx, QcomQrtr *q, uint32_t service, uint32_t instance,
                              uint32_t node, uint32_t port, int added)
{
    (void)ctx;
    (void)q;
    (void)instance;
#if SHENG_TABLET_ALS
    if (gAls.svc_up && node == gAls.remote_node && port == gAls.remote_port &&
        (!added || service != QSH_SNS_CLIENT_SVC_ID || instance != gAlsInstance ||
         (gAls.mode != kQrtrOnly && native_als_stats[1] < 0))) {
        sheng_als_link_down();
    }
#endif
    if (!gAls.mode || service != QSH_SNS_CLIENT_SVC_ID) return;
#if SHENG_TABLET_ALS
    if (!added || !q || !node || node == q->local_node || node == QCOM_QRTR_NODE_BROADCAST ||
        !port || port >= QCOM_QRTR_PORT_CTRL || gAls.svc_up) return;
    gAlsInstance = instance;
#else
    if (!added) {
        gAls.svc_up = 0;
        gAls.suid_req_sent = 0;
        gAls.has_suid = 0;
        gAls.sensor_enabled = 0;
        native_als_stats[1] = 1;
        native_als_stats[2] = -1;
        native_als_stats[3] = -1;
        return;
    }
    if (gAls.svc_up && gAls.remote_node == node && gAls.remote_port == port) return;
#endif
    gAls.remote_node = node;
    gAls.remote_port = port;
    gAls.svc_up = 1;
    gAls.suid_req_sent = 0;
    gAls.has_suid = 0;
    gAls.sensor_enabled = 0;
    native_als_stats[1] = 2;
    native_als_stats[2] = (int32_t)node;
    native_als_stats[3] = (int32_t)port;
    send_suid_lookup();
}

int sheng_als_enabled(void)
{
#if SHENG_TABLET_ALS
    /* Both callers in ShengQrtr.c use this predicate to enable sensor_pd
     * registry access, TFTP and FastRPC. Never request those in QRTR-only mode. */
    if (gAls.mode == kQrtrOnly) return 0;
#endif
    return gAls.mode != 0u;
}

void sheng_als_notify_manual(int32_t nits_16_16)
{
    if (!__atomic_load_n(&gAls.mode, __ATOMIC_ACQUIRE)) return;
#if SHENG_TABLET_ALS
    (void)nits_16_16; /* The display work loop consumes the original B1 request. */
#else
    __atomic_store_n(&gAls.manual_nits, nits_16_16, __ATOMIC_RELAXED);
    __atomic_add_fetch(&gAls.manual_seq, 1u, __ATOMIC_RELEASE);
#endif
    native_als_stats[13]++;
}

#ifdef SHENG_RF01_MOTION
#include "ShengMotion.h"
#endif

void sheng_als_notify_display(int active)
{
#ifdef SHENG_RF01_MOTION
    sheng_motion_display(active);
#endif
    if (!__atomic_load_n(&gAls.mode, __ATOMIC_ACQUIRE)) return;
    const uint32_t next = active ? 1u : 0u;
    __atomic_store_n(&gAls.display_active, next, __ATOMIC_RELEASE);
#if SHENG_TABLET_ALS
    if (!next) clear_reading();
#endif
    native_als_stats[14] = (int32_t)next;
}

void sheng_als_attach(void)
{
    uint32_t mode = 0u;
    if (&PE_parse_boot_argn) PE_parse_boot_argn("als", &mode, (int)sizeof mode);
#if SHENG_TABLET_ALS
    uint32_t observe = 0u;
    if (&PE_parse_boot_argn) PE_parse_boot_argn("qsh-ro", &observe, (int)sizeof observe);
    if (observe) {
        /* A conflicting or invalid request must not select a DMA-backed mode. */
        mode = observe == 1u && !mode ? kQrtrOnly : 0u;
    } else if (mode == 2u) {
        mode = 1u; /* Older loader arguments cannot restore the panel writer. */
    } else if (mode > 2u) {
        mode = 0u;
    }
    clear_reading();
#else
    if (mode > 2u) mode = 0u;
#endif
    gAls = (ShengAlsState){0};
    gAls.display_active = 1u;
#if !SHENG_TABLET_ALS
    sheng_als_ctrl_init(&gAls.ctrl);
#endif
    __atomic_store_n(&gAls.mode, mode, __ATOMIC_RELEASE);
    native_als_stats[0] = (int32_t)mode;
    native_als_stats[2] = -1;
    native_als_stats[3] = -1;
    native_als_stats[14] = 1;
    for (unsigned i = 0; i < 16u; ++i) native_als_ev_stats[i] = 0u;
#if !SHENG_TABLET_ALS
    gAlsPktPos = 0u;
    gAlsPktCount = 0u;
    native_als_pkt_log[0] = '\0';
#endif
    if (!mode) return;
#if SHENG_TABLET_ALS
    native_als_stats[8] = -1;
#endif

    if (sheng_qrtr_register_port(0u, 0u, SHENG_ALS_CLIENT_PORT, als_receive, NULL) != 0) {
        native_als_stats[1] = -1;
        __atomic_store_n(&gAls.mode, 0u, __ATOMIC_RELEASE);
        return;
    }
    sheng_qrtr_set_service_hook(als_service_event, NULL);
    native_als_stats[1] = 1;
}
