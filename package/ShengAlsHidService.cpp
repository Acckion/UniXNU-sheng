// SPDX-License-Identifier: BSD-2-Clause-Patent
// Native IOHIDEventService for the SM8550 ADSP QSH Ambient Light Sensor.
// UsagePage 0xFF00 / Usage 0x04 carries calibrated lux. System policy decides
// if and how to use these events. Only macOS needs the display container ID.
#include <IOKit/hid/IOHIDEventService.h>
#include <IOKit/hid/IOHIDEvent.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <libkern/c++/OSData.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSString.h>
#include <kern/clock.h>
#include <mach/mach_time.h>
#include <string.h>
#include "ShengAlsHidCore.h"
#ifdef SHENG_ALS_24A446
#include <kern/thread_call.h>
extern "C" uint32_t sheng_tablet_als_reading(void);
static_assert(sizeof(IOHIDEventService) == 200, "J820AP IOHIDEventService ABI");
#endif

// [0] stage (0=off, 1=started, <0=err), [1] reports_in, [2] events_dispatched, [3] copy_events,
// [4] report_interval_sets, [5] last_lux, [6] report_interval_us, [7] reserved
extern "C" {
volatile int32_t native_als_hid_stats[8];
}

class ShengAlsHidService;
static ShengAlsHidService *volatile gAlsHidService = nullptr;

class ShengAlsHidService : public IOHIDEventService {
    OSDeclareDefaultStructors(ShengAlsHidService)

    IOWorkLoop *workLoop = nullptr;
#ifndef SHENG_ALS_24A446
    IOTimerEventSource *dispatchTimer = nullptr;
#endif
    IOLock *stateLock = nullptr;
    OSString *transportStr = nullptr;
    OSString *manufacturerStr = nullptr;
    OSString *productStr = nullptr;

    ShengAlsHidFilter filter{};
#ifndef SHENG_ALS_24A446
    uint32_t pendingMlux = 0u;
    uint32_t lastLux = 0u;
    bool pendingValid = false;
    bool hasSample = false;
#endif

