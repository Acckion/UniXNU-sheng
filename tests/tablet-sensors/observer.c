/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Host-only end-to-end GLINK/QMI test. Actual sheng QRTR and ALS sources. */
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
#include "QcomQrtr.h"
#include "QcomQshAls.h"
#include "ShengAdsp.h"

static unsigned gChecks;
#define CHECK(x)                                                                                                       \
    do {                                                                                                               \
        ++gChecks;                                                                                                     \
        if (!(x)) {                                                                                                    \
            fprintf(stderr, "FAIL line %d %s\n", __LINE__, #x);                                                        \
            exit(1);                                                                                                   \
        }                                                                                                              \
    } while (0)
extern volatile int32_t native_als_stats[16];
extern volatile uint32_t native_als_ev_stats[16];
extern char native_als_pkt_log[640];
extern void sheng_qrtr_start(void);
extern QcomQrtr *sheng_qrtr_handle(void);
extern void sheng_als_notify_display(int);
extern void sheng_als_notify_manual(int32_t);
extern int sheng_als_enabled(void);
#define gQrtr (*sheng_qrtr_handle())

static int testLegacy, testRo;
static unsigned rpc, tftp, backlight, hid, rxchan, gTxCount, alsTx;
static uint8_t gLastTx[1400];
static uint32_t gLastTxLen;
static int refuse;
static ShengAdspClient chan;
static void *ctx;
struct ShengAdspChannel {
    int id;
};
static struct ShengAdspChannel wire;
int PE_parse_boot_argn(const char *key, void *out, int bytes)
{
    CHECK(bytes == 4);
    if (!strcmp(key, "als") && testLegacy != -1) {
        *(uint32_t *)out = (uint32_t)testLegacy;
        return 1;
    }
    if (!strcmp(key, "qsh-ro") && testRo != -1) {
        *(uint32_t *)out = (uint32_t)testRo;
        return 1;
    }
    return 0;
}
static int32_t lastTarget;
static unsigned cancelled;
void sheng_backlight_cancel_als(void) { cancelled++; }
void sheng_backlight_set_als(int32_t x)
{
    lastTarget = x;
    backlight++;
}
void sheng_tftp_attach(void)
{
    tftp++;
}
void sheng_fastrpc_start(void)
{
    rpc++;
}
int sheng_als_hid_active(void)
{
    return 0;
}
void sheng_als_hid_report_lux(uint32_t v)
{
    (void)v;
    hid++;
}
uint64_t sheng_als_now_ms(void)
{
    return 1000;
}
ShengAdspChannel *sheng_adsp_channel(const char *name, uint32_t size, uint32_t count, int initiator,
                                     const ShengAdspClient *client, void *opaque)
{
    CHECK(!strcmp(name, "IPCRTR") && size == 1200u && count == 8u && !initiator && client && client->state &&
          client->receive);
    chan = *client;
    ctx = opaque;
    rxchan++;
    return &wire;
}
int sheng_adsp_send(ShengAdspChannel *ch, const void *pkt, uint32_t n)
{
    CHECK(ch == &wire && n >= 32 && n <= 1200);
    memcpy(gLastTx, pkt, n);
    gLastTxLen = n;
    gTxCount++;
    if (qsh_rd32(gLastTx + 12) == 0x4001u) {
        alsTx++;
        if (refuse)
            return -1;
    }
    return 0;
}
static void inject(const uint8_t *p, uint32_t n)
{
    chan.receive(ctx, p, n);
}

/* Adapted from package/tests/qsh_als_host.c and qrtr_host.c. Packets
 * enter through the real registered GLINK receive callback. */
static void wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint32_t f32_bits(float f)
{
    union {
        float f;
        uint32_t u;
    } c;
    c.f = f;
    return c.u;
}

static void feed_ctrl(uint32_t type, uint32_t svc, uint32_t inst, uint32_t node, uint32_t port)
{
    uint8_t pkt[32 + 20];
    memset(pkt, 0, sizeof pkt);
    wr32(pkt + 0, 1u);
    wr32(pkt + 4, type);
    wr32(pkt + 8, node);
    wr32(pkt + 12, QCOM_QRTR_PORT_CTRL);
    wr32(pkt + 20, 20u);
    wr32(pkt + 24, 1u);
    wr32(pkt + 28, QCOM_QRTR_PORT_CTRL);
    wr32(pkt + 32, type);
    wr32(pkt + 36, svc);
    wr32(pkt + 40, inst);
    wr32(pkt + 44, node);
    wr32(pkt + 48, port);
    inject(pkt, sizeof pkt);
}

static void feed_ind_pb(uint32_t src_node, uint32_t src_port, const uint8_t *pb, size_t pb_len)
{
    uint8_t qmi[256];
    CHECK(pb_len <= sizeof qmi - 23);
    uint16_t tlv2_len = (uint16_t)(2u + pb_len);
    uint16_t msg_len = (uint16_t)(3u + 8u + 3u + tlv2_len);
    qmi[0] = QSH_QMI_TYPE_IND;
    qsh_wr16(qmi + 1, 1u);
    qsh_wr16(qmi + 3, QSH_SNS_CLIENT_REPORT_IND);
    qsh_wr16(qmi + 5, msg_len);
    qmi[7] = 0x01u;
    qsh_wr16(qmi + 8, 8u);
    wr32(qmi + 10, 0x11223344u);
    wr32(qmi + 14, 0x55667788u);
    qmi[18] = 0x02u;
    qsh_wr16(qmi + 19, tlv2_len);
    qsh_wr16(qmi + 21, (uint16_t)pb_len);
    memcpy(qmi + 23, pb, pb_len);

    uint32_t qlen = (uint32_t)(7u + msg_len);
    uint32_t padded = (qlen + 3u) & ~3u;
    uint8_t pkt[32 + 256];
    memset(pkt, 0, 32 + padded);
    wr32(pkt + 0, 1u);
    wr32(pkt + 4, QCOM_QRTR_DATA);
    wr32(pkt + 8, src_node);
    wr32(pkt + 12, src_port);
    wr32(pkt + 20, qlen);
    wr32(pkt + 24, 1u);
    wr32(pkt + 28, 0x4001u);
    memcpy(pkt + 32, qmi, qlen);
    inject(pkt, 32u + padded);
}

static size_t build_suid_event_pb(uint8_t *out, size_t cap, const char *dt, QshSuid found)
{
    uint8_t inner[64];
    qshpb_writer iw;
    size_t sm = 0;
    qshpb_writer_init(&iw, inner, sizeof inner);
    qshpb_put_bytes(&iw, 1u, (const uint8_t *)dt, strlen(dt));
    qshpb_submsg_begin(&iw, 2u, &sm);
    qshpb_put_fixed64(&iw, 1u, found.low);
    qshpb_put_fixed64(&iw, 2u, found.high);
    qshpb_submsg_end(&iw, sm);
    CHECK(iw.err == QSHPB_OK);

    qshpb_writer w;
    size_t m1 = 0, m2 = 0;
    qshpb_writer_init(&w, out, cap);
    qshpb_submsg_begin(&w, 1u, &m1);
    qshpb_put_fixed64(&w, 1u, QSH_SUID_LOOKUP_LOW);
    qshpb_put_fixed64(&w, 2u, QSH_SUID_LOOKUP_HIGH);
    qshpb_submsg_end(&w, m1);
    qshpb_submsg_begin(&w, 2u, &m2);
    qshpb_put_fixed32(&w, 1u, QSH_MSGID_SUID_EVENT);
    qshpb_put_bytes(&w, 3u, inner, iw.pos);
    qshpb_submsg_end(&w, m2);
    CHECK(w.err == QSHPB_OK);
    return w.pos;
}

static size_t build_als_event_pb(uint8_t *out, size_t cap, QshSuid src, uint32_t lux_bits, int packed)
{
    uint8_t inner[32];
    qshpb_writer iw;
    qshpb_writer_init(&iw, inner, sizeof inner);
    if (packed) {
        uint8_t fp[4];
        wr32(fp, lux_bits);
        qshpb_put_bytes(&iw, 1u, fp, 4u);
    } else {
        qshpb_put_fixed32(&iw, 1u, lux_bits);
    }
    qshpb_put_uint64(&iw, 2u, 3u);
    CHECK(iw.err == QSHPB_OK);

    qshpb_writer w;
    size_t m1 = 0, m2 = 0;
    qshpb_writer_init(&w, out, cap);
    qshpb_submsg_begin(&w, 1u, &m1);
    qshpb_put_fixed64(&w, 1u, src.low);
    qshpb_put_fixed64(&w, 2u, src.high);
    qshpb_submsg_end(&w, m1);
    qshpb_submsg_begin(&w, 2u, &m2);
    qshpb_put_fixed32(&w, 1u, QSH_MSGID_STD_SENSOR_EVENT);
    qshpb_put_bytes(&w, 3u, inner, iw.pos);
    qshpb_submsg_end(&w, m2);
    CHECK(w.err == QSHPB_OK);
    return w.pos;
}

static uint32_t request(uint8_t *out, uint16_t txn, const char *name, int with_offset, uint32_t offset)
{
    const uint32_t n = (uint32_t)strlen(name);
    uint8_t *p = out + 7;
    p[0] = 1;
    p[1] = (uint8_t)n;
    p[2] = 0;
    memcpy(p + 3, name, n);
    p += 3 + n;
    if (with_offset) {
        p[0] = 0x10;
        p[1] = 4;
        p[2] = 0;
        wr32(p + 3, offset);
        p += 7;
    }
    out[0] = 0;
    out[1] = (uint8_t)txn;
    out[2] = (uint8_t)(txn >> 8);
    out[3] = 0x21;
    out[4] = 0;
    out[5] = (uint8_t)(p - out - 7);
    out[6] = 0;
    return (uint32_t)(p - out);
}

static const QshSuid lux = {0x1234, 0x5678}, other = {0xabc, 0xdef};
static uint8_t payload[180];
static void start(int legacy, int opt, int wantMode, int wantRegistry)
{
    testLegacy = legacy;
    testRo = opt;
    rpc = tftp = hid = backlight = rxchan = gTxCount = alsTx = 0;
    cancelled = 0;
    lastTarget = 0;
    refuse = 0;
    memset((void *)native_als_stats, 0, 16 * sizeof(int32_t));
    memset(&chan, 0, sizeof chan);
    sheng_qrtr_start();
    CHECK(rxchan == 1 && rpc == (unsigned)wantRegistry && tftp == rpc);
    CHECK(native_als_stats[0] == wantMode && sheng_als_enabled() == wantRegistry);
    CHECK(gQrtr.local_count == (wantMode ? 2u : 1u));
    CHECK(gQrtr.data_hook == NULL);
    CHECK(alsTx == 0 && gTxCount == 0);
    chan.state(ctx, 1);
    CHECK(alsTx == 0);
}
static void ctrl(uint32_t type, uint32_t node, uint32_t port)
{
    feed_ctrl(type, 400, 1, node, port);
}
static void result(uint32_t node, uint32_t port, const char *type, QshSuid out)
{
    size_t n = build_suid_event_pb(payload, sizeof payload, type, out);
    feed_ind_pb(node, port, payload, n);
}
static void sample(uint32_t node, uint32_t port, QshSuid who, uint32_t bits, int packed)
{
    size_t n = build_als_event_pb(payload, sizeof payload, who, bits, packed);
    feed_ind_pb(node, port, payload, n);
}
/* Synthetic QMI fixtures from UniXNU/QcomQshSensors 6fd6328 SensorsSsc.c
 * using APSS, NO_WAKEUP, default only, no recurring discovery or jumbo.
 * Transactions 1 and 2 use an invented sensor ID, never a device capture. */
static void assert_wire(int lookup)
{
    static const uint8_t query[] = {
        0x00, 0x01, 0x00, 0x20, 0x00, 0x3b, 0x00, 0x01, 0x38, 0x00, 0x36, 0x00, 0x0a, 0x12, 0x09, 0xab, 0xab,
        0xab, 0xab, 0xab, 0xab, 0xab, 0xab, 0x11, 0xab, 0xab, 0xab, 0xab, 0xab, 0xab, 0xab, 0xab, 0x15, 0x00,
        0x02, 0x00, 0x00, 0x1a, 0x04, 0x08, 0x01, 0x10, 0x01, 0x22, 0x15, 0x12, 0x13, 0x0a, 0x0d, 0x61, 0x6d,
        0x62, 0x69, 0x65, 0x6e, 0x74, 0x5f, 0x6c, 0x69, 0x67, 0x68, 0x74, 0x10, 0x00, 0x18, 0x01,
    };
    static const uint8_t enable[] = {
        0x00, 0x02, 0x00, 0x20, 0x00, 0x26, 0x00, 0x01, 0x23, 0x00, 0x21, 0x00, 0x0a, 0x12, 0x09,
        0x34, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x11, 0x78, 0x56, 0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x15, 0x02, 0x02, 0x00, 0x00, 0x1a, 0x04, 0x08, 0x01, 0x10, 0x01, 0x22, 0x00,
    };

    const uint8_t *want = lookup ? query : enable;
    const uint32_t n = lookup ? sizeof(query) : sizeof(enable);
    CHECK(gLastTxLen >= 32u + n && qsh_rd32(gLastTx + 20) == n);
    CHECK(qsh_rd32(gLastTx + 12) == 0x4001u && qsh_rd32(gLastTx + 24) == 5u && qsh_rd32(gLastTx + 28) == 16u);
    CHECK(!memcmp(gLastTx + 32, want, n));
}
static void live(void)
{
    start(-1, 1, 3, 0);
    CHECK(native_als_stats[1] == 1 && native_als_stats[8] == -1);
    feed_ctrl(QCOM_QRTR_NEW_SERVER, 0x99, 1, 5, 14);
    ctrl(QCOM_QRTR_NEW_SERVER, QCOM_QRTR_NODE_BROADCAST, 13);
    ctrl(QCOM_QRTR_NEW_SERVER, 1, 14);
    ctrl(QCOM_QRTR_NEW_SERVER, 2, 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 2, QCOM_QRTR_PORT_CTRL);
    CHECK(alsTx == 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 1 && native_als_stats[1] == 3);
    assert_wire(1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 22);
    ctrl(QCOM_QRTR_DEL_SERVER, 5, 22);
    CHECK(alsTx == 1 && native_als_stats[1] == 3);
    result(7, 16, "ambient_light", lux);
    result(5, 15, "ambient_light", lux);
    result(5, 16, "gyro", lux);
    result(5, 16, "ambient_light", (QshSuid){0, 0});
    result(5, 16, "ambient_light", (QshSuid){QSH_SUID_LOOKUP_LOW, QSH_SUID_LOOKUP_HIGH});
    size_t n = build_suid_event_pb(payload, sizeof payload, "ambient_light", lux);
    payload[3] ^= 1u;
    feed_ind_pb(5, 16, payload, n);
    sample(5, 16, lux, f32_bits(55.0f), 1);
    CHECK(alsTx == 1 && native_als_stats[6] == 0);
    result(5, 16, "ambient_light", lux);
    CHECK(alsTx == 2 && native_als_stats[1] == 5);
    assert_wire(0);
    result(5, 16, "ambient_light", other);
    sample(5, 16, other, f32_bits(7000.0f), 1);
    CHECK(native_als_stats[6] == 0 && native_als_ev_stats[5] == 1);
    sample(5, 15, lux, f32_bits(1.0f), 1);
    sample(6, 16, lux, f32_bits(1.0f), 1);
    sample(5, 16, lux, f32_bits(-1.0f), 0);
    sample(5, 16, lux, 0x7fc00000u, 0);
    sample(5, 16, lux, 0x7f800000u, 0);
    CHECK(native_als_stats[6] == 0 && native_als_stats[8] == -1);
    sample(5, 16, lux, f32_bits(64.25f), 1);
    CHECK(native_als_stats[1] == 6 && native_als_stats[6] == 1 && native_als_stats[8] == 64250);
    sheng_als_notify_manual(300 << 16);
    sheng_als_notify_display(0);
    sample(5, 16, lux, f32_bits(8.0f), 0);
    CHECK(native_als_stats[6] == 1 && native_als_stats[12] == 1);
    sheng_als_notify_display(1);
    CHECK(native_als_stats[6] == 1);
    sample(5, 16, lux, f32_bits(0.0f), 0);
    CHECK(native_als_stats[6] == 2 && native_als_stats[8] == 0);
    sample(5, 16, lux, f32_bits(120000.0f), 1);
    CHECK(native_als_stats[6] == 3 && native_als_stats[8] == SHENG_ALS_MAX_MILLILUX);
    ctrl(QCOM_QRTR_DEL_SERVER, 5, 16);
    CHECK(native_als_stats[8] == -1 && native_als_stats[1] == 1);
    sample(5, 16, lux, f32_bits(8.0f), 1);
    CHECK(native_als_stats[6] == 3);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", lux);
    CHECK(alsTx == 4);
    chan.state(ctx, 0);
    CHECK(native_als_stats[1] == 1 && native_als_stats[8] == -1);
    chan.state(ctx, 1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 5);
    sample(5, 16, lux, f32_bits(8.0f), 1);
    CHECK(native_als_stats[6] == 3);
    result(5, 16, "ambient_light", lux);
    sample(5, 16, lux, f32_bits(72.625f), 0);
    CHECK(native_als_stats[6] == 4 && native_als_stats[8] == 72625);
    ctrl(QCOM_QRTR_BYE, 5, 16);
    CHECK(native_als_stats[1] == 1 && native_als_stats[8] == -1);
    CHECK(!hid && !backlight && !rpc && !tftp && !native_als_pkt_log[0]);
    CHECK(!native_als_stats[9] && !native_als_stats[10] && !native_als_stats[11]);
    puts("PASS real QRTR -> QMI -> SUID -> ambient_light on-change, byte match to 6fd6328 APSS/NO_WAKEUP, session, "
         "wake, rejected data");
}
static void errors(void)
{
    start(-1, -1, 0, 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 0);
    start(0, 0, 0, 0);
    start(3, 0, 0, 0);
    start(1, 0, 1, 1);
    start(2, 0, 1, 1);
    start(2, 1, 0, 0);
    start(1, 1, 0, 0);
    start(3, 1, 0, 0);
    start(0, 2, 0, 0);
    start(0, INT_MAX, 0, 0);
    start(0, 1, 3, 0);
    refuse = 1;
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", lux);
    CHECK(native_als_stats[1] == -3 && native_als_stats[15] == 1 && !backlight && !rpc && !tftp);
    start(-1, 1, 3, 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    refuse = 1;
    result(5, 16, "ambient_light", lux);
    CHECK(native_als_stats[1] == -5 && native_als_stats[15] == 1);
    sample(5, 16, lux, f32_bits(55.0f), 0);
    CHECK(!native_als_stats[6]);
    CHECK(!backlight && !hid && !rpc && !tftp && !native_als_pkt_log[0]);
    puts("PASS missing service, send errors, default, invalid and conflicting arguments, zero new "
         "FastRPC/TFTP/backlight/HID activity");
}
static void response(uint16_t txn, uint16_t result, uint16_t error, uint16_t qlen)
{
    uint8_t pkt[48] = {0};
    wr32(pkt, 1);
    wr32(pkt + 4, QCOM_QRTR_DATA);
    wr32(pkt + 8, 5);
    wr32(pkt + 12, 16);
    wr32(pkt + 20, 14);
    wr32(pkt + 24, 1);
    wr32(pkt + 28, 0x4001u);
    uint8_t *qmi = pkt + 32;
    qmi[0] = QSH_QMI_TYPE_RESP;
    qsh_wr16(qmi + 1, txn);
    qsh_wr16(qmi + 3, QSH_SNS_CLIENT_REQ_MSG);
    qsh_wr16(qmi + 5, qlen);
    qmi[7] = 2;
    qsh_wr16(qmi + 8, 4);
    qsh_wr16(qmi + 10, result);
    qsh_wr16(qmi + 12, error);
    inject(pkt, sizeof pkt);
}
static void locator_response(int mode, int ro, uint8_t *out, uint32_t *n)
{
    int enabled = mode == 1;
    start(mode, ro, enabled ? 1 : ro == 1 ? 3 : 0, enabled);
    uint8_t pkt[224] = {0};
    wr32(pkt, 1);
    wr32(pkt + 4, QCOM_QRTR_DATA);
    wr32(pkt + 8, 5);
    wr32(pkt + 12, 27);
    const uint32_t req = request(pkt + 32, 17, "sns/sensors", 0, 0);
    wr32(pkt + 20, req);
    wr32(pkt + 24, 1);
    wr32(pkt + 28, 1);
    inject(pkt, 32u + ((req + 3u) & ~3u));
    CHECK(gLastTxLen <= 256 && gLastTxLen > 32 && qsh_rd32(gLastTx + 12) == 1 && qsh_rd32(gLastTx + 28) == 27);
    memcpy(out, gLastTx, gLastTxLen);
    *n = gLastTxLen;
}
static void links(void)
{
    uint8_t off[256], ro[256], legacy[256];
    uint32_t n0 = 0, n1 = 0, n2 = 0;
    locator_response(0, 0, off, &n0);
    locator_response(0, 1, ro, &n1);
    locator_response(1, 0, legacy, &n2);
    CHECK(n0 == n1 && !memcmp(off, ro, n0));
    CHECK(n2 != n1 || memcmp(legacy, ro, n1));
    start(-1, 1, 3, 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    response(8, 1, 8, 7);
    response(1, 1, 8, 6);
    response(1, 1, 8, 8);
    CHECK(native_als_ev_stats[0] == 0);
    response(1, 0, 0, 7);
    CHECK(native_als_ev_stats[0] == 1);
    result(5, 16, "ambient_light", lux);
    response(1, 1, 47, 7);
    CHECK(native_als_stats[1] == 5 && native_als_ev_stats[0] == 1);
    response(2, 1, 48, 7);
    CHECK(native_als_stats[1] == -6 && native_als_ev_stats[1] == 0x10030);
    sample(5, 16, lux, f32_bits(1.0f), 0);
    CHECK(!native_als_stats[6] && native_als_stats[8] == -1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 2);
    feed_ctrl(QCOM_QRTR_NEW_SERVER, 400, 2, 5, 16);
    CHECK(alsTx == 3);
    result(5, 16, "ambient_light", lux);
    sample(5, 16, lux, f32_bits(1.0f), 0);
    CHECK(native_als_stats[6] == 1 && native_als_stats[8] == 1000);
    feed_ctrl(QCOM_QRTR_NEW_SERVER, 555, 2, 5, 16);
    sample(5, 16, lux, f32_bits(42.0f), 1);
    CHECK(native_als_stats[1] == 1 && native_als_stats[6] == 1 && native_als_stats[8] == -1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 5);
    chan.state(ctx, 1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    CHECK(alsTx == 6);
    result(5, 16, "ambient_light", lux);
    size_t n = build_als_event_pb(payload, sizeof payload, lux, f32_bits(42.0f), 1);
    for (size_t i = 0; i < n; ++i)
        feed_ind_pb(5, 16, payload, i);
    CHECK(native_als_stats[6] == 1);
    sample(5, 16, lux, f32_bits(42.0f), 1);
    CHECK(native_als_stats[6] == 2 && native_als_stats[8] == 42000);
    CHECK(!hid && !rpc && !tftp && !backlight && !native_als_pkt_log[0]);
    puts("PASS identical service locator with observation off/on, fresh link, endpoint replacement, QMI negative ACK, "
         "truncated reports");
}

#if XNU_TARGET_OS_IOS && !XNU_TARGET_OS_OSX && __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ >= 270000 && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ < 280000
extern uint32_t sheng_tablet_als_reading(void);
static unsigned tabletSignals;
void sheng_tablet_als_changed(void) { ++tabletSignals; }

static void native_samples(void)
{
    start(1, 0, 1, 1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", lux);
    unsigned initial = tabletSignals;
    sample(5, 16, other, f32_bits(999.0f), 0);
    sample(5, 16, lux, 0x7fc00000u, 1);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial);
    sample(5, 16, lux, f32_bits(0.0f), 0);
    CHECK(sheng_tablet_als_reading() == 1 && tabletSignals == initial + 1);
    sample(5, 16, lux, f32_bits(271.125f), 1);
    CHECK(sheng_tablet_als_reading() == 271126 && tabletSignals == initial + 2);
    sample(5, 16, lux, f32_bits(-1.0f), 0);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 3);
    sample(5, 16, lux, f32_bits(200.0f), 1);
    sheng_als_notify_display(0);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 5);
    sample(5, 16, lux, f32_bits(8800.0f), 1);
    sheng_als_notify_display(1);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 5);
    sample(5, 16, lux, f32_bits(1024.0f), 1);
    CHECK(sheng_tablet_als_reading() == 1024001);
    response(2, 1, 48, 7);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 7);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", other);
    sample(5, 16, other, f32_bits(50.0f), 0);
    CHECK(sheng_tablet_als_reading() == 50001);
    chan.state(ctx, 0);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 9);
    CHECK(!hid && !backlight && !lastTarget && !cancelled && !native_als_stats[11]);

    start(0, 1, 3, 0);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", lux);
    sample(5, 16, lux, f32_bits(270.0f), 1);
    CHECK(!sheng_tablet_als_reading() && tabletSignals == initial + 9 && !backlight);
    puts("PASS tablet HID gate, real zero, no stale light across errors, display off and link reset");
}
#else
static void native_samples(void) {}
#endif

