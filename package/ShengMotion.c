/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* sheng QSH transport and HID policy. No second router, loader, or ALS
 * client. The ADSP receive path never invokes IOKit or waits for motion. */
#include "ShengMotion.h"
#include "SensorsHid.h"

#define LOAD(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x), (v), __ATOMIC_RELEASE)
#define STAT(k,v) STORE(native_motion_stats[k], (uint32_t)(v))
#define COUNT(k) ((void)__atomic_fetch_add(&native_motion_stats[k], 1u, __ATOMIC_RELAXED))
#define BIT(k) (1u << (k))

enum { PortBase = 0x4010, Slots = 16, MaxBytes = 1200 - QCOM_QRTR_HEADER };
static const uint8_t connections[] = {
    SNS_CONN_LOOKUP, 1 + PaganiSensorAccel, 1 + PaganiSensorGyro, 1 + PaganiSensorMag, 1 + PaganiSensorMagCal
};
/* The packer pairs this object with the USB-down display mount. */
__attribute__((used)) const char sheng_motion_frame_stamp[] = "sheng-motion-usb-down-v1";
static const SnsConfig config = {
    .mode = 3, .orient = 1, .compass = 1, .compass_mode = SNS_COMPASS_MODE_FUSION,
    /* SSC already accounts for the chip mounts. In the shared portrait
     * frame gravity is -Y with USB down and -X with the camera above.
     * Keep fusion, calibration and HID in that frame. The display mount
     * alone accounts for the landscape framebuffer. */
    .axes = {
        [PaganiSensorAccel] = {{0,1,2}, {0,0,0}},
        [PaganiSensorGyro]  = {{0,1,2}, {0,0,0}},
        [PaganiSensorMag]   = {{0,1,2}, {0,0,0}},
    },
    .type = {[PaganiSensorAccel] = "accel", [PaganiSensorGyro] = "gyro",
             [PaganiSensorMag] = "mag", [PaganiSensorMagCal] = "mag_cal"}
};

typedef struct {
    uint32_t generation, panel, conn, node, port, size;
    uint8_t bytes[MaxBytes];
} Packet;

_Static_assert(MOTION_COUNT == 19, "Update the BootLog and USB counter layouts together");
uint32_t native_motion_stats[MOTION_COUNT];
uint32_t sheng_motion_detail[MS_COUNT] = {[MS_VERSION] = 1};
uint32_t sheng_motion_delivery[SD_COUNT] = {[SD_VERSION] = 1};
_Static_assert(SD_COUNT == 25 && PaganiSensorAccel == 0 && PaganiSensorGyro == 1 &&
               PaganiSensorMag == 2 && SNS_HID_ORIENT == 6, "RF01B delivery schema");
static void demand_update(unsigned index, uint32_t interval)
{
    __atomic_fetch_add(sheng_motion_delivery + SD_ACCEL_CALLS + index, 1u, __ATOMIC_RELAXED);
    if (interval) __atomic_fetch_add(sheng_motion_delivery + SD_ACCEL_ON + index, 1u, __ATOMIC_RELAXED);
}
#define DETAIL(k,v) STORE(sheng_motion_detail[k], (uint32_t)(v))
#define ADD(k) ((void)__atomic_fetch_add(&sheng_motion_detail[k], 1u, __ATOMIC_RELAXED))
_Static_assert(MS_COUNT == 28, "Update the RF01A USB reader when changing counters");
static struct {
    QcomQrtr *router;
    QcomQrtrServiceEvent prior;
    void *priorCtx;
    uint32_t seq, node, port, instance;
    /* SPSC. Only linkReceive advances write, only the worker advances read.
     * Link notifications are independent, even if the packet ring is full. */
    Packet packet[Slots];
    uint32_t read, write;
    uint32_t attached, requested[3], fusion[2], replay;
    uint32_t panel, applied; /* parity = blank, counter detects fast blank/unblank */
    uint32_t lastPanel, lastLink;
    uint64_t seen[3], retryAt;
    uint32_t wanted, autoReplay, clientLive;
    uint64_t client, replayAfter;
    uint64_t lastAccel;
    uint32_t delivered;
    uint64_t last; /* absolute microseconds at orientation change, state in low byte */
    SnsCore core;
    uint32_t consumed, screen, published, present;
} g;

