// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "ShengAudioInit.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <new>
#include <initializer_list>

using IOReturn = int;
using IOOptionBits = unsigned;
using UInt32 = uint32_t;
using task_t = void *;
constexpr IOReturn kIOReturnSuccess = 0, kIOReturnBadArgument = -50;
constexpr uint32_t NATIVE_IOA2_EP_SPEAKER = 1, NATIVE_IOA2_EP_MIC = 4;
constexpr uint32_t NATIVE_IOA2_RATE = 48000, NATIVE_IOA2_RING_FRAMES = 8192;
constexpr bool kOSBooleanTrue = true, kOSBooleanFalse = false;
struct NativeIOA2Config {
    uint32_t endpoint_mask = 5, speaker_channels = 8, mic_channels = 4;
    uint32_t in_latency_frames = 0, in_safety_frames = 0, out_latency_frames = 0, out_safety_frames = 0;
    const char *manufacturer = "Test";
} gConfig;
struct {uint32_t latency_frames{}, safety_frames{};} gActuatorCfg;
struct NativeIOA2Slew {};
struct IOService {};
struct IOUserClient {};
struct IOMemoryDescriptor {int retains = 0; void retain() { ++retains; }} rings[3];
using IOBufferMemoryDescriptor = IOMemoryDescriptor;
IOBufferMemoryDescriptor *gRingMems[] = {rings, rings + 1, rings + 2};
volatile uint32_t sheng_ioa2_init[SAI_ENDPOINTS][SAI_COUNT]{};
unsigned calls, fails, failAt, drop, devices, objects, attached, starts, streams, attachAt, refuseStart;
uint32_t tick;
static uint64_t mach_absolute_time() { return ++tick; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t * 1000000u; }
static void incServiceCounter(unsigned index) {assert(index == 5); ++streams;}
static bool good() {
    ++calls;
    if (calls == failAt || drop) { ++fails; return false; }
    return true;
}
static bool *IOSimpleLockAlloc() { static bool ok; return good() ? &ok : nullptr; }
#define OSSafeReleaseNULL(v) do { if (v) { (v)->release(); (v) = nullptr; } } while (0)
struct Mock {
    Mock() { ++objects; }
    virtual ~Mock() { --objects; }
    void release() { delete this; }
    template<class... T> bool setObject(T...) { return good(); }
    template<class T> static T *make() { return good() ? new T : nullptr; }
};
struct OSNumber : Mock { static OSNumber *withNumber(uint64_t, unsigned) {return make<OSNumber>();} };
struct OSString : Mock { static OSString *withCString(const char *) {return make<OSString>();} };
struct OSData : Mock { static OSData *withBytes(const void *, unsigned) { return make<OSData>(); } };
struct OSArray : Mock { static OSArray *withCapacity(unsigned) {return make<OSArray>();} };
struct OSDictionary : Mock { static OSDictionary *withCapacity(unsigned) {return make<OSDictionary>();} };
struct IOAudio2Device {
    virtual ~IOAudio2Device() = default;
    virtual bool start(IOService *) = 0;
    virtual IOReturn newUserClient(task_t, void *, UInt32, OSDictionary *, IOUserClient **) = 0;
    virtual IOReturn clientMemoryForType(uint32_t, IOOptionBits *, IOMemoryDescriptor **) = 0;
    virtual IOReturn getIOBufferForStream(uint32_t, IOOptionBits *, IOMemoryDescriptor **) = 0;
};
int expectRc; task_t task; void *security; OSDictionary *properties;
IOUserClient **clientOut; IOOptionBits *mapOptions; IOMemoryDescriptor **mapMem;
static int sheng_super_client(IOAudio2Device *, task_t t, void *s, UInt32 type, OSDictionary *props, IOUserClient **c) {
    assert(t == task && s == security && type == 42 && props == properties && c == clientOut);
    return expectRc;
}
static int sheng_super_memory(IOAudio2Device *, uint32_t type, IOOptionBits *o, IOMemoryDescriptor **m) {
    assert(type == 89 && o == mapOptions && m == mapMem);
    return expectRc;
}
static bool native_ioa2_super_start(IOAudio2Device *, IOService *) {
    assert(attached == 2 && objects == 0);
    assert(sheng_ioa2_init[0][SAI_PREPARED_MS] && sheng_ioa2_init[1][SAI_PREPARED_MS]);
    return ++starts != refuseStart;
}
struct NativeIOA2Device;
struct OSMetaClass { static NativeIOA2Device *allocClassWithName(const char *); };
#define OSDynamicCast(type,expr) (expr)