static void system_brightness_only(void)
{
    start(1, 0, 1, 1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    result(5, 16, "ambient_light", lux);
    sample(5, 16, lux, f32_bits(150.0f), 1);
    CHECK(native_als_stats[1] == 6 && native_als_stats[8] == 150000 && !native_als_stats[10] && !backlight && !hid);
    CHECK(!native_als_pkt_log[0] && !native_als_stats[11]);

    start(2, 0, 1, 1);
    CHECK(!backlight && native_als_stats[8] == -1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 22);
    ctrl(QCOM_QRTR_DEL_SERVER, 5, 22);
    result(6, 16, "ambient_light", lux);
    result(5, 16, "gyro", lux);
    sample(5, 16, lux, f32_bits(9000.0f), 0);
    CHECK(!backlight && alsTx == 1 && native_als_stats[1] == 3);
    result(5, 16, "ambient_light", lux);
    result(5, 16, "ambient_light", other);
    CHECK(alsTx == 2 && native_als_stats[1] == 5);
    sample(5, 16, other, f32_bits(9000.0f), 0);
    sample(6, 16, lux, f32_bits(10.0f), 1);
    sample(5, 22, lux, f32_bits(10.0f), 1);
    const uint32_t bad[] = {f32_bits(-1.0f), 0x7f800000u, 0x7fc00000u, f32_bits(100001.0f), 0x7f7fffffu};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; ++i) sample(5, 16, lux, bad[i], i & 1);
    size_t n = build_als_event_pb(payload, sizeof payload, lux, f32_bits(0.0f), 1);
    CHECK(payload[n-2] == 0x10u && payload[n-1] == 3u);
    payload[n-1] = 0; /* unreliable */
    feed_ind_pb(5, 16, payload, n);
    payload[n-1] = 4; /* invalid */
    feed_ind_pb(5, 16, payload, n);
    CHECK(!native_als_stats[6] && !backlight && native_als_stats[8] == -1);
    sample(5, 16, lux, f32_bits(0.0f), 0);
    CHECK(!backlight && !lastTarget && native_als_stats[8] == 0);
    sample(5, 16, lux, f32_bits(100000.0f), 1);
    CHECK(!backlight && !lastTarget && native_als_stats[8] == 100000000);
    sheng_als_notify_display(0);
    sample(5, 16, lux, f32_bits(50.0f), 0);
    CHECK(!backlight && native_als_stats[12] == 1);
    sheng_als_notify_display(1);
    CHECK(!backlight);
    sample(5, 16, lux, f32_bits(50.0f), 1);
    CHECK(!backlight && native_als_stats[8] == 50000 && !native_als_stats[11]);
    chan.state(ctx, 0);
    CHECK(!cancelled && native_als_stats[1] == 1 && native_als_stats[8] == -1 && !native_als_stats[10]);
    chan.state(ctx, 1);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
    sample(5, 16, lux, f32_bits(500.0f), 0);
    CHECK(!backlight && alsTx == 3);
    result(5, 16, "ambient_light", other);
    response(2, 1, 47, 7); /* previous session */
    CHECK(native_als_stats[1] == 5);
    response(4, 1, 48, 7);
    sample(5, 16, other, f32_bits(500.0f), 1);
    CHECK(native_als_stats[1] == -6 && !backlight);
    ctrl(QCOM_QRTR_NEW_SERVER, 5, 16); /* fresh advertisement after failure */
    result(5, 16, "ambient_light", other);
    sample(5, 16, other, f32_bits(500.0f), 0);
    CHECK(!backlight && !lastTarget && native_als_stats[8] == 500000 && !hid && !native_als_pkt_log[0]);
    CHECK(!cancelled && !native_als_stats[9] && !native_als_stats[10] && !native_als_stats[11]);
    puts("PASS tablet sensors observe only, including old als=2, wake, invalid data and reconnect");
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--inactive")) {
        start(0, 1, 0, 0);
        ctrl(QCOM_QRTR_NEW_SERVER, 5, 16);
        CHECK(!alsTx && !rpc && !tftp && !hid && !backlight);
        start(1, 1, 1, 1);
        start(2, 1, 2, 1);
        printf("PASS qsh-ro inactive on other targets (%u checks)\n", gChecks);
        return 0;
    }
    CHECK(argc == 1);
    live();
    errors();
    links();
    system_brightness_only();
    native_samples();
    printf("PASS tablet sensor replay (%u checks)\n", gChecks);
    return 0;
}