static uint64_t clock_ms(void *context)
{
    (void)context;
    return sheng_motion_now_us() / 1000u;
}

static void change(uint32_t node, uint32_t port, uint32_t instance)
{
    if (LOAD(g.node) == node && LOAD(g.port) == port && LOAD(g.instance) == instance) return;
    __atomic_add_fetch(&g.seq, 1u, __ATOMIC_ACQ_REL);
    STORE(g.last, 0);
    STORE(g.node, node);
    STORE(g.port, port);
    STORE(g.instance, instance);
    __atomic_add_fetch(&g.seq, 1u, __ATOMIC_RELEASE);
    sheng_motion_signal();
}

void sheng_motion_link_down(void)
{
    if (LOAD(g.attached)) change(0, 0, 0);
}

static void service(void *ctx, QcomQrtr *q, uint32_t id, uint32_t instance, uint32_t node, uint32_t port, int added)
{
    (void)ctx;
    if (g.prior) g.prior(g.priorCtx, q, id, instance, node, port, added);
    if (!node || node == q->local_node || node == QCOM_QRTR_NODE_BROADCAST || !port || port >= QCOM_QRTR_PORT_CTRL) return;
    const int same = node == LOAD(g.node) && port == LOAD(g.port);
    if (added && id == SSC_QMI_SERVICE) {
        if (same || !LOAD(g.node)) change(node, port, instance);
    } else if (same) sheng_motion_link_down();
}

static void receive(void *ctx, QcomQrtr *q, uint32_t dst, uint32_t node, uint32_t port, const uint8_t *data, uint32_t n)
{
    (void)ctx;
    (void)q;
    uint32_t wr = LOAD(g.write);
    if (!data || n < SSC_QMI_HEADER || n > MaxBytes || node != LOAD(g.node) || port != LOAD(g.port) ||
        !node || !port || wr - LOAD(g.read) >= Slots) {
        COUNT(MOTION_DROPS);
        return;
    }
    Packet *p = &g.packet[wr % Slots];
    p->generation = LOAD(g.seq);
    p->panel = LOAD(g.panel);
    p->node = node;
    p->port = port;
    p->conn = dst - PortBase;
    p->size = n;
    __builtin_memcpy(p->bytes, data, n);
    STORE(g.write, wr + 1);
    sheng_motion_signal();
}

void sheng_motion_attach(QcomQrtr *q)
{
    if (!q || LOAD(g.attached)) return;
    /* Reserve the entire set or leave every existing client alone. */
    if (q->local_count + sizeof connections > QCOM_QRTR_MAX_LOCAL) goto failed;
    for (unsigned i = 0; i < q->local_count; i++)
        for (unsigned k = 0; k < sizeof connections; k++)
            if (q->local[i].port == PortBase + connections[k]) goto failed;
    g.router = q;
    g.prior = q->service_hook;
    g.priorCtx = q->service_hook_context;
    for (unsigned k = 0; k < sizeof connections; k++) {
        if (qcom_qrtr_add_service(q, 0, 0, PortBase + connections[k], receive, 0)) {
            q->local_count -= k;
            goto failed;
        }
    }
    qcom_qrtr_set_service_hook(q, service, 0);
    STAT(MOTION_LINK, 1);
    STORE(g.attached, 1);
    sheng_motion_signal();
    return;
failed:
    STAT(MOTION_LINK, -1);
}

int sheng_motion_ready(void)
{
    return LOAD(g.attached) != 0;
}

static int send_request(void *ctx, unsigned conn, uint32_t node, uint32_t port, const uint8_t *bytes, uint32_t n)
{
    (void)ctx;
    if (!g.consumed || g.consumed != LOAD(g.seq) || !n || n > MaxBytes) return -1;
    for (unsigned i = 0; i < sizeof connections; ++i)
        if (conn == connections[i]) return qcom_qrtr_send_data(g.router, PortBase + conn, node, port, bytes, n);
    return -1;
}

