// SPDX-License-Identifier: BSD-2-Clause-Patent
// Based on UniXNU/QcomQshSensors QcomQshHidService.cpp and the fuxi
// IOHIDResource startup. The tablet owns the motion subset only.
#include <IOKit/IOService.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOCatalogue.h>
#include <IOKit/IOLib.h>
#include <IOKit/hid/IOHIDDevice.h>
#include <libkern/c++/OSUnserialize.h>
#include <libkern/c++/OSArray.h>
#include <libkern/c++/OSNumber.h>
#include <IOKit/hid/IOHIDElement.h>
#include <libkern/c++/OSString.h>
#include <libkern/c++/OSDictionary.h>
#include <kern/thread.h>
#include <kern/clock.h>
#include <mach/mach_time.h>
#include "ShengMotion.h"
#include "SensorsHid.h"
#include "ShengMotionWire.h"

extern "C" uint32_t sheng_motion_display_result[3];
static inline void mark(unsigned index) {
    __atomic_fetch_add(sheng_motion_detail + index, 1u, __ATOMIC_RELAXED);
}
static inline void put(unsigned index, uint32_t value) {
    __atomic_store_n(sheng_motion_detail + index, value, __ATOMIC_RELAXED);
}
static_assert(sizeof(IOHIDDevice) == 208, "J820AP IOHIDDevice ABI");

extern "C" int sheng_compass_start(void);
extern "C" int sheng_compass_dispatch(const uint8_t *, uint32_t);

class QcomQshSensorDevice : public IOHIDDevice {
    OSDeclareDefaultStructors(QcomQshSensorDevice)
    unsigned kind;
    IOWorkLoop *loop = nullptr;
    IOBufferMemoryDescriptor *buffer = nullptr;
    bool running = false;

public:
    void select(unsigned k) { kind = k; }
    IOWorkLoop *getWorkLoop() const override { return loop; }
    // The motion endpoints use the built-in sensor processor HID transport.
    // The underlying QSH router and Qualcomm manufacturer stay unchanged.
    OSString *newTransportString() const override { return OSString::withCString("SPU"); }
    OSString *newManufacturerString() const override { return OSString::withCString("Qualcomm"); }
    OSString *newProductString() const override { return OSString::withCString(sns_hid_kind(kind)->product); }

    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override {
        uint8_t desc[SHENG_WIRE_DESCRIPTOR];
        const size_t n = sheng_wire_descriptor(kind, desc, sizeof desc);
        if (!n || !out) return kIOReturnUnsupported;
        *out = IOBufferMemoryDescriptor::withBytes(desc, n, kIODirectionNone);
        return *out ? kIOReturnSuccess : kIOReturnNoMemory;
    }

    IOReturn getReport(IOMemoryDescriptor *report, IOHIDReportType type, IOOptionBits options) override {
        // A late reader can query the actual pose over the standard HID
        // path even when there has been no change since it subscribed.
        if (kind != SNS_HID_ORIENT || type != kIOHIDReportTypeInput || (options & 0xff) > 1)
            return IOHIDDevice::getReport(report, type, options);
        mark(MS_READS);
        uint8_t source[10], data[10];
        if (!report || report->getLength() < sizeof data) return kIOReturnBadArgument;
        if (!sheng_motion_input_report(source)) return kIOReturnNotReady;
        if (sheng_wire_report(kind, source, sizeof source, mach_absolute_time(), data, sizeof data)
            != sizeof data) return kIOReturnNotReady;
        if (report->writeBytes(0, data, sizeof data) != sizeof data) return kIOReturnIOError;
        mark(MS_READ_READY);
        return kIOReturnSuccess;
    }

