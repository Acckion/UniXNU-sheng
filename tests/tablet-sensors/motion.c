/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Synthetic QRTR peer, with the SSC wire format from QcomQshSensors/tests.
 * Exercise sheng's actual port routing, queue, discovery, rate arbitration,
 * conversion and fusion. No injected iOS events or pre-populated SnsCore. */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ShengMotion.h"
#include "SensorsHid.h"
#include "SensorsPb.h"
#include "ShengMotionWire.h"

enum { Base = 0x4010, Server = 0x324, Node = 6 };
#define GET(k) native_motion_stats[MOTION_##k]
static QcomQrtr router, remote;
static uint64_t now = 1000000;
static unsigned published, count[SNS_HID_KINDS], prior, unexpected;
static int delayOrientation;
static unsigned resetReports;
#define DETAIL(k) sheng_motion_detail[MS_##k]
static uint8_t last[SNS_HID_KINDS][88];
static const char *const types[PaganiSensorKinds] = {"accel","gyro","mag",[PaganiSensorMagCal]="mag_cal"};
static uint32_t stream[PaganiSensorKinds];
static float hz[PaganiSensorKinds];
static int no_mag;
static uint32_t load32(const uint8_t *p) { uint32_t value; memcpy(&value, p, 4); return value; }
static float number(const uint8_t *p) { float value; memcpy(&value, p, 4); return value; }
static void le16(uint8_t *p, unsigned n) { p[0] = n; p[1] = n >> 8; }
static uint32_t bits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static void settle(void) { for (int i = 0; i < 40; i++) assert(sheng_motion_step()); }
uint64_t mach_absolute_time(void) { return now; }
void absolutetime_to_nanoseconds(uint64_t t, uint64_t *n) { *n = t * 1000; }
uint64_t sheng_motion_now_us(void) { return now; }
void sheng_motion_signal(void) {}
int sheng_motion_publish(unsigned k) {
    assert(k < SNS_HID_KINDS && ((1u << k) & 0xc7u) && !(published & (1u << k)));
    if (k == SNS_HID_ORIENT && delayOrientation) {
        delayOrientation = 0;
        return -1;
    }
    published |= 1u << k;
    if (k != SNS_HID_DEVMOTION) {
        size_t n;
        assert(fuxi_sensor_descriptor(k, &n) && n);
        assert(sns_hid_kind(k));
    }
    return 0;
}
int sheng_motion_report(unsigned k, const uint8_t *data, uint32_t n) {
    assert(k < SNS_HID_KINDS && (published & (1u << k)));
    if (k == SNS_HID_DEVMOTION) assert(n == 88 && data[0] == 2);
    else {
        assert(n == (k == SNS_HID_ORIENT ? 10 : 13) && data[0] == 1);
        uint8_t wire[SHENG_WIRE_REPORT];
        uint64_t tick = now * 19 + 7;
        size_t size = sheng_wire_report(k, data, n, tick, wire, sizeof wire);
        assert(size == (k == SNS_HID_ORIENT ? 10 : (k == PaganiSensorMag ? 13 : 21)));
        if (k != PaganiSensorMag) assert(load32(wire + size - 8) == (uint32_t)tick);
    }
    if (k == SNS_HID_ORIENT && !data[1]) ++resetReports;
    memcpy(last[k], data, n);
    count[k]++;
    return 0;
}
static void hook(void *ctx, QcomQrtr *q, uint32_t service, uint32_t instance, uint32_t node, uint32_t port, int added) {
    (void)q; (void)service; (void)instance; (void)node; (void)port; (void)added;
    assert(ctx == &prior);
    ++prior;
}
static void unowned(void *ctx, QcomQrtr *q, uint32_t port, uint32_t node, uint32_t source, const uint8_t *p, uint32_t n) {
    (void)ctx; (void)q; (void)port; (void)node; (void)source; (void)p; (void)n;
    ++unexpected;
}
static int incoming(void *ctx, const uint8_t *p, uint32_t n) {
    (void)ctx;
    return qcom_qrtr_receive(&router, p, n);
}
static void inject(unsigned conn, uint8_t *p, unsigned n) {
    assert(!qcom_qrtr_send_data(&remote, Server, router.local_node, Base + conn, p, n));
}
static void suid(SpbOut *o, int field, unsigned conn) {
    uint32_t key = spb_open(o, field);
    spb_put_fixed64(o, 1, conn ? conn : ssc_suid_lookup.low);
    spb_put_fixed64(o, 2, conn ? conn : ssc_suid_lookup.high);
    spb_close(o, key);
}
static void event(unsigned conn, unsigned msg, const uint8_t *payload, uint32_t n) {
    uint8_t bytes[320] = {SSC_QMI_INDICATION,1,0,SSC_QMI_REPORT,0,0,0,1,8,0};
    bytes[10] = 100 + conn;
    bytes[18] = 2;
    SpbOut o;
    spb_out(&o, bytes + 23, sizeof bytes - 23);
    suid(&o, 1, conn);
    unsigned m = spb_open(&o, 2);
    spb_put_fixed32(&o, 1, msg);
    spb_put_fixed64(&o, 2, now * 192 / 10);
    spb_put_bytes(&o, 3, payload, n);
    spb_close(&o, m);
    unsigned size = spb_done(&o);
    assert(size);
    le16(bytes + 5, 16 + size);
    le16(bytes + 19, 2 + size);
    le16(bytes + 21, size);
    inject(conn, bytes, 23 + size);
}
static void vector(unsigned kind, float x, float y, float z) {
    uint8_t bytes[64];
    SpbOut o;
    spb_out(&o, bytes, sizeof bytes);
    spb_put_fixed32(&o, 1, bits(x));
    spb_put_fixed32(&o, 1, bits(y));
    spb_put_fixed32(&o, 1, bits(z));
    spb_put_varint(&o, 2, 3);
    event(1 + kind, SSC_MSG_SENSOR_EVENT, bytes, spb_done(&o));
}
static unsigned request(const uint8_t *p, unsigned n, const uint8_t **payload, unsigned *size) {
    SpbIn in;
    spb_in(&in, p, n);
    unsigned msg = 0, f, w;
    while (spb_next(&in, &f, &w) == 1) {
        if (f == 2) assert(!spb_fixed32_value(&in, w, &msg));
        else if (f == 4) {
            const uint8_t *sub;
            unsigned len;
            assert(!spb_bytes_value(&in, w, &sub, &len));
            SpbIn inner;
            spb_in(&inner, sub, len);
            while (spb_next(&inner, &f, &w) == 1) {
                if (f == 2) assert(!spb_bytes_value(&inner, w, payload, size));
                else assert(!spb_skip(&inner, w));
            }
        } else assert(!spb_skip(&in, w));
    }
    return msg;
}
static int outgoing(void *ctx, const uint8_t *packet, uint32_t n) {
    (void)ctx;
    assert(n >= 32 && load32(packet + 4) == QCOM_QRTR_DATA);
    unsigned conn = load32(packet + 12) - Base;
    assert(load32(packet + 24) == Node && load32(packet + 28) == Server);
    assert(!conn || (conn <= PaganiSensorKinds && types[conn - 1]));
    SscQmi q;
    assert(!ssc_qmi_parse(packet + 32, n - 32, &q) && q.message == SSC_QMI_REQ);
    uint32_t size = 0;
    const uint8_t *pb = ssc_qmi_tlv(&q, 1, &size);
    assert(pb && size >= 2);
    unsigned len = 0;
    const uint8_t *pl = NULL;
    unsigned msg = request(pb + 2, size - 2, &pl, &len);
    uint8_t reply[25] = {SSC_QMI_RESPONSE, 0, 0, SSC_QMI_REQ, 0, 18, 0, 2, 4};
    le16(reply + 1, q.transaction);
    reply[14] = 16; reply[15] = 8; reply[17] = 100 + conn;
    inject(conn, reply, sizeof reply);
    uint8_t b[128];
    SpbOut o;
    spb_out(&o, b, sizeof b);
    if (!conn) {
        assert(msg == SSC_MSG_SUID_REQ && pl && len >= 3 && pl[0] == 10 && pl[1] + 2u <= len);
        unsigned k = 0;
        for (; k < PaganiSensorKinds; ++k)
            if (types[k] && strlen(types[k]) == pl[1] && !memcmp(pl + 2, types[k], pl[1])) break;
        assert(k < PaganiSensorKinds);
        spb_put_string(&o, 1, types[k]);
        if (!no_mag || k < PaganiSensorMag) suid(&o, 2, k + 1);
        event(0, SSC_MSG_SUID_EVENT, b, spb_done(&o));
    } else if (msg == SSC_MSG_ATTR_REQ) {
        unsigned a = spb_open(&o, 1);
        spb_put_varint(&o, 1, SSC_ATTR_RATES);
        unsigned v = spb_open(&o, 2);
        for (unsigned rate = 25; rate <= 100; rate *= 2) {
            unsigned item = spb_open(&o, 1);
            spb_put_fixed32(&o, 3, bits(rate));
            spb_close(&o, item);
        }
        spb_close(&o, v);
        spb_close(&o, a);
        a = spb_open(&o, 1);
        spb_put_varint(&o, 1, SSC_ATTR_STREAM_TYPE);
        v = spb_open(&o, 2);
        unsigned type = spb_open(&o, 1);
        spb_put_fixed64(&o, 4, conn == 1 + PaganiSensorMagCal ? SSC_STREAM_ON_CHANGE : SSC_STREAM_STREAMING);
        spb_close(&o, type);
        spb_close(&o, v);
        spb_close(&o, a);
        event(conn, SSC_MSG_ATTR_EVENT, b, spb_done(&o));
    } else {
        assert(msg == SSC_MSG_SENSOR_CONFIG || msg == SSC_MSG_ON_CHANGE_CONFIG || msg == SSC_MSG_DISABLE_REQ);
        stream[conn - 1] = msg == SSC_MSG_DISABLE_REQ ? 0 : msg;
        if (msg == SSC_MSG_SENSOR_CONFIG) {
            assert(len >= 5 && pl[0] == 13);
            hz[conn - 1] = number(pl + 1);
        }
    }
    return 0;
}
static void announce(int added) {
    uint32_t p[13] = {1, added ? QCOM_QRTR_NEW_SERVER : QCOM_QRTR_DEL_SERVER, Node, QCOM_QRTR_PORT_CTRL,
                      0, 20, 1, QCOM_QRTR_PORT_CTRL, 0, SSC_QMI_SERVICE, 1, Node, Server};
    p[8] = p[1];
    assert(!qcom_qrtr_receive(&router, (const uint8_t *)p, sizeof p));
}
static void pose(float x, float y, float z, int expected) {
    uint8_t data[9];
    unsigned before = count[SNS_HID_ORIENT];
    const int same = last[SNS_HID_ORIENT][1] == (1u << expected);
    for (int i = 0; i < 9; i++) {
        now += 40000; vector(0, x, y, z); settle();
        if (i <= 6) assert(count[SNS_HID_ORIENT] == before);
    }
    assert(count[SNS_HID_ORIENT] == before + 1 + same);
    assert(last[SNS_HID_ORIENT][1] == 1u << expected);
    assert(sheng_motion_last(data) && data[0] == expected && load32(data + 1));
}

