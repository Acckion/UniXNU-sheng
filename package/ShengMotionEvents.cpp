// SPDX-License-Identifier: BSD-2-Clause-Patent
// Sensor fusion on sheng. The event data starts at byte zero of a full
// Compass v2 packet. No HID report prefix, truncation or synthetic north.
#include <IOKit/hid/IOHIDEventService.h>
#include <IOKit/hid/IOHIDEvent.h>
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOWorkLoop.h>
#include <libkern/c++/OSString.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include <mach/mach_time.h>
#include "ShengMotion.h"
#include "SensorsHid.h"

static_assert(sizeof(IOHIDEventService) == 200, "J820AP event ABI");
static_assert(SNS_COMPASS_REPORT_BYTES == 88, "CoreMotion Compass v2");
class QcomQshCompassHidService : public IOHIDEventService {
    OSDeclareDefaultStructors(QcomQshCompassHidService)
    IOWorkLoop *loop = nullptr;
    OSString *transport = nullptr, *manufacturer = nullptr, *product = nullptr;
    uint32_t usage, interval = 0;
    uint64_t next = 0; // worker only
    bool live = false;
public:
    void select(uint32_t value) { usage = value; }
    IOWorkLoop *getWorkLoop() const override { return loop; }
    bool handleStart(IOService *provider) override {
        if (!IOHIDEventService::handleStart(provider)) return false;
        loop = IOWorkLoop::workLoop();
        transport = OSString::withCString("ADSP");
        manufacturer = OSString::withCString("Qualcomm");
        product = OSString::withCString(usage == 8 ? "Qcom Compass Motion" : "Qcom Device Motion");
        if (!loop || !transport || !manufacturer || !product) return false;
        setProperty("Built-In", true);
        setProperty("HIDServiceSupport", true);
        setProperty("SensorPropertySupported", 1ULL, 32);
        setProperty("PrimaryUsagePage", 0xff0cULL, 32);
        setProperty("PrimaryUsage", (unsigned long long)usage, 32);
        __atomic_store_n(&live, true, __ATOMIC_RELEASE);
        return true;
    }

    void handleStop(IOService *provider) override {
        __atomic_store_n(&live, false, __ATOMIC_RELEASE);
        __atomic_store_n(&interval, 0, __ATOMIC_RELEASE);
        sheng_motion_fusion_request(usage, 0);
        IOHIDEventService::handleStop(provider);
    }
    void free() override {
        OSSafeReleaseNULL(transport);
        OSSafeReleaseNULL(manufacturer);
        OSSafeReleaseNULL(product);
        OSSafeReleaseNULL(loop);
        IOHIDEventService::free();
    }
    OSString *getTransport() override { return transport; }
    OSString *getManufacturer() override { return manufacturer; }
    OSString *getProduct() override { return product; }
    UInt32 getLocationID() override { return 0x51534d00u + usage; }
    UInt32 getPrimaryUsagePage() override { return 0xff0c; }
    UInt32 getPrimaryUsage() override { return usage; }
    UInt32 getReportInterval() override { return __atomic_load_n(&interval, __ATOMIC_ACQUIRE); }
    IOReturn setSystemProperties(OSDictionary *properties) override {
        if (properties) {
            auto *r = OSDynamicCast(OSNumber, properties->getObject("ReportInterval"));
            if (r) {
                uint32_t us = r->unsigned32BitValue();
                if (us && us < 10000) us = 10000;
                if (us > 1000000) us = 1000000;
                __atomic_store_n(&interval, us, __ATOMIC_RELEASE);
                setProperty("ReportInterval", (unsigned long long)us, 32);
                sheng_motion_fusion_request(usage, us);
            }
        }
        return IOHIDEventService::setSystemProperties(properties);
    }

    int deliver(const uint8_t *report, uint32_t n) {
        const uint32_t us = getReportInterval();
        if (!us || !__atomic_load_n(&live, __ATOMIC_ACQUIRE)) return 0;
        uint64_t now = sheng_motion_now_us();
        if (now + 1000 < next && next - now <= us) return 0;
        IOHIDEvent *event = IOHIDEvent::vendorDefinedEvent(mach_absolute_time(), 0xff0c, usage, 0,
                                                            const_cast<uint8_t *>(report), n, 0);
        if (!event) return -1;
        dispatchEvent(event, 0);
        __atomic_fetch_add(sheng_motion_delivery + (usage == 4 ? SD_DEV_EVENTS : SD_COMPASS_EVENTS),
                           1u, __ATOMIC_RELAXED);
        event->release();
        next = now + us;
        return 1;
    }
};
OSDefineMetaClassAndStructors(QcomQshCompassHidService, IOHIDEventService)

static QcomQshCompassHidService *services[2];
extern "C" int sheng_compass_start(void) {
    IOService *platform = IOService::getPlatform();
    if (!platform) return -1;
    for (unsigned i = 0; i < 2; i++) {
        if (services[i]) continue;
        auto *service = new QcomQshCompassHidService;
        if (!service) continue;
        service->select(i ? 4 : 8);
        const bool attached = service->init() && service->attach(platform);
        if (attached && service->start(platform)) services[i] = service;
        else {
            if (attached) service->detach(platform);
            service->release();
        }
    }
    return services[0] && services[1] ? 0 : -1;
}

extern "C" int sheng_compass_dispatch(const uint8_t *bytes, uint32_t n) {
    if (!bytes || n != SNS_COMPASS_REPORT_BYTES || bytes[0] != 2) return -1;
    int count = 0;
    for (auto *service : services) {
        int status = service ? service->deliver(bytes, n) : 0;
        if (status < 0) return -1;
        count += status;
    }
    return count ? 0 : 1;
}