    IOReturn setReport(IOMemoryDescriptor *report, IOHIDReportType type, IOOptionBits options) override {
        if (type != kIOHIDReportTypeFeature || kind == SNS_HID_ORIENT)
            return IOHIDDevice::setReport(report, type, options);
        uint8_t bytes[9];
        auto n = report ? report->getLength() : 0;
        if (!n || n > sizeof bytes || report->readBytes(0, bytes, n) != n ||
            sheng_motion_feature(kind, bytes, (uint32_t)n)) {
            __atomic_fetch_add(sheng_motion_delivery + SD_BAD_FEATURES, 1u, __ATOMIC_RELAXED);
            return kIOReturnBadArgument;
        }
        return kIOReturnSuccess;
    }

    // Offer the ordinary HID orientation report through IOHIDDevice only.
    // The private plug-in started a second, unavailable client on 24A446.
    // Keep the standard service's own permission and privacy checks.
    bool start(IOService *provider) override {
        const SnsHidKind *spec = sns_hid_kind(kind);
        if (!spec) return false;
        loop = IOWorkLoop::workLoop();
        buffer = IOBufferMemoryDescriptor::withCapacity(SHENG_WIRE_REPORT, kIODirectionNone);
        if (!loop || !buffer) return false;
        setProperty("Built-In", kOSBooleanTrue);
        setProperty("HIDDefaultBehavior", kOSBooleanTrue);
        setProperty("LocationID", (unsigned long long)(0x51534800u + kind), 32);
        setProperty("PrimaryUsagePage", (unsigned long long)spec->page, 32);
        setProperty("PrimaryUsage", (unsigned long long)spec->usage, 32);
        if (!IOHIDDevice::start(provider)) return false;
        __atomic_store_n(&running, true, __ATOMIC_RELEASE);
        return true;
    }

    // Owned by the single motion worker, including the once-per-second observer.
    uint64_t lastInput = 0;
    int deliver(const uint8_t *bytes, uint32_t n) {
        if (!__atomic_load_n(&running, __ATOMIC_ACQUIRE)) return -1;
        uint8_t wire[SHENG_WIRE_REPORT];
        const uint64_t tick = mach_absolute_time();
        const size_t count = sheng_wire_report(kind, bytes, n, tick, wire, sizeof wire);
        if (!count) return -1;
        buffer->setLength(count);
        if (buffer->writeBytes(0, wire, count) != count) return -1;
        if (handleReportWithTime(tick, buffer, kIOHIDReportTypeInput, 0) != kIOReturnSuccess)
            return -1;
        lastInput = tick;
        if (kind == SNS_HID_ORIENT) mark(bytes[1] ? MS_REPORTS : MS_RESET_REPORTS);
        return 0;
    }

    void stop(IOService *provider) override {
        __atomic_store_n(&running, false, __ATOMIC_RELEASE);
        if (kind <= PaganiSensorMag) sheng_motion_request(kind, 0);
        IOHIDDevice::stop(provider);
    }
    void free() override {
        OSSafeReleaseNULL(buffer);
        OSSafeReleaseNULL(loop);
        IOHIDDevice::free();
    }
};
OSDefineMetaClassAndStructors(QcomQshSensorDevice, IOHIDDevice)

