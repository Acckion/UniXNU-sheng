# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Adapt the pinned DWC3 role thread in the build directory for J820AP."""

def adapt(source):
    def replace_once(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("check QcomDwc3 role-worker revision")
        source = source.replace(old, new)

    replace_once('#include "OriginalUsbXdciABI.h"', """#include "OriginalUsbXdciABI.h"
#include "ShengUsbRetry.h"
extern "C" volatile uint32_t sheng_usb_ready[8];""")
    replace_once('void roleThread(void *, wait_result_t) {', """// Fixed-class presence only. Neither probe opens the service or changes
// its registry, driver matching, power state or configuration.
static bool shengControllerPublished(const char *name) {
    OSDictionary *match = IOService::serviceMatching(name);
    OSIterator *it = match ? IOService::getMatchingServices(match) : nullptr;
    bool found = false;
    while (it && !found) {
        OSObject *obj = it->getNextObject();
        if (!obj) break;
        found = obj == gController;
    }
    OSSafeReleaseNULL(it);
    OSSafeReleaseNULL(match);
    return found;
}
// Match only the public service/resource names. No identifiers, addresses,
// access requests, USB configuration writes or artificial readiness.
static uint32_t shengUsbPrerequisites() {
    uint32_t flags = 0;
    OSDictionary *match = IOService::resourceMatching("IOPlatformUUID");
    OSIterator *it = match ? IOService::getMatchingServices(match) : nullptr;
    if (it && it->getNextObject()) flags |= 0x10000u;
    OSSafeReleaseNULL(it);
    OSSafeReleaseNULL(match);

    match = IOService::serviceMatching("IONetworkStack");
    it = match ? IOService::getMatchingServices(match) : nullptr;
    while (it) {
        OSObject *object = it->getNextObject();
        if (!object) break;
        IOService *stack = OSDynamicCast(IOService, object);
        if (!stack) continue;
        flags |= 0x20000u;
        OSIterator *clients = stack->getClientIterator();
        while (clients) {
            OSObject *client = clients->getNextObject();
            if (!client) break;
            if (client->metaCast("IONetworkStackUserClient")) {
                flags |= 0x40000u;
                break;
            }
        }
        OSSafeReleaseNULL(clients);
        if (flags & 0x40000u) break;
    }
    OSSafeReleaseNULL(it);
    OSSafeReleaseNULL(match);
    return flags;
}
static uint32_t shengControllerFlags() {
    const IOOptionBits state = gController->getState();
    IOService *resources = IOService::getResourceService();
    return shengUsbPrerequisites() | 0x4000u |
        ((state & kIOServiceRegisteredState) ? 0x10u : 0u) |
        ((state & kIOServiceMatchedState) ? 0x20u : 0u) |
        ((state & kIOServiceInactiveState) ? 0x40u : 0u) |
        (gController->metaCast("IOUSBDeviceController") ? 0x80u : 0u) |
        (shengControllerPublished("IOUSBDeviceController") ? 0x100u : 0u) |
        (shengControllerPublished("QcomDwc3Xdci") ? 0x200u : 0u) |
        (gController->getProperty("CurrentState") ? 0x400u : 0u) |
        (gController->getProperty("ConfigurationType") ? 0x800u : 0u) |
        ((gDeviceNub && (gDeviceNub->getState() & kIOServiceMatchedState)) ? 0x1000u : 0u) |
        ((resources && resources->getProperty("IOBSD")) ? 0x2000u : 0u);
}
void roleThread(void *, wait_result_t) {
    ShengUsbRetry retry;
    uint32_t controllerFlags = 0;
    uint64_t matchDeadline = 0;""")
    replace_once('        enterRole(role);', """        const uint32_t priorPowerOns = native_usb_stats[12];
        enterRole(role);
        controllerFlags = 0;
        clock_interval_to_deadline(3000, kMillisecondScale, &matchDeadline);
        retry.begin(role == kRoleDevice && gController &&
                    native_usb_stats[20] == kIOPMNotYetInitialized, priorPowerOns);
        sheng_usb_ready[2] = native_usb_stats[20];""")
    # Keep the existing sleep path for no cable and the existing host
    # callbacks for peripherals. Only this thread calls leaveRole.
    replace_once('            if (gRoleApplied != kRoleHost) IOLockSleep(gRoleLock, &gRoleWanted, THREAD_UNINT);', """            if (retry.waiting(gRoleApplied == kRoleDevice, native_usb_stats[12])) {
                uint64_t deadline;
                clock_interval_to_deadline(1000, kMillisecondScale, &deadline);
                IOLockSleepDeadline(gRoleLock, &gRoleWanted, deadline, THREAD_UNINT);
                const bool device = gRoleWanted == gRoleApplied && gController &&
                                    gCoreRole == kRoleDevice && gDeviceStackAllowed;
                const bool attached = gUcsi.status_valid && gUcsi.state != kUcsiFailed &&
                                      gUcsi.connected && gUcsi.usb && gUcsi.partner == kUcsiPartnerDfp;
                if (!retry.check(device, attached, native_usb_stats[12])) continue;
                IOLockUnlock(gRoleLock);
                // Re-announce only a verified physical host. An early
                // setProperty alone need not wake IOResources matchers.
                if (retry.announce()) {
                    if (OSObject *type = IOService::getResourceService()->copyProperty("AppleUSBCableType")) {
                        IOService::publishResource("AppleUSBCableType", type);
                        type->release();
                        sheng_usb_ready[3] = sheng_usb_ready[3] + 1;
                    }
                }
                // Observe the presence of configuration, never its contents.
                // Outside the role lock. Retest an unpublished service until it matches.
                // Once it matches, sample the registry every ten checks.
                if (!controllerFlags || !(controllerFlags & ShengUsbRetry::Matched) ||
                    !(retry.budget % 10u)) controllerFlags = shengControllerFlags();
                const bool sameProvider = gDeviceNub && gController->getProvider() == gDeviceNub;
                const uint32_t flags = controllerFlags | (gController->getProperty("IOPowerManagement") ? 1u : 0u) |
                                     (gController->getProperty("DeviceDescription") ? 2u : 0u) |
                                     (gController->getProperty("ConfigurationDescriptors") ? 4u : 0u) |
                                     (gController->getProperty("DefaultPreferredConfiguration") ? 8u : 0u);
                sheng_usb_ready[4] = flags | (retry.requestedMatch ? ShengUsbRetry::Requested : 0u);
                sheng_usb_ready[7] = retry.budget;
                IOLockLock(gRoleLock);
                const bool current = gRoleWanted == kRoleDevice && gRoleApplied == kRoleDevice &&
                    gUcsi.status_valid && gUcsi.connected && gUcsi.usb && gUcsi.partner == kUcsiPartnerDfp &&
                    gUcsi.state != kUcsiFailed && gCoreRole == kRoleDevice && gDeviceStackAllowed;
                if (!current || native_usb_stats[12] != retry.baseline) {retry.complete(false); continue;}
                if (retry.shouldRegister(flags, sameProvider, mach_absolute_time() >= matchDeadline)) {
                    IOLockUnlock(gRoleLock);
                    // Normal IOKit publication only. Do not duplicate an
                    // in-flight publication or synthesize any descriptors.
                    const IOOptionBits state = gController->getState();
                    if (!(state & (kIOServiceRegisteredState | kIOServiceMatchedState | kIOServiceInactiveState))
                        && gController->getProvider() == gDeviceNub) {
                        gController->registerService();
                        sheng_usb_ready[4] = flags | ShengUsbRetry::Requested;
                    }
                    controllerFlags = 0;
                    IOLockLock(gRoleLock);
                    continue;
                }
                if (!ShengUsbRetry::configured(flags)) continue;
                IOLockUnlock(gRoleLock);
                // Use the original asynchronous request. No PMinit, manual
                // power override or host-role change is performed here.
                const IOReturn rc = gController->cable(true);
                native_usb_stats[20] = (uint32_t)rc;
                sheng_usb_ready[5] = sheng_usb_ready[5] + 1;
                sheng_usb_ready[6] = (uint32_t)rc;
                retry.complete(rc == kIOPMNotYetInitialized);
                sheng_usb_ready[7] = retry.budget;
                IOLockLock(gRoleLock);
            } else if (gRoleApplied != kRoleHost) IOLockSleep(gRoleLock, &gRoleWanted, THREAD_UNINT);""")
    return source
