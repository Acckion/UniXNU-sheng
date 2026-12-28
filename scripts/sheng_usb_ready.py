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
    replace_once('void roleThread(void *, wait_result_t) {', """void roleThread(void *, wait_result_t) {
    ShengUsbRetry retry;""")
    replace_once('        enterRole(role);', """        const uint32_t priorPowerOns = native_usb_stats[12];
        enterRole(role);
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
                sheng_usb_ready[4] = (gController->getProperty("IOPowerManagement") ? 1u : 0u) |
                                     (gController->getProperty("DeviceDescription") ? 2u : 0u) |
                                     (gController->getProperty("ConfigurationDescriptors") ? 4u : 0u) |
                                     (gController->getProperty("DefaultPreferredConfiguration") ? 8u : 0u);
                IOLockLock(gRoleLock);
                const bool current = gRoleWanted == kRoleDevice && gRoleApplied == kRoleDevice &&
                    gUcsi.status_valid && gUcsi.connected && gUcsi.usb && gUcsi.partner == kUcsiPartnerDfp &&
                    gUcsi.state != kUcsiFailed && gCoreRole == kRoleDevice && gDeviceStackAllowed;
                if (!current || native_usb_stats[12] != retry.baseline) {retry.complete(false); continue;}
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