namespace {
IOService *resource;
QcomQshSensorDevice *devices[SNS_HID_KINDS];
uint32_t pending;

void productNode(const char *name, uint32_t usage) {
    auto *root = IORegistryEntry::fromPath("/product", gIODTPlane);
    if (!root) return;
    IORegistryEntry *node = root->childFromPath(name, gIODTPlane);
    if (!node) {
        node = OSTypeAlloc(IORegistryEntry);
        if (node && node->init()) {
            uint32_t page = 0xff00;
            node->setName(name, gIODTPlane);
            node->setProperty("device_type", name);
            node->setProperty("device-usage-page", &page, (unsigned)sizeof page);
            node->setProperty("device-usage", &usage, (unsigned)sizeof usage);
            node->attachToParent(root, gIODTPlane);
        }
    }
    OSSafeReleaseNULL(node);
    root->release();
}

bool addPersonalities() {
    // The two 0xff0c services dispatch vendor events directly. No duplicate
    // ALS, proximity, or generic IOHIDEventDriver for the fusion report.
    constexpr unsigned size = 4096;
    char *xml = static_cast<char *>(IOMallocData(size));
    if (!xml) return false;
    constexpr unsigned mask = 7u | (1u << SNS_HID_ORIENT);
    OSObject *object = sns_hid_personalities(mask, xml, size)
        ? OSUnserializeXML(xml) : nullptr;
    auto *drivers = OSDynamicCast(OSArray, object);
    bool ok = drivers && drivers->getCount() == 4u &&
              gIOCatalogue->addDrivers(drivers, true);
    OSSafeReleaseNULL(object);
    IOFreeData(xml, size);
    return ok;
}

// Hold each node while inspecting
// the IOService plane. No client is opened on behalf of a user process.
IORegistryEntry *copyChild(IORegistryEntry *parent, const char *type) {
    OSIterator *it = parent ? parent->getChildIterator(gIOServicePlane) : nullptr;
    if (!it) return nullptr;
    IORegistryEntry *node = nullptr;
    while (OSObject *obj = it->getNextObject()) {
        auto *entry = OSDynamicCast(IORegistryEntry, obj);
        if (entry && entry->metaCast(type)) { entry->retain(); node = entry; break; }
    }
    it->release();
    return node;
}

bool hasNumber(IORegistryEntry *driver, const char *name, uint32_t value) {
    OSObject *raw = driver->copyProperty(name);
    auto *num = OSDynamicCast(OSNumber, raw);
    const bool ok = num && num->unsigned32BitValue() == value;
    OSSafeReleaseNULL(raw);
    return ok;
}

// A matched child confirms the OS parsed the time field. The timestamp
// comparison checks the input event, not delivery to an individual app.
// Never request an input update, borrow mutable OSData or copy raw axes.
void checkTimeChild(IORegistryEntry *driver, unsigned kind, uint32_t *result) {
    const uint32_t bit = 1u << kind;
    auto *source = devices[kind];
    const SnsHidKind *spec = sns_hid_kind(kind);
    if (!source || !spec || !driver) return;
    result[SD_BOUND] |= bit;
    if (hasNumber(driver, "PrimaryUsagePage", spec->page) && hasNumber(driver, "PrimaryUsage", spec->usage))
        result[SD_USAGE] |= bit;
    OSObject *obj = driver->copyProperty("ChildVendorMessage");
    auto *prop = OSDynamicCast(OSDictionary, obj);
    auto *elements = prop ? OSDynamicCast(OSArray, prop->getObject("Elements")) : nullptr;
    if (elements && elements->getCount() == 1) {
        OSObject *item = elements->getObject(0);
        if (item && item->metaCast("IOHIDElement")) {
            auto *e = static_cast<IOHIDElement *>(item);
            if (e->getUsagePage() == 0xff15 && e->getUsage() == 2 && e->getReportID() == 1) {
                result[SD_CHILD] |= bit;
                if ((uint64_t)e->getReportSize() * e->getReportCount() == 64) {
                    result[SD_CLOCK64] |= bit;
                    if (source->lastInput && e->getTimeStamp() == source->lastInput)
                        result[SD_TIMED] |= bit;
                }
            }
        }
    }
    OSSafeReleaseNULL(obj);
}

void checkReceiver(uint32_t *result) {
    for (unsigned k = 0; k <= PaganiSensorMag; ++k) {
        if (!devices[k]) continue;
        auto *iface = copyChild(devices[k], "IOHIDInterface");
        auto *driver = copyChild(iface, "IOHIDEventDriver");
        auto *client = copyChild(driver, "IOHIDEventServiceUserClient");
        if (client) result[SD_CLIENT] |= 1u << k;
        checkTimeChild(driver, k, result);
        OSSafeReleaseNULL(client);
        OSSafeReleaseNULL(driver);
        OSSafeReleaseNULL(iface);
    }
    if (!devices[SNS_HID_ORIENT]) return;
    auto *iface = copyChild(devices[SNS_HID_ORIENT], "IOHIDInterface");
    auto *driver = copyChild(iface, "IOHIDEventDriver");
    auto *client = copyChild(driver, "IOHIDEventServiceUserClient");
    unsigned flags = driver ? MS_DRIVER_BOUND : 0;
    if (client) {
        flags |= MS_DRIVER_CLIENT;
        result[SD_CLIENT] |= 1u << SNS_HID_ORIENT;
    }
    checkTimeChild(driver, SNS_HID_ORIENT, result);
    if (driver) {
        if (hasNumber(driver, "PrimaryUsagePage", 0x20) && hasNumber(driver, "PrimaryUsage", 0x8a))
            flags |= MS_DRIVER_USAGE;
        OSObject *obj = driver->copyProperty("DeviceOrientation");
        auto *prop = OSDynamicCast(OSDictionary, obj);
        if (prop) flags |= MS_DRIVER_ORIENTATION;
        auto *elements = prop ? OSDynamicCast(OSArray, prop->getObject("Elements")) : nullptr;
        if (elements && elements->getCount() == 7) {
            unsigned mask = 0, asserted = 0, state = 0;
            for (unsigned i = 0; i < 7; ++i) {
                OSObject *entry = elements->getObject(i);
                if (!entry || !entry->metaCast("IOHIDElement")) continue;
                auto *element = static_cast<IOHIDElement *>(entry);
                if (element->getUsagePage() != 0xff0c) continue;
                UInt32 usage = element->getUsage();
                if (usage < 0x64 || usage > 0x6a) continue;
                mask |= 1u << (usage - 0x64);
                if (element->getValue()) { ++asserted; state = usage - 0x64; }
            }
            if (mask == 0x7f) flags |= MS_DRIVER_ELEMENTS;
            if (mask != 0x7f || asserted > 1) { mark(MS_HID_INVALID); state = 0; }
            if (__atomic_exchange_n(sheng_motion_detail + MS_HID_STATE, state, __ATOMIC_RELAXED) != state)
                mark(MS_HID_CHANGES);
        } else put(MS_HID_STATE, 0);
        OSSafeReleaseNULL(obj);
    } else put(MS_HID_STATE, 0);
    sheng_motion_driver_state(flags, client ? client->getRegistryEntryID() : 0);
    OSSafeReleaseNULL(client);
    OSSafeReleaseNULL(driver);
    OSSafeReleaseNULL(iface);
}

void worker(void *, wait_result_t) {
    sheng_motion_begin();
    sheng_motion_start_ui();
    uint64_t nextStatus = 0;
    auto *product = IORegistryEntry::fromPath("/product", gIODTPlane);
    uint32_t previous[MOTION_COUNT] = {};
    uint32_t lastDetail[MS_COUNT] = {};
    uint32_t lastDelivery[SD_COUNT] = {};
    bool published = false, detailWritten = false, deliveryWritten = false, displayWritten = false;
    for (;;) {
        __atomic_exchange_n(&pending, 0u, __ATOMIC_ACQ_REL);
        uint32_t ms = sheng_motion_step();
        uint64_t now = sheng_motion_now_us();
        // The product entry is unique even if the sensor hub never starts.
        // Keep the property small and avoid registry churn during sleep.
        if (now >= nextStatus) {
            IORegistryEntry *entry = product ? product : devices[PaganiSensorAccel];
            if (entry && !displayWritten && __atomic_load_n(&sheng_motion_display_result[0], __ATOMIC_ACQUIRE)) {
                displayWritten = entry->setProperty("ShengMotionDisplay", sheng_motion_display_result,
                                                    (unsigned)sizeof sheng_motion_display_result);
            }
            uint32_t stats[MOTION_COUNT];
            for (unsigned i = 0; i < MOTION_COUNT; ++i)
                stats[i] = __atomic_load_n(&native_motion_stats[i], __ATOMIC_RELAXED);
            if (entry && (!published || __builtin_memcmp(previous, stats, sizeof stats))) {
                published = entry->setProperty("ShengMotion", stats, (unsigned)sizeof stats);
                if (published) __builtin_memcpy(previous, stats, sizeof stats);
            }
            uint32_t delivery[SD_COUNT];
            for (unsigned i = 0; i < SD_COUNT; ++i)
                delivery[i] = __atomic_load_n(sheng_motion_delivery + i, __ATOMIC_RELAXED);
            if (stats[MOTION_SCREEN]) checkReceiver(delivery);
            if (entry && (!deliveryWritten || __builtin_memcmp(lastDelivery, delivery, sizeof delivery))) {
                deliveryWritten = entry->setProperty("ShengMotionDelivery", delivery, (unsigned)sizeof delivery);
                if (deliveryWritten) __builtin_memcpy(lastDelivery, delivery, sizeof delivery);
            }
            uint32_t detail[MS_COUNT];
            for (unsigned i = 0; i < MS_COUNT; ++i)
                detail[i] = __atomic_load_n(sheng_motion_detail + i, __ATOMIC_RELAXED);
            if (entry && (!detailWritten || __builtin_memcmp(lastDetail, detail, sizeof detail))) {
                detailWritten = entry->setProperty("ShengMotionDetail", detail, (unsigned)sizeof detail);
                if (detailWritten) __builtin_memcpy(lastDetail, detail, sizeof detail);
            }
            nextStatus = now + 1000000;
        }
        if (__atomic_load_n(&pending, __ATOMIC_ACQUIRE)) continue;
        if (__atomic_load_n(native_motion_stats + MOTION_SCREEN, __ATOMIC_RELAXED) && ms > 1000)
            ms = 1000;
        assert_wait_timeout((event_t)&pending, THREAD_UNINT, ms, kMillisecondScale);
        if (__atomic_load_n(&pending, __ATOMIC_ACQUIRE)) { clear_wait(current_thread(), THREAD_AWAKENED); continue; }
        thread_block(THREAD_CONTINUE_NULL);
    }
}
}