/* Parse just the short items emitted by the pinned input descriptors.
 * Count actual bits per report and locate the time field by usage. */
static void verify_wire(void) {
    static const unsigned kinds[] = { PaganiSensorAccel, PaganiSensorGyro, PaganiSensorMag, SNS_HID_ORIENT };
    const uint64_t tick = UINT64_C(0x817ead6501020304);
    const uint8_t le[8] = {4,3,2,1,0x65,0xad,0x7e,0x81};
    uint8_t source[13] = {1, 8, 5, 0, 0, 9, 6, 3, 4, 0xff, 0xff, 0xff, 0xff};
    uint8_t desc[SHENG_WIRE_DESCRIPTOR], wire[SHENG_WIRE_REPORT + 1];
    for (unsigned k = 0; k < sizeof kinds / sizeof *kinds; ++k) {
        const unsigned kind = kinds[k], orient = kind == SNS_HID_ORIENT;
        const unsigned clock = kind != PaganiSensorMag;
        const unsigned prefix = orient ? 2 : 13, input = orient ? 10 : 13;
        size_t bytes = sheng_wire_descriptor(kind, desc, sizeof desc);
        assert(bytes && !sheng_wire_descriptor(kind, desc, bytes - 1));
        unsigned bits = 0, feature = 0, width = 0, count = 0, page = 0, usage = 0;
        unsigned id = 0, depth = 0, child = 0, clocks = 0, exponent = 0;
        for (size_t pos = 0; pos < bytes;) {
            unsigned op = desc[pos++], len = op & 3, v = 0;
            if (len == 3) len = 4;
            assert(op != 0xfe && pos + len <= bytes);
            for (unsigned i = 0; i < len; ++i) v |= (unsigned)desc[pos++] << (8*i);
            switch (op & 0xfc) {
                case 0x04: page = v; break;
                case 0x08: usage = v; break;
                case 0x54: exponent = v; break;
                case 0x74: width = v; break;
                case 0x84: id = v; break;
                case 0x94: count = v; break;
                case 0xa0:
                    if (depth++ == 0) {
                        assert(v == 1 && page == sns_hid_kind(kind)->page && usage == sns_hid_kind(kind)->usage);
                    } else {
                        assert(depth == 2 && page == 0xff00 && usage == 0x23 && v == 0);
                        child = 1;
                    }
                    break;
                case 0xc0: assert(depth > 0); --depth; child = 0; break;
                case 0x80:
                    assert(depth && id == 1);
                    if (child) {
                        assert(page == 0xff15 && usage == 2 && width == 8 && count == 8 && v == 2);
                        assert(bits == 8*(prefix-1) && exponent == 0);
                        clocks++;
                    } else if (!orient) {
                        assert(page == 0x20 && exponent == 12 && width == 32 && count == 3);
                    }
                    bits += width * count;
                    break;
                case 0xb0: assert(id == 2 && page == 0x20); feature += width * count; break;
            }
        }
        assert(!depth && clocks == clock && feature == (orient ? 0 : 64));
        memset(wire, 0xab, sizeof wire);
        size_t n = sheng_wire_report(kind, source, input, tick, wire, SHENG_WIRE_REPORT);
        assert(n == prefix + clock * 8 && bits == (n - 1) * 8 && wire[n] == 0xab);
        assert(!memcmp(source, wire, prefix));
        if (clock) assert(!memcmp(le, wire + prefix, 8));
        assert(!sheng_wire_report(kind, source, input, tick, wire, n-1));
        assert(!sheng_wire_report(kind, source, input-1, tick, wire, sizeof wire));
        assert(!sheng_wire_report(kind, source, input, 0, wire, sizeof wire));
        assert(!sheng_wire_report(kind, NULL, input, tick, wire, sizeof wire));
    }
    assert(!sheng_wire_descriptor(SNS_HID_DEVMOTION, desc, sizeof desc));
    assert(!sheng_wire_report(SNS_HID_DEVMOTION, source, 13, tick, wire, sizeof wire));
    source[0] = 2;
    assert(!sheng_wire_report(PaganiSensorAccel, source, 13, tick, wire, sizeof wire));
    puts("PASS RF01 time child, axis units, input and feature sizes, boundaries");
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--wire")) { verify_wire(); return 0; }
    int testRetry = argc == 2 && !strcmp(argv[1], "--retry");
    int testAttach = argc == 2 && !strcmp(argv[1], "--attach");
    assert(testRetry || testAttach || argc == 1);
    delayOrientation = testRetry;
    const float g = 9.80665f;
    qcom_qrtr_init(&remote, Node, incoming, NULL);
    qcom_qrtr_init(&router, 1, outgoing, NULL);
    qcom_qrtr_set_service_hook(&router, hook, &prior);
    qcom_qrtr_set_data_hook(&router, unowned, NULL);
    for (unsigned i = 0; i < 8; ++i) assert(!qcom_qrtr_add_service(&router, 0, 0, 0x2000 + i, unowned, NULL));
    QcomQrtr full = router;
    full.local_count = QCOM_QRTR_MAX_LOCAL - 4;
    sheng_motion_attach(&full);
    assert(full.local_count == QCOM_QRTR_MAX_LOCAL - 4 && full.service_hook == hook && !sheng_motion_ready());
    sheng_motion_attach(&router);
    sheng_motion_attach(&router);
    assert(sheng_motion_ready() && router.local_count == 13 && router.data_hook == unowned);
    sheng_motion_begin();
    if (testAttach) {
        sheng_motion_start_ui();
        assert(published == 0x47u && GET(FOUND) == 0 && GET(ACTIVE) == 0);
        uint8_t first[10];
        assert(!sheng_motion_input_report(first));
        assert(DETAIL(VERSION) == 1);
    }
    announce(1);
    settle();
    assert(prior == 1 && !unexpected);
    if (testAttach) {
        uint8_t input[10];
        assert(!DETAIL(PROBE) && GET(ACTIVE) == 1);
        pose(0, g, 0, SNO_PORTRAIT);
        assert(sheng_motion_input_report(input) && input[0] == 1 && input[1] == 2);
        assert(!sheng_motion_input_report(NULL));
        const unsigned full = MS_DRIVER_BOUND | MS_DRIVER_ORIENTATION | MS_DRIVER_CLIENT |
                              MS_DRIVER_USAGE | MS_DRIVER_ELEMENTS;
        sheng_motion_driver_state(full, 100); settle();
        assert(DETAIL(EPOCH) == 1 && count[6] == 1);
        now += 349000; settle(); assert(count[6] == 1);
        uint8_t query[9];
        assert(sheng_motion_last(query) && query[0] == SNO_PORTRAIT);
        assert(load32(query + 1) == (uint32_t)now);
        assert(sheng_motion_input_report(input) && load32(input + 2) == (uint32_t)now);
        now += 1000; settle(); assert(count[6] == 3 && resetReports == 1);
        assert(DETAIL(REPLAYS) == 1 && DETAIL(AUTO_REPLAYS) == 1 && GET(SPU) == 0);
        assert(DETAIL(POSES) == 1 && last[6][1] == 2);
        sheng_motion_driver_state(full, 100); now += 500000; settle();
        assert(count[6] == 3 && DETAIL(EPOCH) == 1);
        sheng_motion_driver_state(full, 101); now += 400000; settle();
        assert(DETAIL(EPOCH) == 2 && DETAIL(AUTO_REPLAYS) == 2 && count[6] == 5);
        now += 3100000; settle(); assert(!sheng_motion_input_report(input));
        sheng_motion_driver_state(full, 102); now += 400000; settle(); assert(count[6] == 5);
        vector(0,0,g,0); settle(); assert(count[6] == 7 && DETAIL(AUTO_REPLAYS) == 3);
        sheng_motion_display(0); settle();
        assert(!sheng_motion_input_report(input) && GET(SCREEN) == 0);
        sheng_motion_display(1); settle();
        assert(!sheng_motion_input_report(input));
        pose(0,g,0,SNO_PORTRAIT);
        assert(count[6] == 9 && resetReports == 4);
        /* A measured turn after the readiness deadline should not be doubled. */
        sheng_motion_driver_state(full, 103); now += 40000;
        pose(-g,0,0,SNO_LANDSCAPE_RIGHT);
        assert(count[6] == 10 && DETAIL(AUTO_REPLAYS) == 3);
        announce(0); settle();
        assert(!sheng_motion_input_report(input));
        puts("PASS RF01 pre-registration, input read, late subscribers, stale hub and same-pose wake");
        return 0;
    }
    if (testRetry) {
        assert(published == 0x87 && GET(HID_ERRORS) == 1);
        for (int i=0; i<9; ++i) { now += 40000; vector(0, 0, g, 0); settle(); }
        assert(!count[SNS_HID_ORIENT] && GET(STATE) == SNO_PORTRAIT);
        now += 2000000; settle();
        assert(GET(HID_ERRORS) == 1 && published == 0xc7 && count[SNS_HID_ORIENT] == 2);
        assert(last[SNS_HID_ORIENT][1] == 1u << SNO_PORTRAIT);
        puts("PASS RF01 transient HID registration failure and orientation replay");
        return 0;
    }
    assert(published == 0xc7 && GET(FOUND) == 0x87 && GET(ACTIVE) == 1);
    assert(stream[0] == SSC_MSG_SENSOR_CONFIG && hz[0] == 25 && !stream[1] && !stream[2]);
    // A cold boot should only vote for orientation. No automatic 120 s
    // fusion/gyro/magnetometer sampling or feature override.
    for (int i = 0; i < 5; ++i) {
        now += 30000000; vector(0, 0, 0, 0); settle();
        assert(!DETAIL(PROBE) && !GET(REQUESTS) && GET(ACTIVE) == 1);
        assert(!stream[1] && !stream[2] && !stream[7]);
    }
    uint8_t lastOrientation[9];
    assert(!sheng_motion_last(lastOrientation));
    // Measured SSC samples in clockwise order. Check the HID gravity
    // vector independently so remapping just the enum cannot pass.
    pose(g, 0, 0, SNO_LANDSCAPE_LEFT);     // Camera up, USB right.
    assert(abs((int32_t)load32(last[0]+1)+10000) <= 1 && !load32(last[0]+5));
    pose(0, g, 0, SNO_PORTRAIT);           // Camera right, USB down.
    assert(!load32(last[0]+1) && abs((int32_t)load32(last[0]+5)+10000) <= 1);
    pose(-g, 0, 0, SNO_LANDSCAPE_RIGHT);   // Camera down, USB left.
    assert(abs((int32_t)load32(last[0]+1)-10000) <= 1 && !load32(last[0]+5));
    pose(0, -g, 0, SNO_UPSIDE_DOWN);       // Camera left, USB up.
    assert(!load32(last[0]+1) && abs((int32_t)load32(last[0]+5)-10000) <= 1);
    pose(0, 0, -g, SNO_FACE_DOWN);
    pose(0, 0, g, SNO_FACE_UP);
    for (int i=0; i<10; ++i) { now += 40000; vector(0, 0, 0, 0); settle(); }
    assert(GET(STATE) == SNO_FACE_UP);
    settle();
    assert(last[SNS_HID_ORIENT][1] == 1u << SNO_FACE_UP);
    const uint8_t fast[9] = {2, 0x88, 0x13}; // 5 ms, capped at 100 Hz
    assert(sheng_motion_feature(0, fast, 2) < 0 && sheng_motion_feature(6, fast, 9) < 0);
    assert(!sheng_motion_feature(1, fast, 9));
    settle();
    assert(hz[1] == 100 && stream[1] && !stream[2]);
    vector(1, 1.25f, -0.5f, 0); settle();
    assert((int32_t)load32(last[1]+1) == 12500 && (int32_t)load32(last[1]+5) == -5000);
    assert(!sheng_motion_request(1, 0));
    settle(); assert(!stream[1]);
    sheng_motion_fusion_request(8, 20000);
    sheng_motion_fusion_request(4, 10000);
    settle();
    assert(GET(ACTIVE) == 0x87 && stream[2] && stream[7] == SSC_MSG_ON_CHANGE_CONFIG);
    // Zero bias belongs to this synthetic field only. Before a calibrated
    // solution arrives, level is allowed but magnetic north is not.
    now += 20000; vector(0, 0, 0, g); vector(1, 0, 0, 0); vector(2, 0, 30, -36); settle();
    assert(GET(FUSION) && !GET(NORTH));
    assert(number(last[SNS_HID_DEVMOTION] + 0x44) == -1.0f);
    assert(!(last[SNS_HID_DEVMOTION][2] & 8) && !(last[SNS_HID_DEVMOTION][3] & 0x24));
    uint8_t cal[32];
    SpbOut o;
    spb_out(&o, cal, sizeof cal);
    for (int i=0; i<3; ++i) spb_put_fixed32(&o, 1, bits(0));
    spb_put_varint(&o, 4, 3);
    event(1 + PaganiSensorMagCal, SSC_MSG_CAL_EVENT, cal, spb_done(&o)); settle();
    assert(GET(CALIBRATION));
    for (int i=0; i<120; ++i) {
        now += 20000; vector(0, 0, 0, g); vector(1, 0, 0, 0); vector(2, 0, 30, -36); settle();
    }
    const uint8_t *fused = last[SNS_HID_DEVMOTION];
    float hdg = number(fused+0x44);
    fprintf(stderr,"fused=%u north=%u hdg=%.3f flags=%02x%02x xyz=%u,%u,%u\n", GET(FUSION),GET(NORTH),hdg,fused[3],fused[2], GET(ACCEL), GET(GYRO), GET(MAG));
    assert(GET(FUSION) && GET(NORTH) && (hdg <= 1.f || hdg >= 359.f));
    assert(fabsf(number(fused+0x1c)) < .01f && fabsf(number(fused+0x20)) < .01f);
    assert((int32_t)load32(last[2]+5) == 300000);
    // A stopped gyro must not silently supply a stale quaternion.
    unsigned before = GET(FUSION);
    now += 500000; vector(0, 0, 0, g); vector(2, 0, 30, -36); settle();
    assert(GET(FUSION) == before && !GET(NORTH));
    // A wildly abnormal local field must not be forwarded as magnetic north.
    for (int i=0; i<12; ++i) {
        now += 20000; vector(0, 0, 0, g); vector(1, 0, 0, 0); vector(2, 900, 900, 100); settle();
    }
    assert(GET(FUSION) > before && !GET(NORTH) && number(fused+0x44) == -1.0f);
    assert(!(fused[2] & 8) && !(fused[3] & 0x24));
    sheng_motion_fusion_request(4, 0); settle(); assert(stream[1] && stream[2]);
    sheng_motion_display(0); settle();
    assert(!GET(ACTIVE) && !GET(SCREEN) && !GET(NORTH) && !sheng_motion_last(lastOrientation));
    unsigned saved = count[0];
    vector(0, g, 0, 0); settle(); assert(count[0] == saved);
    sheng_motion_display(1); settle();
    assert(!sheng_motion_last(lastOrientation) && GET(ACTIVE) == 0x87);
    pose(0, g, 0, SNO_PORTRAIT);
    // Both screen edges can precede the next worker iteration. The old
    // sample and replay must not escape into the new screen session.
    saved = count[0]; before = count[SNS_HID_ORIENT];
    vector(0, g, 0, 0);
    sheng_motion_display(0); sheng_motion_display(0);
    sheng_motion_display(1); sheng_motion_display(1); settle();
    assert(count[0] == saved && before == count[SNS_HID_ORIENT]);
    assert(!sheng_motion_last(lastOrientation) && !GET(STATE));
    pose(0, g, 0, SNO_PORTRAIT);
    for (int i=0; i<20; i++) vector(0, g, 0, 0);
    assert(GET(DROPS) == 4);
    saved = count[0];
    sheng_motion_link_down(); assert(!sheng_motion_last(lastOrientation)); settle();
    assert(count[0] == saved && GET(DROPS) == 20 && !GET(FOUND) && !sheng_motion_last(lastOrientation));
    no_mag = 1; announce(1); settle();
    assert(GET(FOUND) == 3 && (GET(ACTIVE)&3) == 3);
    for (int i=0; i<40; ++i) { now += 20000; vector(1,0,0,0); vector(0,0,0,g); settle(); }
    assert(GET(NORTH) == 0);
    announce(0); settle();
    assert(!GET(ACTIVE) && !GET(FOUND));
    no_mag = 0; announce(1); settle();
    assert(GET(ACTIVE) == 0x87 && GET(FOUND) == 0x87 && !unexpected && prior == 4);
    sheng_motion_fusion_request(8, 0); settle();
    assert(GET(ACTIVE) == 1 && !GET(HID_ERRORS) && !GET(SSC_ERRORS));
    puts("PASS RF01 QRTR, QMI, SSC, 6 orientations, gyro, level, north, screen and restart");
    return 0;
}