    static uint64_t nowMs() {
        uint64_t ns = 0;
        absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
        return ns / NSEC_PER_MSEC;
    }

#ifndef SHENG_ALS_24A446
    void publishContainerID() {
        uint64_t seed = 0;
        if (IORegistryEntry *chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane)) {
            OSData *id = OSDynamicCast(OSData, chosen->getProperty("unique-chip-id"));
            if (id && id->getLength() >= sizeof(seed)) {
                memcpy(&seed, id->getBytesNoCopy(), sizeof(seed));
            }
            chosen->release();
        }
        char uuid[37];
        sheng_als_format_container_uuid(seed, uuid);
        setProperty("kUSBContainerID", uuid);
    }

    static void dispatchTimerFired(OSObject *owner, IOTimerEventSource *) {
        ShengAlsHidService *self = OSDynamicCast(ShengAlsHidService, owner);
        if (self) self->flushPending();
    }

    void flushPending() {
        if (!stateLock) return;
        uint32_t mlux = 0u;
        bool valid = false;
        IOLockLock(stateLock);
        if (pendingValid) {
            mlux = pendingMlux;
            pendingValid = false;
            valid = true;
        }
        IOLockUnlock(stateLock);
        if (!valid) return;
#else
public:
    // Already on the serial relay worker. No additional timer or panel work.
    void reportReading(uint32_t reading) {
        if (!reading) {
            IOLockLock(stateLock);
            filter.has_dispatched = 0;
            IOLockUnlock(stateLock);
            removeProperty("CurrentLux");
            return;
        }
        const uint32_t mlux = reading - 1u;
        native_als_hid_stats[1] = native_als_hid_stats[1] + 1;
#endif

        const uint32_t lux = sheng_als_mlux_to_lux(mlux);
        const uint64_t ms = nowMs();
        bool emit = false;
        IOLockLock(stateLock);
#ifndef SHENG_ALS_24A446
        lastLux = lux;
        hasSample = true;
#endif
        emit = sheng_als_hid_filter_accept(&filter, lux, ms) != 0;
        IOLockUnlock(stateLock);

        native_als_hid_stats[5] = static_cast<int32_t>(lux);
        if (!emit) return;
#ifdef SHENG_ALS_24A446
        if (reading != sheng_tablet_als_reading()) return;
#endif

        setProperty("CurrentLux", static_cast<unsigned long long>(lux), 32);
        IOHIDEvent *event = IOHIDEvent::ambientLightSensorEvent(
            mach_absolute_time(), lux, 0u, 0u, 0u, 0u, 0u);
        if (event) {
            dispatchEvent(event, 0u);
            event->release();
            native_als_hid_stats[2] = native_als_hid_stats[2] + 1;
#ifdef SHENG_ALS_24A446
            setProperty("EventsDispatched", (unsigned long long)native_als_hid_stats[2], 32);
            setProperty("CopyEvents", (unsigned long long)native_als_hid_stats[3], 32);
#endif
        }
    }

public:
    IOWorkLoop *getWorkLoop() const override {
        return workLoop;
    }

    bool handleStart(IOService *provider) override {
        if (!IOHIDEventService::handleStart(provider)) return false;

        stateLock = IOLockAlloc();
        workLoop = IOWorkLoop::workLoop();
        if (!stateLock || !workLoop) return false;

#ifndef SHENG_ALS_24A446
        dispatchTimer = IOTimerEventSource::timerEventSource(this, &ShengAlsHidService::dispatchTimerFired);
        if (!dispatchTimer || workLoop->addEventSource(dispatchTimer) != kIOReturnSuccess) {
            OSSafeReleaseNULL(dispatchTimer);
            return false;
        }
#endif

        transportStr = OSString::withCString("ADSP");
        manufacturerStr = OSString::withCString("Xiaomi");
        productStr = OSString::withCString("als");
        if (!transportStr || !manufacturerStr || !productStr) return false;

        sheng_als_hid_filter_init(&filter, SHENG_ALS_HID_DEFAULT_INTERVAL_US);

        setProperty("Built-In", true);
        setProperty("HIDServiceSupport", true);
#ifdef SHENG_ALS_24A446
        // One physical Xiaomi sensor. Publish only the implemented report
        // interval capability. No color, factory calibration or AOP identity.
        setProperty("PrimaryUsagePage", (unsigned long long)getPrimaryUsagePage(), 32);
        setProperty("PrimaryUsage", (unsigned long long)getPrimaryUsage(), 32);
        setProperty("SensorPropertySupported", 1ULL, 32);
#else
        setProperty("Orientation", 1ULL, 32);
        setProperty("Placement", 1ULL, 32);
        setProperty("ALSSensorType", 0ULL, 32);
        publishContainerID();
#endif

        native_als_hid_stats[6] = static_cast<int32_t>(filter.report_interval_us);
        __atomic_store_n(&gAlsHidService, this, __ATOMIC_RELEASE);
        native_als_hid_stats[0] = 1;
        return true;
    }

    void handleStop(IOService *provider) override {
        ShengAlsHidService *expected = this;
        (void)__atomic_compare_exchange_n(&gAlsHidService, &expected, nullptr, false, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
        native_als_hid_stats[0] = 0;
#ifndef SHENG_ALS_24A446
        if (dispatchTimer) {
            dispatchTimer->cancelTimeout();
            if (workLoop) workLoop->removeEventSource(dispatchTimer);
            OSSafeReleaseNULL(dispatchTimer);
        }
#endif
        IOHIDEventService::handleStop(provider);
    }

    void free() override {
        ShengAlsHidService *expected = this;
        (void)__atomic_compare_exchange_n(&gAlsHidService, &expected, nullptr, false, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
#ifndef SHENG_ALS_24A446
        if (dispatchTimer) {
            dispatchTimer->cancelTimeout();
            if (workLoop) workLoop->removeEventSource(dispatchTimer);
            OSSafeReleaseNULL(dispatchTimer);
        }
#endif
        OSSafeReleaseNULL(transportStr);
        OSSafeReleaseNULL(manufacturerStr);
        OSSafeReleaseNULL(productStr);
        OSSafeReleaseNULL(workLoop);
        if (stateLock) {
            IOLockFree(stateLock);
            stateLock = nullptr;
        }
        IOHIDEventService::free();
    }

    OSString *getTransport() override { return transportStr; }
    OSString *getManufacturer() override { return manufacturerStr; }
    OSString *getProduct() override { return productStr; }
    UInt32 getLocationID() override { return 5u; }
    UInt32 getVendorID() override { return 0u; }
    UInt32 getProductID() override { return 0u; }
    UInt32 getPrimaryUsagePage() override { return SHENG_ALS_HID_USAGE_PAGE_APPLE_VENDOR; }
    UInt32 getPrimaryUsage() override { return SHENG_ALS_HID_USAGE_ALS; }

    UInt32 getReportInterval() override {
        if (!stateLock) return SHENG_ALS_HID_DEFAULT_INTERVAL_US;
        IOLockLock(stateLock);
        const UInt32 interval = filter.report_interval_us;
        IOLockUnlock(stateLock);
        return interval;
    }

    IOReturn setSystemProperties(OSDictionary *properties) override {
        if (properties && stateLock) {
            if (OSNumber *ri = OSDynamicCast(OSNumber, properties->getObject("ReportInterval"))) {
                const uint32_t clamped = sheng_als_clamp_report_interval_us(ri->unsigned32BitValue());
                IOLockLock(stateLock);
                sheng_als_hid_filter_set_interval(&filter, clamped);
                IOLockUnlock(stateLock);
                setProperty("ReportInterval", static_cast<unsigned long long>(clamped), 32);
                native_als_hid_stats[4] = native_als_hid_stats[4] + 1;
                native_als_hid_stats[6] = static_cast<int32_t>(clamped);
#ifdef SHENG_ALS_24A446
                setProperty("ReportIntervalSets", (unsigned long long)native_als_hid_stats[4], 32);
#endif
            }
        }
        return IOHIDEventService::setSystemProperties(properties);
    }

    IOHIDEvent *copyEvent(IOHIDEventType type, IOHIDEvent *, IOOptionBits) override {
        if (type != kIOHIDEventTypeAmbientLightSensor || !stateLock) return nullptr;
        IOLockLock(stateLock);
#ifdef SHENG_ALS_24A446
        const uint32_t reading = sheng_tablet_als_reading();
        const bool ok = reading != 0;
        const uint32_t lux = ok ? sheng_als_mlux_to_lux(reading - 1u) : 0u;
#else
        const bool ok = hasSample;
        const uint32_t lux = lastLux;
#endif
        IOLockUnlock(stateLock);
        if (!ok) return nullptr;
        native_als_hid_stats[3] = native_als_hid_stats[3] + 1;
        return IOHIDEvent::ambientLightSensorEvent(mach_absolute_time(), lux, 0u, 0u, 0u, 0u, 0u);
    }

    IOHIDEvent *copyMatchingEvent(OSDictionary *matching) override {
        if (matching) {
            if (OSNumber *typeNum = OSDynamicCast(OSNumber, matching->getObject("EventType"))) {
                if (typeNum->unsigned32BitValue() != kIOHIDEventTypeAmbientLightSensor) return nullptr;
            }
        }
        return copyEvent(kIOHIDEventTypeAmbientLightSensor, nullptr, 0u);
    }

#ifndef SHENG_ALS_24A446
    void onLuxSample(uint32_t mlux) {
        if (!stateLock || !dispatchTimer) return;
        IOLockLock(stateLock);
        pendingMlux = mlux;
        pendingValid = true;
        IOLockUnlock(stateLock);
        native_als_hid_stats[1] = native_als_hid_stats[1] + 1;
        dispatchTimer->setTimeoutUS(1);
    }
#endif
};

OSDefineMetaClassAndStructors(ShengAlsHidService, IOHIDEventService)

extern "C" IOService *sheng_als_hid_allocate(void) {
    return new ShengAlsHidService;
}

#ifndef SHENG_ALS_24A446
extern "C" int sheng_als_hid_active(void) {
    return __atomic_load_n(&gAlsHidService, __ATOMIC_ACQUIRE) != nullptr ? 1 : 0;
}

extern "C" void sheng_als_hid_report_lux(uint32_t mlux) {
    ShengAlsHidService *svc = __atomic_load_n(&gAlsHidService, __ATOMIC_ACQUIRE);
    if (svc) svc->onLuxSample(mlux);
}

#else
// Like the resident touch service, this worker and its provider live for
// the boot. Run registration and delivery off the ADSP and display threads.
// THREAD_CALL_OPTIONS_ONCE serializes the first sample with later updates.
static thread_call_t gAlsRelay;
static void relaySample(void *context, void *) {
    static bool attempted;
    auto *resource = static_cast<IOService *>(context);
    if (!attempted && sheng_tablet_als_reading()) {
        attempted = true;
        IOService *service = sheng_als_hid_allocate();
        const bool attached = service && service->metaCast("IOHIDEventService") &&
                              service->init() && service->attach(resource);
        if (!attached || !service->start(resource)) {
            if (attached) service->detach(resource);
            OSSafeReleaseNULL(service);
            native_als_hid_stats[0] = -1;
            return;
        }
    }
    auto *service = __atomic_load_n(&gAlsHidService, __ATOMIC_ACQUIRE);
    if (service) service->reportReading(sheng_tablet_als_reading());
}

extern "C" void sheng_tablet_als_changed(void) {
    if (auto call = __atomic_load_n(&gAlsRelay, __ATOMIC_ACQUIRE)) thread_call_enter(call);
}

extern "C" void sheng_tablet_als_prepare(IOService *resource) {
    auto call = thread_call_allocate_with_options(relaySample, resource, THREAD_CALL_PRIORITY_KERNEL,
                                                  THREAD_CALL_OPTIONS_ONCE);
    if (!call) return;
    resource->retain();
    __atomic_store_n(&gAlsRelay, call, __ATOMIC_RELEASE);
    if (sheng_tablet_als_reading()) thread_call_enter(call);
}
#endif
