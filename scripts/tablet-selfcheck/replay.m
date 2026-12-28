// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host replay. All platform lookups and file descriptors below are synthetic.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <fcntl.h>
#include <errno.h>
#include <mach/mach_time.h>
#include <os/log.h>
#include <notify.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>

static bool denied, badMagic, fakePage;
static unsigned reads, opens, closes, probes, sleepCalls, metalCalls, reports, bootRecords;
static unsigned checkedPaths;
static bool incomplete;
static char usb[112];
static bool failState, ready;
static unsigned registered, cancelled;
static uint32_t mockRegister(const char *name, int *token) {
    assert(!strcmp(name, "com.apple.mobile.lockdown") && *token == -1);
    if (denied) return 1;
    ++registered;
    *token = 7;
    return NOTIFY_STATUS_OK;
}
static uint32_t mockGetState(int token, uint64_t *value) {
    assert(token == 7);
    if (failState) return 1;
    *value = ready ? 42 : 0;
    return NOTIFY_STATUS_OK;
}
static uint32_t mockCancel(int token) {
    assert(token == 7);
    ++cancelled;
    return NOTIFY_STATUS_OK;
}
#define notify_register_check mockRegister
#define notify_get_state mockGetState
#define notify_cancel mockCancel
static char layout[192];
static int mockStat(const char *path, struct stat *s) {
    assert(checkedPaths < 8);
    const unsigned index = checkedPaths++;
    if (index < 3) assert(!strncmp(path, "/Applications/", 14) || !strncmp(path, "/System/Library/", 16));
    else assert(!strncmp(path, "/private/var/mobile/Containers/", strlen("/private/var/mobile/Containers/")));
    if (denied) { errno = EACCES; return -1; }
    if (incomplete && index == 0) { errno = ENOENT; return -1; }
    if (incomplete && index == 3) { errno = EPERM; return -1; }
    if (incomplete && index == 7) { errno = EIO; return -1; }
    s->st_mode = index < 3 ? S_IFREG : S_IFDIR;
    s->st_size = incomplete && index == 1 ? 0 : 12;
    return 0;
}
static void mockRecord(const char *text) {
    ++bootRecords;
    if (!strncmp(text,"usb-discovery-v1",16)) snprintf(usb,sizeof(usb),"%s",text);
    if (!strncmp(text, "layout-v1", 9)) snprintf(layout, sizeof(layout), "%s", text);
}
static int mockOpen(const char *file, int flags) {
    assert(!strcmp(file, "/System/Library/Extensions/NativeAdrenoMetal.bundle/air-cache.nmpack") ||
           !strcmp(file, "/private/var/ngpu/addons/NativeAdrenoMetal.bundle/air-cache.nmpack"));
    assert(flags == (O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    ++opens;
    return denied ? -1 : 42;
}
static int mockFstat(int fd, struct stat *s) {
    assert(fd == 42);
    s->st_mode = S_IFREG;
    s->st_size = 192;
    return 0;
}
static ssize_t mockRead(int fd, void *buf, size_t sz) {
    assert(fd == 42 && sz == 16);
    ++reads;
    memset(buf, 0, sz);
    memcpy(buf, badMagic ? "INVALID!" : "NMAIRPK1", 8);
    ((uint8_t *)buf)[8] = 1;
    return 16;
}
static int mockClose(int fd) {assert(fd == 42); ++closes; return 0;}
static int mockStatfs(const char *path, struct statfs *sf) {
    assert(!strcmp(path, "/private/var"));
    sf->f_blocks = 4096;
    sf->f_bsize = 4096;
    return denied ? -1 : 0;
}
static int mockSysctl(const char *name, void *out, size_t *size, void *value, size_t bytes) {
    assert(!value && !bytes);
    if (denied) return -1;
    if (!strcmp(name, "hw.memsize")) {
        assert(*size == sizeof(uint64_t));
        *(uint64_t *)out = 16ull << 30;
    } else {
        assert(!strcmp(name, "hw.ncpu") || !strcmp(name, "hw.activecpu"));
        assert(*size == sizeof(int));
        *(int *)out = 8;
    }
    return 0;
}
static CFMutableDictionaryRef mockMatch(const char *name) {
    assert(name && *name);
    return CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
}
static io_service_t mockService(int port, CFDictionaryRef matching CF_RELEASES_ARGUMENT) {
    assert(port == 0 && matching);
    ++probes;
    NSDictionary *p = (__bridge NSDictionary *)CFDictionaryGetValue(matching, CFSTR("IOPropertyMatch"));
    if (p) {
        const bool digitizer = [p[@"DisplayIntegrated"] boolValue] && [p[@"DigitizerCollectionDispatch"] boolValue];
        const bool keys = [p[@"PrimaryUsagePage"] intValue] == 12 && [p[@"PrimaryUsage"] intValue] == 1 &&
                          [p[@"Built-In"] boolValue];
        assert(digitizer != keys);
        ++reports;
    }
    CFRelease(matching);
    return denied ? 0 : 7;
}
static id<MTLDevice> mockMetal(void) {++metalCalls; return nil;}
#undef os_log
#define os_log(log, format, text) mockRecord(text)
#define stat(name, out) mockStat(name, out)
#define open mockOpen
#define read mockRead
#define close mockClose
#define fstat mockFstat
#define statfs(path, sf) mockStatfs(path, sf)
#define sysctlbyname mockSysctl
#define getpagesize() (fakePage ? 4096 : 16384)
#define IOServiceMatching mockMatch
#define IOServiceNameMatching mockMatch
#define IOServiceGetMatchingService mockService
#define IOObjectRelease(service) assert((service) == 7)
#define MTLCreateSystemDefaultDevice mockMetal
#define sleep(seconds) do { assert((seconds) == 12); ++sleepCalls; } while (0)
#define main selfcheckMain
#include "sheng-selfcheck.m"
#undef main

static int invoke(int argc, char *argv[]) {
    reads = opens = closes = probes = sleepCalls = metalCalls = reports = bootRecords = 0;
    gPass = gSkip = gFail = 0;
    checkedPaths = 0;
    layout[0] = usb[0] = 0;
    registered = cancelled = 0;
    return selfcheckMain(argc, argv);
}

int main(void) {
    char *boot[] = {"sheng-selfcheck", "--boot", "--benchmark"};
    char *manual[] = {"sheng-selfcheck", "--benchmark"};
    assert(invoke(2, boot) == 0 && !gFail && !gSkip);
    assert(gPass == 12 && probes == 9 && reports == 2 && sleepCalls == 1 && !metalCalls);
    assert(bootRecords == 15 && opens == 1 && closes == 1 && reads == 1);
    assert(checkedPaths == 8 && !strcmp(layout, "layout-v1 visible=ff missing=00 denied=00 other=00"));
    assert(registered == 1 && cancelled == 1 && !strcmp(usb, "usb-discovery-v1 ready=no family=1 board=1"));
    ready = true;
    incomplete = true;
    assert(invoke(2, boot) == 0 && gPass == 12 && !gFail);
    assert(checkedPaths == 8 && !strcmp(layout, "layout-v1 visible=74 missing=01 denied=08 other=82"));
    assert(registered == 1 && cancelled == 1 && !strcmp(usb, "usb-discovery-v1 ready=yes family=1 board=1"));
    failState = true;
    assert(invoke(2, boot) == 0 && registered == 1 && cancelled == 1);
    assert(!strcmp(usb, "usb-discovery-v1 ready=unknown family=1 board=1"));
    failState = false;
    incomplete = false;
    denied = true;
    assert(invoke(2, boot) == 0 && gPass == 1 && gSkip == 11 && !gFail);
    assert(checkedPaths == 8 && !strcmp(layout, "layout-v1 visible=00 missing=00 denied=ff other=00"));
    assert(opens == 2 && !reads && !closes && !metalCalls);
    assert(!registered && !cancelled && !strcmp(usb, "usb-discovery-v1 ready=unknown family=0 board=0"));
    denied = false;
    badMagic = true;
    assert(invoke(2, boot) == 1 && gFail == 1 && reads == 2 && closes == 2);
    badMagic = false;
    fakePage = true;
    assert(invoke(2, boot) == 1 && gFail == 1 && !metalCalls);
    fakePage = false;
    assert(invoke(3, boot) == 64 && !opens && !probes && !metalCalls);
    assert(invoke(1, manual) == 0 && !sleepCalls && !bootRecords && !metalCalls);
    assert(invoke(2, manual) == 0 && !sleepCalls && !bootRecords && metalCalls == 1);
    assert(!registered && !cancelled && !usb[0]);
    uint8_t header[16] = "NMAIRPK1";
    assert(!hasPackHeader(header, 4096));
    header[8] = 1;
    assert(!hasPackHeader(header, 191) && hasPackHeader(header, 192));
    assert(!hasPackHeader(header, 256ull * 1024 * 1024 + 1));
    header[12] = 1;
    assert(!hasPackHeader(header, 4096));
    puts("PASS sheng-selfcheck replay with mocked hardware, missing data, bad cache, page size and argument handling");
}
