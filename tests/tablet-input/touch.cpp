// SPDX-License-Identifier: BSD-2-Clause-Patent
// Board publisher and selected ShengHidInput adapter, with in-memory report capture.
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "NvtTouchCore.h"
#include "TouchLid.h"

static uint32_t sheng_contact_count;
static uint64_t sheng_contact_edges[128];
static uint64_t edgeTime;
static uint64_t mach_absolute_time() { return ++edgeTime * 1000u; }
static void absolutetime_to_nanoseconds(uint64_t ticks, uint64_t *ns) { *ns = ticks; }
static bool resting;
static bool touchResting() {return resting;}
static void (*gTouchSink)(void *);
static void *gTouchSinkContext;
static volatile uint32_t native_touch_seq, native_touch_count, native_touch_hid_reports;
static volatile int native_touch_ids[NVT_SLOTS], native_touch_xs[NVT_SLOTS], native_touch_ys[NVT_SLOTS];
static int ids[NVT_SLOTS], xs[NVT_SLOTS], ys[NVT_SLOTS];
static unsigned tracked;
static void trackStrokes(unsigned count, const int *id, const int *x, const int *y) {
    assert(count <= NVT_SLOTS);
    tracked = count;
    for (unsigned i = 0; i < count; ++i) {ids[i] = id[i]; xs[i] = x[i]; ys[i] = y[i];}
}
#include "publish.inc"

namespace edge {uint32_t native_touch_hid_multi[3];}
using IOReturn = int;
constexpr int kIOReturnSuccess = 0, kIOReturnNoMemory = -1, kIODirectionNone = 0;
constexpr unsigned TOUCH_FINGERS = 10;
using Report = std::array<unsigned char, 1 + TOUCH_FINGERS * 6 + 1>;
static void native_hid_input_observed(int event, int) {assert(event == 6);}
struct IOBufferMemoryDescriptor {
    Report data;
    static IOBufferMemoryDescriptor *withBytes(void *src, size_t n, int) {
        auto *buffer = new IOBufferMemoryDescriptor;
        assert(n == buffer->data.size());
        memcpy(buffer->data.data(), src, n);
        return buffer;
    }
};
#define OSSafeReleaseNULL(b) do {delete (b); (b) = nullptr;} while (0)
struct NativeHidInput {
    bool fail = false;
    Report output{};
    bool hasEventDriverCached() {return true;}
    IOReturn submitReport(IOBufferMemoryDescriptor *report) {
        if (fail) return kIOReturnNoMemory;
        output = report->data;
        return kIOReturnSuccess;
    }
    #include "touch.inc"
};

