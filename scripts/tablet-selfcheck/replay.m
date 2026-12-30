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
static char layout[192], parents[192];
static char temp[192];
static unsigned tempPaths, accessCalls;
static int mockTemp(const char *path, struct stat *s) {
    static const char *const expected[] = {
        "/private/var/mobile/tmp", "/private/var/tmp",
        "/private/var/mobile/Containers/Temp", "/private/var/containers/Temp",
        "/private/var/mobile/Containers", "/private/var/containers/Data",
        "/private/var/mobile/Containers/Data/InternalDaemon", "/private/var/mobile/Library/Caches"
    };
    const unsigned i = tempPaths++;
    assert(i < 8 && !strcmp(path, expected[i]));
    if (denied) { errno = EACCES; return -1; }
    if (incomplete && i == 2) { errno = ENOENT; return -1; }
    if (incomplete && i == 3) { errno = EPERM; return -1; }
    if (incomplete && i == 4) { errno = EIO; return -1; }
    s->st_uid = i == 1 ? 0 : 501;
    s->st_gid = i == 0 ? 20 : 501;
    s->st_mode = !incomplete ? S_IFDIR : i == 5 ? S_IFLNK : i == 6 ? S_IFREG : S_IFDIR;
    return 0;
}
static int mockAccess(const char *path, int mode) {
    assert(!denied && mode == (R_OK | W_OK | X_OK));
    assert(!incomplete || tempPaths == 1 || tempPaths == 2 || tempPaths == 8);
    ++accessCalls;
    return strcmp(path, "/private/var/tmp") ? 0 : -1;
}
static bool parentLinks;
static int mockStat(const char *path, struct stat *s) {
    assert(checkedPaths < 9);
    const unsigned index = checkedPaths++;
    if (index < 3) assert(!strncmp(path, "/Applications/", 14) || !strncmp(path, "/System/Library/", 16));
    else if (index < 8) assert(!strncmp(path, "/private/var/mobile/Containers/", strlen("/private/var/mobile/Containers/")));
    else assert(!strcmp(path, "/private/var/containers/Data/InternalDaemon"));
    if (denied) { errno = EACCES; return -1; }
    if (incomplete && index == 0) { errno = ENOENT; return -1; }
    if (incomplete && index == 3) { errno = EPERM; return -1; }
    if (incomplete && index == 7) { errno = EIO; return -1; }
    if (incomplete && index == 8) { errno = ENOENT; return -1; }
    s->st_mode = index < 3 ? S_IFREG : S_IFDIR;
    if (parentLinks && index == 4) s->st_mode = S_IFLNK;
    if (parentLinks && index == 8) s->st_mode = S_IFREG;
    s->st_size = incomplete && index == 1 ? 0 : 12;
    return 0;
}
static char typeRecord[128];
static void mockRecord(const char *text) {
    ++bootRecords;
    if (!strncmp(text, "types-v1", 8)) snprintf(typeRecord, sizeof(typeRecord), "%s", text);
    if (!strncmp(text, "temp-v1", 7)) snprintf(temp, sizeof(temp), "%s", text);
    if (!strncmp(text,"usb-discovery-v1",16)) snprintf(usb,sizeof(usb),"%s",text);
    if (!strncmp(text, "layout-v1", 9)) snprintf(layout, sizeof(layout), "%s", text);
    if (!strncmp(text, "parents-v2", 10)) snprintf(parents, sizeof(parents), "%s", text);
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
#define stat(name, out) (assert(checkedPaths < 3), mockStat(name, out))
#define lstat(name, out) (assert(checkedPaths >= 3), checkedPaths == 9 ? mockTemp(name, out) : mockStat(name, out))
#define access(name, mode) mockAccess(name, mode)
static uid_t mockEffectiveUser(void) {return denied ? 0 : 501;}
#define getuid() ((uid_t)501)
#define geteuid() mockEffectiveUser()
#define getgid() ((gid_t)501)
#define getegid() ((gid_t)501)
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
#define sleep(seconds) do { assert((seconds) == 12 || (seconds) == 45); ++sleepCalls; } while (0)
#define SHENG_ACCOUNT_TYPE_REPLAY 1
struct typeResult;
static struct typeResult systemTypes(void);
#define main selfcheckMain
#include "sheng-selfcheck.m"
#undef main

static unsigned queries;
static struct typeResult systemTypes(void) {
    return typeLookups(^NSString *(NSString *key) {
        assert(![NSThread isMainThread]);
        ++queries;
        if ([key isEqualToString:@"com.apple.account.AppleID"]) return nil;
        if ([key isEqualToString:@"com.apple.account.AppleAccount"]) return @"different";
        if ([key isEqualToString:@"com.apple.account.AppleIDAuthentication"])
            @throw [NSException exceptionWithName:@"Fixture" reason:@"Synthetic" userInfo:nil];
        assert([key isEqualToString:@"com.apple.account.iTunesStore"] ||
               [key isEqualToString:@"com.apple.account.CloudKit"]);
        return key;
    });
}

static int invoke(int argc, char *argv[]) {
    reads = opens = closes = probes = sleepCalls = metalCalls = reports = bootRecords = 0;
    gPass = gSkip = gFail = 0;
    checkedPaths = 0;
    tempPaths = accessCalls = 0;
    queries = 0;
    typeRecord[0] = 0;
    temp[0] = 0;
    layout[0] = parents[0] = usb[0] = 0;
    registered = cancelled = 0;
    return selfcheckMain(argc, argv);
}

int main(void) {
    char *boot[] = {"sheng-selfcheck", "--boot", "--benchmark"};
    char *manual[] = {"sheng-selfcheck", "--benchmark"};
    assert(invoke(2, boot) == 0 && !gFail && !gSkip);
    assert(gPass == 12 && probes == 9 && reports == 2 && sleepCalls == 2 && !metalCalls);
    assert(bootRecords == 19 && opens == 1 && closes == 1 && reads == 1);
    assert(queries == 10 && !strcmp(typeRecord, "types-v1 round=2 match=11 unseen=02 different=04 failed=08"));
    assert(tempPaths == 8 && accessCalls == 8);
    assert(!strcmp(temp, "temp-v1 mobile=1 dirs=ff rwx=fd owner=fd group=fe missing=00 denied=00 links=00 other=00"));
    assert(checkedPaths == 9 && !strcmp(layout, "layout-v1 visible=ff missing=00 denied=00 other=00"));
    assert(!strcmp(parents, "parents-v2 visible=3f missing=00 denied=00 links=00 other=00"));
    assert(registered == 1 && cancelled == 1 && !strcmp(usb, "usb-discovery-v1 ready=no family=1 board=1"));
    ready = true;
    incomplete = true;
    assert(invoke(2, boot) == 0 && gPass == 12 && !gFail);
    assert(checkedPaths == 9 && !strcmp(layout, "layout-v1 visible=74 missing=01 denied=08 other=82"));
    assert(!strcmp(parents, "parents-v2 visible=0e missing=20 denied=01 links=00 other=10"));
    assert(accessCalls == 3 && !strcmp(temp, "temp-v1 mobile=1 dirs=83 rwx=81 owner=81 group=82 missing=04 denied=08 links=20 other=50"));
    assert(registered == 1 && cancelled == 1 && !strcmp(usb, "usb-discovery-v1 ready=yes family=1 board=1"));
    failState = true;
    assert(invoke(2, boot) == 0 && registered == 1 && cancelled == 1);
    assert(!strcmp(usb, "usb-discovery-v1 ready=unknown family=1 board=1"));
    failState = false;
    incomplete = false;
    parentLinks = true;
    assert(invoke(2, boot) == 0 && !gFail);
    assert(!strcmp(layout, "layout-v1 visible=ef missing=00 denied=00 other=10"));
    assert(!strcmp(parents, "parents-v2 visible=1d missing=00 denied=00 links=02 other=20"));
    parentLinks = false;
    denied = true;
    assert(invoke(2, boot) == 0 && gPass == 1 && gSkip == 11 && !gFail);
    assert(queries == 0 && sleepCalls == 1 && !strcmp(typeRecord, "types-v1 skipped"));
    assert(checkedPaths == 9 && !strcmp(layout, "layout-v1 visible=00 missing=00 denied=ff other=00"));
    assert(!strcmp(parents, "parents-v2 visible=00 missing=00 denied=3f links=00 other=00"));
    assert(tempPaths == 8 && !accessCalls);
    assert(!strcmp(temp, "temp-v1 mobile=0 dirs=00 rwx=00 owner=00 group=00 missing=00 denied=ff links=00 other=00"));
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
    assert(queries == 0);
    assert(invoke(2, manual) == 0 && !sleepCalls && !bootRecords && metalCalls == 1);
    assert(queries == 0);
    assert(!tempPaths && !accessCalls && !temp[0]);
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