extern "C" uint64_t sheng_motion_now_us(void) {
    uint64_t ns;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    return ns / 1000;
}

extern "C" void sheng_motion_signal(void) {
    if (!__atomic_exchange_n(&pending, 1u, __ATOMIC_ACQ_REL)) thread_wakeup((event_t)&pending);
}

extern "C" int sheng_motion_publish(unsigned kind) {
    if (kind == SNS_HID_DEVMOTION) return sheng_compass_start();
    if (kind > PaganiSensorMag && kind != SNS_HID_ORIENT) return -1;
    auto *device = new QcomQshSensorDevice;
    if (!device) return -1;
    device->select(kind);
    bool attached = device->init() && device->attach(resource);
    if (!attached || !device->start(resource)) {
        if (attached) device->detach(resource);
        device->release();
        return -1;
    }
    devices[kind] = device;
    if (kind == PaganiSensorAccel) productNode("accel", 3);
    if (kind == PaganiSensorGyro) productNode("gyro", 9);
    return 0;
}

extern "C" int sheng_motion_report(unsigned kind, const uint8_t *p, uint32_t n) {
    if (kind == SNS_HID_DEVMOTION) return sheng_compass_dispatch(p, n);
    return kind < SNS_HID_KINDS && devices[kind] ? devices[kind]->deliver(p, n) : -1;
}

extern "C" void sheng_motion_prepare(IOService *provider) {
    if (!provider || resource || !addPersonalities()) return;
    resource = provider;
    resource->retain();
    thread_t thread = nullptr;
    if (kernel_thread_start(worker, nullptr, &thread) == KERN_SUCCESS) thread_deallocate(thread);
    else OSSafeReleaseNULL(resource);
}
