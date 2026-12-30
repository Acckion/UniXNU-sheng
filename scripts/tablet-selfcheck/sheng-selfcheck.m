// SPDX-License-Identifier: BSD-2-Clause-Patent
// Adapted from Kerfand/UniXNU-fuxi, package/fuxi-selfcheck.m
// 5449614749f2d9ea230fdf8d51f4c715a8a56bfe. See LICENSE.txt.
// sheng / iPadOS 27. Report hardware, fixed OS paths and type visibility.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <IOKit/IOKitLib.h>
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

static unsigned gPass, gSkip, gFail;
static bool gBoot;

static void logLine(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void logLine(const char *fmt, ...) {
    char buf[192];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (gBoot) {
        os_log(OS_LOG_DEFAULT, "sheng-selfcheck %{public}s", buf);
    } else {
        puts(buf);
    }
}

#include "sheng-account-types.h"

static double nowSec(void) {
    static mach_timebase_info_data_t tb = {0, 0};
    if (tb.denom == 0 && mach_timebase_info(&tb) != KERN_SUCCESS) return 0.0;
    uint64_t t = mach_absolute_time();
    return ((double)t * (double)tb.numer / (double)tb.denom) / 1e9;
}

static void observe(const char *name, bool present) {
    if (present) ++gPass;
    else ++gSkip;
    logLine("%s %s", present ? "PASS" : "SKIP", name);
}

static void failure(const char *name) {
    ++gFail;
    logLine("FAIL %s", name);
}

// The original class and name lookups only need a single boolean result.
// Ask the registry to match fixed properties without fetching any device fields.
static bool hasMatch(CFMutableDictionaryRef matching, NSDictionary *properties) {
    if (!matching) return false;
    if (properties) CFDictionarySetValue(matching, CFSTR("IOPropertyMatch"), (__bridge CFDictionaryRef)properties);
    io_service_t service = IOServiceGetMatchingService(0, matching);
    if (!service) return false;
    IOObjectRelease(service);
    return true;
}

static bool hasClass(const char *name) {return hasMatch(IOServiceMatching(name), nil);}
static bool hasName(const char *name) {return hasMatch(IOServiceNameMatching(name), nil);}

// Check the NMAIRPK1 envelope only. Integrity checks for individual entries
// remain with the normal cache loader when those entries are used.
static bool hasPackHeader(const uint8_t header[16], uint64_t bytes) {
    if (memcmp(header, "NMAIRPK1", 8) || bytes > 256ull * 1024 * 1024) return false;
    uint32_t count = 0, reserved = 0;
    memcpy(&count, header + 8, sizeof count);
    memcpy(&reserved, header + 12, sizeof reserved);
    return reserved == 0 && count > 0 && count <= (1u << 20) && bytes >= 16ull + 176ull * count;
}

static void checkShaders(void) {
    static const char *const packPaths[] = {
        "/System/Library/Extensions/NativeAdrenoMetal.bundle/air-cache.nmpack",
        "/private/var/ngpu/addons/NativeAdrenoMetal.bundle/air-cache.nmpack",
        NULL
    };
    bool readable = false;
    for (int i = 0; packPaths[i]; ++i) {
        int fd = open(packPaths[i], O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        if (fd < 0) continue;
        struct stat st;
        uint8_t header[16];
        const bool regular = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size >= 0;
        const ssize_t n = regular ? read(fd, header, sizeof header) : -1;
        close(fd);
        if (n < 0) continue;
        readable = true;
        if (n == (ssize_t)sizeof header && hasPackHeader(header, (uint64_t)st.st_size)) {
            observe("shader-pack-header", true);
            return;
        }
    }
    if (readable) failure("shader-pack-header");
    else observe("shader-pack-header", false);
}

static bool readSysctl(const char *name, void *out, size_t size) {
    size_t length = size;
    return sysctlbyname(name, out, &length, NULL, 0) == 0 && length == size;
}

static void checkCpu(void) {
    int ncpu = 0, active = 0;
    if (!readSysctl("hw.ncpu", &ncpu, sizeof ncpu) || !readSysctl("hw.activecpu", &active, sizeof active)) {
        observe("cpu-count", false);
    } else if (active < 1 || ncpu < active) {
        failure("cpu-count");
    } else {
        ++gPass;
        logLine("PASS cpu-count active=%d total=%d", active, ncpu);
    }
}

static void checkGpu(void) {
    observe("gpu-service", hasClass("NativeAdrenoGpuService") || hasClass("NativeAdrenoGpuPublished") ||
            hasClass("AGXAccelerator"));
}

static void checkRam(void) {
    uint64_t mem = 0;
    if (!readSysctl("hw.memsize", &mem, sizeof mem)) observe("ram", false);
    else if (!mem) failure("ram");
    else {
        ++gPass;
        logLine("PASS ram MiB=%llu", (unsigned long long)(mem >> 20));
    }
    if (getpagesize() == 16384) observe("16k-pages", true);
    else failure("16k-pages");
}

static void checkUfs(void) {
    struct statfs sf;
    observe("ufs-service", hasClass("NativeUfsBlock") || hasClass("NativeUfs"));
    observe("data-filesystem", statfs("/private/var", &sf) == 0 && sf.f_blocks > 0 && sf.f_bsize > 0);
}

// Compare the paths seen in the mobile launch context with the sealed image.
// Only check metadata on named parents and system files. Never enumerate containers,
// query an account, record a pathname, create directories or change ownership.
static void checkServices(void) {
    static const char *const paths[] = {
        "/Applications/AppStore.app/AppStore",
        "/System/Library/PrivateFrameworks/AppleMediaServices.framework/app.jetpack",
        "/System/Library/PrivateFrameworks/AuthKitUI.framework/PlugIns/AKSecondFactorAlert.appex/Info.plist",
        "/private/var/mobile/Containers/Data/Application",
        "/private/var/mobile/Containers/Data/InternalDaemon",
        "/private/var/mobile/Containers/Data/PluginKitPlugin",
        "/private/var/mobile/Containers/Shared/AppGroup",
        "/private/var/mobile/Containers/Temp",
        "/private/var/containers/Data/InternalDaemon",
    };
    unsigned visible = 0, missing = 0, denied = 0, links = 0, other = 0;
    for (unsigned i = 0; i < sizeof(paths) / sizeof(*paths); ++i) {
        struct stat sb;
        const unsigned bit = 1u << i;
        // Do not follow a link at the final component of a Data parent.
        if ((i < 3 ? stat(paths[i], &sb) : lstat(paths[i], &sb)) == 0) {
            if (i < 3 ? (S_ISREG(sb.st_mode) && sb.st_size > 0) : S_ISDIR(sb.st_mode))
                visible |= bit;
            else if (S_ISLNK(sb.st_mode)) links |= bit;
            else other |= bit;
        } else if (errno == ENOENT) missing |= bit;
        else if (errno == EACCES || errno == EPERM) denied |= bit;
        else other |= bit;
    }
    // Preserve the original eight fields. Report the six fuxi seed parents
    // independently so consumers never add them to the legacy counts.
    logLine("layout-v1 visible=%02x missing=%02x denied=%02x other=%02x",
            visible & 255, missing & 255, denied & 255, (links | other) & 255);
    logLine("parents-v2 visible=%02x missing=%02x denied=%02x links=%02x other=%02x",
            visible >> 3, missing >> 3, denied >> 3, links >> 3, other >> 3);
}

// The mobile launch context does not share app or daemon-specific access
// rights. Check fixed parents only. access() does not open or create a file.
// A positive answer is a hint for this observer, never a claim about akd.
static void checkTemporaryParents(void) {
    static const char *const paths[] = {
        "/private/var/mobile/tmp", "/private/var/tmp",
        "/private/var/mobile/Containers/Temp", "/private/var/containers/Temp",
        "/private/var/mobile/Containers", "/private/var/containers/Data",
        "/private/var/mobile/Containers/Data/InternalDaemon",
        "/private/var/mobile/Library/Caches",
    };
    unsigned dirs = 0, usable = 0, owner = 0, group = 0, missing = 0, denied = 0, links = 0, other = 0;
    const uid_t uid = getuid();
    for (unsigned i = 0; i < sizeof(paths) / sizeof(*paths); ++i) {
        const unsigned bit = 1u << i;
        struct stat entry;
        if (lstat(paths[i], &entry) != 0) {
            if (errno == ENOENT) missing |= bit;
            else if (errno == EACCES || errno == EPERM) denied |= bit;
            else other |= bit;
        } else if (S_ISLNK(entry.st_mode)) links |= bit;
        else if (!S_ISDIR(entry.st_mode)) other |= bit;
        else {
            dirs |= bit;
            if (entry.st_uid == uid) owner |= bit;
            if (entry.st_gid == 501) group |= bit;
            if (access(paths[i], R_OK | W_OK | X_OK) == 0) usable |= bit;
        }
    }
    logLine("temp-v1 mobile=%u dirs=%02x rwx=%02x owner=%02x group=%02x missing=%02x denied=%02x links=%02x other=%02x",
            (unsigned)(uid == 501 && geteuid() == uid && getgid() == 501 && getegid() == 501),
            dirs, usable, owner, group, missing, denied, links, other);
}

// Observe the same availability flag the 24A446 configd plugin waits for.
// Readiness is not trust, pairing, or permission to share any data. The
// mobile service may be denied access. Do not print raw notification data,
// device fields or service handles, and never post or modify notifications.
static void checkUsbDiscovery(void) {
    int token = -1;
    uint64_t state = 0;
    const char *ready = "unknown";
    if (notify_register_check("com.apple.mobile.lockdown", &token) == NOTIFY_STATUS_OK) {
        if (notify_get_state(token, &state) == NOTIFY_STATUS_OK) ready = state ? "yes" : "no";
        (void)notify_cancel(token);
    }
    const bool family = hasClass("IOUSBDeviceController");
    const bool board = hasClass("QcomDwc3Xdci");
    logLine("usb-discovery-v1 ready=%s family=%u board=%u", ready, (unsigned)family, (unsigned)board);
}

static void checkTouch(void) {
    observe("digitizer", hasMatch(IOServiceMatching("NativeHidInput"),
                                 @{@"DisplayIntegrated": @YES, @"DigitizerCollectionDispatch": @YES}));
}

static void checkButtons(void) {
    observe("consumer-keys", hasMatch(IOServiceMatching("NativeHidInput"),
                                     @{@"PrimaryUsagePage": @12, @"PrimaryUsage": @1, @"Built-In": @YES}));
}

static void checkDisplay(void) {
    observe("display", hasClass("NativeLegacyDisplay") || hasName("gop-display"));
    observe("backlight", hasClass("AppleARMBacklight") || hasClass("ShengBacklight"));
}

static void checkAudio(void) {
    observe("audio", hasClass("NativeIOA2Device") || hasClass("IOAudio2Device") || hasClass("ShengAudio"));
}

// Manual measurements only. No shader compilation, file benchmark, or disk cache writes.
static void benchmark(void) {
    volatile uint64_t acc = 0;
    double t0 = nowSec();
    for (uint64_t i = 0; i < 4000000ULL; ++i) acc += (i * 2654435761ULL) >> 7;
    const double elapsed = nowSec() - t0;
    if (elapsed > 0 && acc) logLine("CPU 4M ALU ms=%.2f", elapsed * 1000.0);
    else observe("cpu-timer", false);
    const size_t bytes = 4u * 1024u * 1024u;
    void *src = malloc(bytes);
    void *dst = malloc(bytes);
    if (src && dst) {
        memset(src, 0x5A, bytes);
        memset(dst, 0, bytes);
        const int iters = 4;
        void *(*volatile copy)(void *, const void *, size_t) = memcpy;
        copy(dst, src, bytes);
        t0 = nowSec();
        for (int i = 0; i < iters; ++i) copy(dst, src, bytes);
        const double dt = nowSec() - t0;
        if (memcmp(dst, src, bytes)) failure("ram-copy");
        else if (dt > 0) logLine("RAM copy MiB/s=%.1f", (double)bytes * iters / (1024.0 * 1024.0 * dt));
        else observe("ram-timer", false);
    } else observe("ram-benchmark", false);
    free(src);
    free(dst);
    observe("metal-default-device", MTLCreateSystemDefaultDevice() != nil);
}

int main(int argc, char **argv) {
    gBoot = argc == 2 && !strcmp(argv[1], "--boot");
    const bool bench = argc == 2 && !strcmp(argv[1], "--benchmark");
    if (argc != 1 && !gBoot && !bench) {
        puts("usage: sheng-selfcheck [--boot|--benchmark]");
        return 64;
    }
    if (gBoot) sleep(12);
    @autoreleasepool {
        checkShaders();
        checkCpu();
        checkGpu();
        checkRam();
        checkUfs();
        checkServices();
        if (gBoot) checkTemporaryParents();
        if (gBoot) checkUsbDiscovery();
        checkTouch();
        checkButtons();
        checkDisplay();
        checkAudio();
        if (bench) benchmark();
        logLine("summary pass=%u skip=%u fail=%u", gPass, gSkip, gFail);
    }
    if (gBoot) checkAccountTypes();
    return gFail ? 1 : 0;
}