void sheng_motion_display(int active)
{
    uint32_t off = active ? 0u : 1u;
    uint32_t current = LOAD(g.panel);
    do {
        if ((current & 1u) == off) return;
    } while (!__atomic_compare_exchange_n(&g.panel, &current, current + 1u, 0,
                                           __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
    if (off) STORE(g.last, 0);
    sheng_motion_signal();
}

int sheng_motion_request(unsigned kind, uint32_t interval)
{
    if (kind > PaganiSensorMag) return -1;
    if (interval && interval < 10000u) interval = 10000u;
    if (interval > 1000000u) interval = 1000000u;
    COUNT(MOTION_REQUESTS);
    demand_update(kind, interval);
    if (__atomic_exchange_n(&g.requested[kind], interval, __ATOMIC_ACQ_REL) != interval) sheng_motion_signal();
    return 0;
}

void sheng_motion_fusion_request(uint32_t usage, uint32_t interval)
{
    if (usage != 4 && usage != 8) return;
    if (interval && interval < 10000u) interval = 10000u;
    if (interval > 1000000u) interval = 1000000u;
    COUNT(MOTION_REQUESTS);
    demand_update(usage == 4 ? 3u : 4u, interval);
    if (__atomic_exchange_n(&g.fusion[usage == 4], interval, __ATOMIC_ACQ_REL) != interval) sheng_motion_signal();
}

int sheng_motion_feature(unsigned kind, const uint8_t *p, uint32_t n)
{
    if (!p || kind > PaganiSensorMag) return -1;
    if ((n == 9 || n == 5) && p[0] == 2) { ++p; --n; }
    if (n != 4 && n != 8) return -1;
    uint32_t interval = p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
    return sheng_motion_request(kind, interval);
}

static void emit(unsigned kind, const uint8_t *p, unsigned n, unsigned counter)
{
    if (!g.screen || g.applied != LOAD(g.panel) || g.consumed != LOAD(g.seq) || !(g.published & BIT(kind))) return;
    int result = sheng_motion_report(kind, p, n);
    if (result < 0) COUNT(MOTION_HID_ERRORS);
    else if (!result) COUNT(counter);
}

static void sample(void *ctx, const SnsSample *s)
{
    (void)ctx;
    if (s->kind > PaganiSensorMag) return;
    g.seen[s->kind] = sheng_motion_now_us();
    if (s->kind == PaganiSensorAccel) STORE(g.lastAccel, g.seen[s->kind]);
    if (s->kind == PaganiSensorGyro) ADD(MS_GYRO_SAMPLES);
    if (s->kind == PaganiSensorMag) ADD(MS_MAG_SAMPLES);
    /* Same signed 32-bit decimal exponent -4 as FuxiSensorsHidLog.c.
     * The three independent streams carry g, rad/s and microtesla. */
    uint8_t report[13] = {1};
    for (unsigned i = 0; i < 3; ++i) {
        uint32_t v = (uint32_t)((int64_t)s->value[i] * 10000 / 65536);
        for (unsigned b = 0; b < 4; ++b) report[1 + 4 * i + b] = (uint8_t)(v >> (8 * b));
    }
    emit(s->kind, report, sizeof report, MOTION_ACCEL + s->kind);
}

static void stamp(uint8_t *out, uint64_t us)
{
    for (int i = 0; i < 8; ++i) out[i] = (uint8_t)(us >> (8 * i));
}

static void orientation(void *ctx, int state)
{
    (void)ctx;
    uint8_t bytes[10];
    if (!g.screen || g.applied != LOAD(g.panel) || g.consumed != LOAD(g.seq) ||
        state <= SNO_UNKNOWN || !sns_hid_orient_report(state, bytes)) return;
    uint64_t us = sheng_motion_now_us();
    ADD(MS_POSES);
    STORE(g.lastPanel, g.applied);
    STORE(g.lastLink, g.consumed);
    STORE(g.last, (us << 8) | (unsigned)state);
    STAT(MOTION_STATE, state);
    stamp(bytes + 2, us);
    // IOHIDEventDriver recognises only a rising edge. After a blank or
    // hub restart the previous value may be latched in the HID element.
    if (g.delivered == (unsigned)state) {
        uint8_t clear[10] = {1};
        stamp(clear + 2, us);
        emit(SNS_HID_ORIENT, clear, sizeof clear, MOTION_ORIENT);
    }
    emit(SNS_HID_ORIENT, bytes, sizeof bytes, MOTION_ORIENT);
    g.delivered = (uint32_t)state;
    if (g.autoReplay && us / 1000 >= g.replayAfter) g.autoReplay = 0;
}

int sheng_motion_last(uint8_t reply[9])
{
    const uint64_t seen = LOAD(g.last);
    const uint64_t sample = LOAD(g.lastAccel), now = sheng_motion_now_us();
    /* Allow a two-second registration retry while bounding a stalled hub. */
    if (!reply || !seen || !sample || now < sample || now - sample >= 3000000u ||
        LOAD(g.lastPanel) != LOAD(g.panel) || LOAD(g.lastLink) != LOAD(g.seq) ||
        seen != LOAD(g.last)) return 0;
    reply[0] = (uint8_t)seen;
    /* A held pose remains valid while fresh accelerometer samples arrive. */
    stamp(reply + 1, now);
    return 1;
}

/* The initial pose may predate the IOHIDEventDriver's first client.
 * Support both a normal input report read and one replay after a new
 * subscriber joins. Never send a guessed pose. */
int sheng_motion_input_report(uint8_t report[10])
{
    uint8_t current[9];
    if (!report || !sheng_motion_last(current) || !current[0] || current[0] >= SNO_STATES) return 0;
    report[0] = 1;
    report[1] = (uint8_t)(1u << current[0]);
    __builtin_memcpy(report + 2, current + 1, 8);
    return 1;
}

void sheng_motion_driver_state(unsigned flags, uint64_t client)
{
    const int live = client && (flags & MS_DRIVER_BOUND) && (flags & MS_DRIVER_CLIENT);
    DETAIL(MS_DRIVER, flags);
    if (!live) {
        g.clientLive = g.autoReplay = 0;
        return;
    }
    if (g.clientLive && g.client == client) return;
    g.client = client;
    g.clientLive = 1;
    ADD(MS_EPOCH);
    g.autoReplay = 1;
    g.replayAfter = clock_ms(0) + 350;
}

/* Require recent inputs even when a hub keeps one stream alive across
 * interruption of another one. A quaternion can be valid without north. */
static int fresh(unsigned kind, uint64_t now)
{
    const uint64_t when = g.seen[kind];
    uint32_t limit = g.core.compass_demand_us;
    if (limit > 1000000u) limit = 1000000u;
    if (limit < 100000u) limit = 100000u;
    return when && now >= when && now - when <= 3u * limit;
}

static int north_valid(uint64_t now)
{
    return g.core.compass.has_trusted_mag_cal && g.core.compass.mag_valid &&
           !g.core.compass.mag_disturbed && fresh(PaganiSensorMag, now);
}

static void compass(void *ctx, uint64_t ticks, const uint8_t report[SNS_COMPASS_REPORT_BYTES], int32_t heading)
{
    (void)ctx;
    (void)ticks;
    (void)heading;
    /* The first octet is the CoreMotion wire version. This is an event
     * payload, not the report ID of a generic HID device. */
    uint32_t flags = report[2] | ((uint32_t)report[3] << 8);
    const uint64_t now = sheng_motion_now_us();
    if (!g.core.compass.accel_valid || !g.core.compass.gyro_valid || !(flags & 4u) ||
        !fresh(PaganiSensorAccel, now) || !fresh(PaganiSensorGyro, now)) {
        STAT(MOTION_NORTH, 0);
        return;
    }
    const int north = north_valid(now) && (flags & 0x2408u) == 0x2408u;
    STAT(MOTION_NORTH, north);
    ADD(MS_FUSED);
    if (north) ADD(MS_NORTH);
    if (!LOAD(g.fusion[0]) && !LOAD(g.fusion[1])) return;
    if (north) {
        emit(SNS_HID_DEVMOTION, report, SNS_COMPASS_REPORT_BYTES, MOTION_FUSION);
    } else {
        /* Do not advertise a cached magnetic fix when the hub loses
         * calibration or a field disturbance invalidates the solution. */
        uint8_t relative[SNS_COMPASS_REPORT_BYTES];
        __builtin_memcpy(relative, report, sizeof relative);
        relative[2] &= 0xf7u;  /* yaw */
        relative[3] &= 0xdbu;  /* compass calibration and north */
        const uint32_t invalid = 0xbf800000u; /* -1.0f */
        __builtin_memcpy(relative + 0x44, &invalid, 4);
        __builtin_memcpy(relative + 0x48, &invalid, 4);
        emit(SNS_HID_DEVMOTION, relative, sizeof relative, MOTION_FUSION);
    }
}

static void publish(unsigned kind)
{
    if (kind >= SNS_HID_KINDS) return;
    g.wanted |= BIT(kind);
    if (g.published & BIT(kind)) return;
    if (sheng_motion_publish(kind)) {
        COUNT(MOTION_HID_ERRORS);
        g.retryAt = clock_ms(0) + 2000;
        return;
    }
    g.published |= BIT(kind);
    STAT(MOTION_PUBLISHED, g.published);
}

static void found(void *ctx, unsigned kind)
{
    (void)ctx;
    if (kind > PaganiSensorMag && kind != PaganiSensorMagCal) return;
    g.present |= BIT(kind);
    STAT(MOTION_FOUND, g.present);
    if (kind <= PaganiSensorMag) publish(kind);
    if (kind == PaganiSensorAccel) publish(SNS_HID_ORIENT);
    if ((g.present & 3) == 3) publish(SNS_HID_DEVMOTION);
}

void sheng_motion_begin(void)
{
    static const SnsOps ops = {
        .now_ms = clock_ms, .send = send_request, .sample = sample, .found = found,
        .orientation = orientation, .compass = compass
    };
    sns_core_init(&g.core, &ops, &config);
}

/* Register the known tablet endpoints with IOHIDResource during input
 * startup. Discovery and active masks still come exclusively from SSC. */
void sheng_motion_start_ui(void)
{
    publish(PaganiSensorAccel);
    publish(PaganiSensorGyro);
    publish(PaganiSensorMag);
    publish(SNS_HID_ORIENT);
}

/* Keep discovery, configuration replies and calibration during transitions.
 * Discard queued axis samples from the old display session. */
static int old_sample(const Packet *p)
{
    if ((p->panel == g.applied && g.screen) || p->conn == SNS_CONN_LOOKUP ||
        p->bytes[0] != SSC_QMI_INDICATION) return 0;
    SscQmi q;
    SscEvents batch;
    SscEvent item;
    int has;
    uint64_t client;
    const uint8_t *message;
    uint32_t length;
    if (ssc_qmi_parse(p->bytes, p->size, &q) || ssc_qmi_report(&q, &has, &client, &message, &length) ||
        ssc_events_open(&batch, message, length)) return 0;
    while (ssc_events_next(&batch, &item) > 0) if (item.msg_id == SSC_MSG_SENSOR_EVENT) return 1;
    return 0;
}

uint32_t sheng_motion_step(void)
{
    uint32_t gen = LOAD(g.seq);
    if (gen & 1u) return 1;
    uint32_t panel = LOAD(g.panel), screen = !(panel & 1u);
    if (panel != g.applied || screen != g.screen || gen != g.consumed) {
        g.applied = panel;
        if (!screen) g.autoReplay = 0;
        DETAIL(MS_HID_STATE, 0);
        STORE(g.lastAccel, 0);
        __builtin_memset(g.seen, 0, sizeof g.seen);
        if (gen == g.consumed && g.core.compass_demand_us) sns_compass_reset_session(&g.core.compass);
        g.core.compass.accel_valid = g.core.compass.gyro_valid = g.core.compass.mag_valid = 0;
        STORE(g.last, 0);
        STAT(MOTION_STATE, SNO_UNKNOWN);
        STAT(MOTION_NORTH, 0);
        sno_init(&g.core.orient);
        g.core.cfg.orient = g.screen = screen;
        STAT(MOTION_SCREEN, screen);
    }
    if (gen != g.consumed) {
        uint32_t node = LOAD(g.node), port = LOAD(g.port), instance = LOAD(g.instance);
        if (gen != LOAD(g.seq)) return 1;
        g.consumed = gen;
        g.present = g.wanted = 0;
        g.retryAt = 0;
        STAT(MOTION_FOUND, 0);
        STAT(MOTION_LINK, node ? 2 : 1);
        STAT(MOTION_GENERATION, gen / 2);
        sns_core_server(&g.core, node != 0, node, port, instance, gen);
    }
    for (unsigned i = 0; i <= PaganiSensorMag; i++) {
        uint32_t interval = LOAD(g.requested[i]);
        STORE(sheng_motion_delivery[SD_ACCEL_US + i], interval);
        sns_core_demand(&g.core, i, screen ? interval : 0);
    }
    uint32_t a = LOAD(g.fusion[0]), b = LOAD(g.fusion[1]);
    uint32_t us = !a || (b && b < a) ? b : a;
    STORE(sheng_motion_delivery[SD_DEV_US], b);
    STORE(sheng_motion_delivery[SD_COMPASS_US], a);
    DETAIL(MS_REQUESTED, us);
    /* No fixed-duration boot vote. The subscribers own this stream. */
    sns_core_compass_demand(&g.core, screen ? us : 0);
    const uint32_t stop = LOAD(g.write);
    uint32_t rd = LOAD(g.read);
    while (rd != stop) {
        const Packet *p = &g.packet[rd % Slots];
        if (gen != LOAD(g.seq) || panel != LOAD(g.panel)) return 1;
        if (p->generation != gen) COUNT(MOTION_DROPS);
        else if (!old_sample(p)) sns_core_receive(&g.core, p->conn, p->node, p->port, p->bytes, p->size);
        ++rd;
        STORE(g.read, rd);
    }
    if (gen != LOAD(g.seq) || panel != LOAD(g.panel)) return 1;
    if (screen && (g.wanted & ~g.published) && clock_ms(0) >= g.retryAt) {
        const unsigned missing = g.wanted & ~g.published;
        for (unsigned i = 0; i < SNS_HID_KINDS; ++i)
            if (missing & BIT(i)) publish(i);
        if (missing & g.published & BIT(SNS_HID_ORIENT)) STORE(g.replay, 1);
    }
    const uint64_t time = sheng_motion_now_us();
    const int delayed = g.autoReplay && g.clientLive && time / 1000 >= g.replayAfter;
    if ((__atomic_exchange_n(&g.replay, 0, __ATOMIC_ACQ_REL) || delayed) && g.screen &&
        LOAD(g.last) && (g.published & BIT(SNS_HID_ORIENT))) {
        uint8_t current[10], reset[10] = {1};
        if (sheng_motion_input_report(current)) {
            stamp(reset + 2, time);
            emit(SNS_HID_ORIENT, reset, sizeof reset, MOTION_ORIENT);
            emit(SNS_HID_ORIENT, current, sizeof current, MOTION_ORIENT);
            ADD(MS_REPLAYS);
            if (delayed) ADD(MS_AUTO_REPLAYS);
            g.autoReplay = 0;
        }
    }
    sns_core_tick(&g.core);
    unsigned active = 0;
    for (unsigned i = 0; i < PaganiSensorKinds; ++i) if (g.core.sensor[i].active) active |= BIT(i);
    uint64_t at = sheng_motion_now_us();
    if (!g.core.compass_demand_us || !north_valid(at) || !fresh(PaganiSensorAccel, at) ||
        !fresh(PaganiSensorGyro, at)) STAT(MOTION_NORTH, 0);
    STAT(MOTION_ACTIVE, active);
    STAT(MOTION_SSC_ERRORS, g.core.malformed + g.core.failures + g.core.refused + g.core.stale);
    STAT(MOTION_CALIBRATION, g.core.compass.has_trusted_mag_cal);
    uint32_t idle = sns_core_idle_ms(&g.core);
    if (g.autoReplay && g.clientLive && g.screen && at / 1000 < g.replayAfter &&
        idle > g.replayAfter - at / 1000)
        idle = (uint32_t)(g.replayAfter - at / 1000);
    return idle;
}
