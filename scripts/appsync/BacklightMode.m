// SPDX-License-Identifier: GPL-3.0-or-later
// CoreBrightness on iPadOS 27 selects VMBLControl when MobileGestalt reports IsVirtualDevice, and that control drops every brightness
// request. The board reports a virtual platform for AMFI (ADT vmm-present) and many other frameworks read the same answer, so it stays
// true. Only backboardd's choice changes: initBLControl: gets the mode a physical device gets (1 instead of 3).
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <dlfcn.h>
#import <stdlib.h>
#import <string.h>

// Only for sheng on iPadOS 27.0.1 (24A446). Preserve the requested factor.
// A fading OFF followed by a matching full restore is the only alternative
// key permitted. Never generate a request, read an I/O service or set nits.
#import <sys/sysctl.h>
static void (*originalDisplayProperty)(id, SEL, id, id);
static NSObject *displayStateLock;
static __weak id factorController;
static __weak NSThread *periodThread;
static BOOL sawOff, sawPeriod;

static BOOL isBackboardBuild(void) {
    char build[32] = {0};
    size_t size = sizeof(build);
    return sysctlbyname("kern.osversion", build, &size, NULL, 0) == 0 &&
           size == sizeof("24A446") && !memcmp(build, "24A446", sizeof("24A446"));
}

static id displayKey(id receiver, id value, id key) {
    if (![key isKindOfClass:NSString.class]) return key;
    BOOL period = [key isEqualToString:@"DisplayBrightnessFadePeriod"];
    BOOL faded = [key isEqualToString:@"DisplayBrightnessFactorWithFade"];
    BOOL factor = [key isEqualToString:@"DisplayBrightnessFactor"] ||
                  [key isEqualToString:@"DisplayBrightnessFactorPending"];
    BOOL exactFloat = (period || faded) && [value isKindOfClass:NSNumber.class] &&
                      !strcmp([value objCType], @encode(float));
    float number = exactFloat ? [value floatValue] : -1.f;
    @synchronized (displayStateLock) {
        if (factorController != receiver) {
            factorController = receiver;
            sawOff = sawPeriod = NO;
        }
        BOOL paired = sawPeriod && periodThread == NSThread.currentThread;
        sawPeriod = NO;
        if (period && number >= 0.18495f && number < 0.18505f) {
            periodThread = NSThread.currentThread;
            sawPeriod = YES;
        } else if (faded) {
            BOOL restore = paired && sawOff && number == 1.f;
            sawOff = paired && number == 0.f;
            if (restore) return @"DisplayBrightnessFactor";
        } else if (factor) {
            sawOff = NO;
        }
    }
    return key;
}

static void setDisplayProperty(id self, SEL command, id value, id key) {
    id selected = displayKey(self, value, key);
    originalDisplayProperty(self, command, value, selected);
}

static void prepareDisplayRestore(void) {
    if (!isBackboardBuild()) return;
    Class cls = objc_getClass("BKDisplayBrightnessController");
    SEL key = sel_registerName("setProperty:forKey:");
    Method setter = cls ? class_getInstanceMethod(cls, key) : NULL;
    if (!setter || setter == class_getInstanceMethod(class_getSuperclass(cls), key)) return;
    const char *encoding = method_getTypeEncoding(setter);
    if (!encoding || strcmp(encoding, "v32@0:8@16@24")) return;
    displayStateLock = [NSObject new];
    if (!displayStateLock) return;
    originalDisplayProperty = (void *)method_getImplementation(setter);
    if (originalDisplayProperty) method_setImplementation(setter, (IMP)setDisplayProperty);
}

static BOOL (*originalInit)(id, SEL, long long);

static BOOL initBLControl(id self, SEL command, long long mode) {
    return originalInit(self, command, mode == 3 ? 1 : mode);
}

__attribute__((constructor)) static void start(void) {
    if (strcmp(getprogname(), "backboardd")) return;
    @autoreleasepool {
        dlopen("/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness", RTLD_NOW);
        Method method = class_getInstanceMethod(objc_getClass("BrightnessSystemInternal"), sel_registerName("initBLControl:"));
        char type[16] = "";
        if (method) method_getArgumentType(method, 2, type, sizeof(type));
        if (!method || method_getNumberOfArguments(method) != 3 || !strchr("qQlL", type[0]) || !type[0]) {
            NSLog(@"[UniXNU backlight] initBLControl: ABI mismatch; inactive");
            return;
        }
        originalInit = (void *)method_setImplementation(method, (IMP)initBLControl);
        prepareDisplayRestore();
        NSLog(@"[UniXNU backlight] physical brightness control selected");
    }
}