int main() {
    NativeHidInput hid;
    gTouchSinkContext = &hid;
    gTouchSink = [](void *ctx) {
        assert((native_touch_seq & 1u) == 0 && native_touch_count == tracked);
        for (unsigned i = 0; i < tracked; ++i) {
            assert(native_touch_ids[i] == ids[i] && native_touch_xs[i] == xs[i] && native_touch_ys[i] == ys[i]);
        }
        static_cast<NativeHidInput *>(ctx)->touchSend();
    };
    nvt_contact c[NVT_SLOTS] = {};
    for (int i = 0; i < NVT_SLOTS; ++i) {
        c[i].tracking_id = i + 1;
        c[i].x = 30479 - i;
        c[i].y = i;
    }
    const auto &r = hid.output;
    // The app switcher, a multitasking mode and the user's corner actions
    // belong to iPadOS. Here only check the contact stream delivered to HID.
    auto checkFinger = [&](unsigned slot, const nvt_contact &tip, unsigned state) {
        const auto *f = r.data() + 1 + slot * 6;
        assert(f[0] == state && f[1] == tip.tracking_id);
        assert((f[2] + 256 * f[3]) == tip.x * 32767 / 30479);
        assert((f[4] + 256 * f[5]) == (20319 - tip.y) * 32767 / 20319);
    };
    // Begin in every corner, move in by 64 panel pixels, lift at the last
    // position, then reuse the id. Panel Y is inverted before scaling.
    for (unsigned corner = 0; corner < 4; ++corner) {
        nvt_contact tip{};
        tip.tracking_id = 42;
        for (int inset = 0; inset <= 640; inset += 10) {
            tip.x = (corner & 1) ? 30479 - inset : inset;
            tip.y = (corner & 2) ? 20319 - inset : inset;
            publish(1, &tip);
            assert(r.back() == 1);
            checkFinger(0, tip, 3);
        }
        publish(0, nullptr);
        assert(r.back() == 1 && !hid.hasActiveSlots);
        checkFinger(0, tip, 2);
    }
    // Motion within a stroke must not consume edge entries or sample the clock.
    assert(sheng_contact_count == 8 && edgeTime == 8);
    for (uint32_t i = 0; i < 8; ++i)
        assert(sheng_contact_edges[i] == ((i + 1u) * 2u + (1u - i % 2u)));
    // Four and five fingers slide together in each direction, then lift.
    for (unsigned count : {4u, 5u}) {
        for (int direction : {-1, 1}) {
            nvt_contact tips[5]{};
            for (int step = 0; step <= 32; ++step) {
                for (unsigned i = 0; i < count; ++i) {
                    tips[i].tracking_id = 50 + i;
                    tips[i].x = 15000 + step * 300 * direction;
                    tips[i].y = 3000 + i * 3000;
                }
                publish(count, tips);
                assert(r.back() == count);
                for (unsigned i = 0; i < count; ++i) checkFinger(i, tips[i], 3);
            }
            publish(0, nullptr);
            assert(r.back() == count && !hid.hasActiveSlots);
            for (unsigned i = 0; i < count; ++i) checkFinger(i, tips[i], 2);
        }
    }
    publish(5, c);
    assert(r[0] == 3 && r.back() == 5 && r[1] == 3 && r[2] == 1);
    assert(r[3] == 255 && r[4] == 127 && r[5] == 255 && r[6] == 127);
    publish(4, c + 1);
    assert(r.back() == 5 && r[1] == 2 && r[2] == 1 && r[7] == 3 && r[8] == 2);
    // One lift for panel-off. No contact should appear until it wakes.
    resting = true;
    publish(4, c + 1);
    assert(r.back() == 4 && r[1] == 2 && r[2] == 2 && !hid.hasActiveSlots);
    const auto afterLift = native_touch_seq;
    publish(4, c + 1);
    assert(native_touch_seq == afterLift);
    assert(sheng_contact_count == 18 && !(sheng_contact_edges[17] & 1u));
    resting = false;
    publish(NVT_SLOTS + 50, c);
    assert(native_touch_count == NVT_SLOTS && r.back() == TOUCH_FINGERS);
    // All old IDs take priority for release. The next sensor update supplies the new set.
    for (auto &finger : c) finger.tracking_id += 20;
    publish(NVT_SLOTS, c);
    for (unsigned j = 0; j < TOUCH_FINGERS; ++j) assert(r[1 + j * 6] == 2 && r[2 + j * 6] == j + 1);
    publish(4, c);
    assert(r.back() == 4 && r[2] == 21);
    const auto seq = hid.lastSeq;
    hid.fail = true;
    publish(0, nullptr);
    assert(hid.touchRetry && hid.lastSeq == seq && hid.prevIds[0] == 21);
    hid.fail = false;
    hid.touchSend();
    assert(!hid.touchRetry && hid.lastSeq == native_touch_seq && hid.prevIds[0] == -1);
    assert(r.back() == 4 && r[1] == 2 && r[2] == 21);
    auto submitted = native_touch_hid_reports;
    hid.touchSend();
    assert(native_touch_hid_reports == submitted);
    c[1].tracking_id = c[0].tracking_id + 256;
    c[2].tracking_id = -1;
    c[0].x = -5;
    c[0].y = 30000;
    publish(3, c);
    assert(r.back() == 1 && !r[3] && !r[4] && !r[5] && !r[6]);
    puts("PASS touch: board snapshot, bounds, mirrored axes, ID changes, release, wake, HID retry");
}
