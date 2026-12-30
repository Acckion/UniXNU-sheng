// SPDX-License-Identifier: BSD-2-Clause-Patent
// sheng's isolated native AppleAuthStore profile. See ../NOTICE.md.
// Requests the native account type catalogue and StoreKit's current
// storefront in that order. No account lists, sign-in or transaction API.
#import <Foundation/Foundation.h>
#include "startup.h"
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#import <Accounts/Accounts.h>
#import <StoreKit/StoreKit.h>
#import <Network/Network.h>
#include <unistd.h>
#endif

// Compare the launch cache with the upstream store role set. The primary
// job names are stable on 24A446. Never launch a path taken from the cache.
static bool providers(NSDictionary *cache) {
    if (![cache isKindOfClass:NSDictionary.class]) return false;
    NSDictionary *jobs = cache[@"LaunchDaemons"];
    if (![jobs isKindOfClass:NSDictionary.class]) return false;
    // AppStore itself is a staged application. Check all seven daemon
    // roles from the phone policy and the additional tablet endpoints.
    NSArray *store = @[@"accountsd", @"storekitd", @"amsaccountsd", @"jetpackassetd",
                       @"appstored", @"amsengagementd", @"itunesstored"];
    NSArray *other = @[@"appstorecomponentsd", @"akd", @"adid", @"appleaccountd"];
    for (NSString *name in [store arrayByAddingObjectsFromArray:other]) {
        NSString *label = [@"com.apple." stringByAppendingString:name];
        NSString *key = [NSString stringWithFormat:@"/System/Library/LaunchDaemons/%@.plist", label];
        NSDictionary *job = jobs[key];
        if (![job isKindOfClass:NSDictionary.class] || ![job[@"Label"] isEqual:label] ||
            ![job[@"UserName"] isEqual:@"mobile"] || [job[@"Disabled"] isEqual:@YES]) return false;
        NSArray *arguments = job[@"ProgramArguments"];
        NSString *file = job[@"Program"];
        if (!file && [arguments isKindOfClass:NSArray.class]) file = arguments.firstObject;
        if (![file isKindOfClass:NSString.class] || !file.isAbsolutePath ||
            ![file.lastPathComponent isEqual:name]) return false;
        if ([store containsObject:name] && !rw_proc_is_store_proc(file.lastPathComponent.UTF8String))
            return false;
    }
    return true;
}

typedef NSString *(^Lookup)(NSString *);
typedef bool (^Storefront)(void);
static ShengStoreResult activate(unsigned round, bool main, Lookup lookup, Storefront storefront) {
    ShengStoreResult result{ SHENG_WRONG_CONTEXT, round, 0 };
    if (!rw_sync_http_allow_nsurlsession(main)) return result;
    @try {
        unsigned bit = 1;
        for (NSString *name in @[@"iTunesStore", @"AppleID", @"AppleAccount",
                                  @"AppleIDAuthentication", @"CloudKit"]) {
            NSString *identifier = [@"com.apple.account." stringByAppendingString:name];
            if ([identifier isEqual:lookup(identifier)]) result.matched |= bit;
            bit <<= 1;
        }
        if ((result.matched & StoreBoot::required) != StoreBoot::required)
            result.outcome = SHENG_WAIT_ACCOUNT_TYPES;
        else
            result.outcome = storefront() ? SHENG_HAS_STOREFRONT : SHENG_NO_STOREFRONT;
    } @catch (__unused NSException *e) {
        result.outcome = SHENG_FRAMEWORK_ERROR;
    }
    return result;
}

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
// These public selectors still ship in 24A446. SKPaymentQueue is used
// only for its read-only storefront. Never start or observe a purchase.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static ShengStoreResult prepare(unsigned round) {
    @try {
        NSDictionary *cache = [NSDictionary dictionaryWithContentsOfFile:
                                 @"/System/Library/xpc/launchd.plist"];
        if (!providers(cache)) return { SHENG_DISABLED, round, 0 };
        ACAccountStore *store = [[ACAccountStore alloc] init];
        return activate(round, [NSThread isMainThread], ^NSString *(NSString *key) {
            return [store accountTypeWithAccountTypeIdentifier:key].identifier;
        }, ^bool {
            return [SKPaymentQueue defaultQueue].storefront.identifier.length > 0;
        });
    } @catch (__unused NSException *e) {
        return { SHENG_FRAMEWORK_ERROR, round, 0 };
    }
}
#pragma clang diagnostic pop

static StoreBoot state;
static nw_path_monitor_t network;
static dispatch_queue_t serial;
static void (*done)(ShengStoreResult);
static void end(ShengStoreResult result) {
    nw_path_monitor_cancel(network);
    done(result);
}

static void startIfReady() {
    unsigned attempt = state.begin();
    if (!attempt) return;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            ShengStoreResult result = prepare(attempt);
            dispatch_async(serial, ^{
                if (!state.done(attempt, result.matched, result.outcome)) return;
                if (state.stopped) { end(result); return; }
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (attempt == 1 ? 4 : 10) * NSEC_PER_SEC),
                               serial, ^{
                    state.cooling = false;
                    startIfReady();
                });
            });
        }
    });
    // A stalled framework call can hold this one-shot job only, never the
    // process showing the Store. No second attempt if a call did not return.
    int64_t ms = rw_sync_http_loopback_timeout_ms(15, false);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, ms * NSEC_PER_MSEC), serial, ^{
        if (state.inFlight && state.attempt == attempt && state.stop())
            end({ SHENG_BUDGET, attempt, state.known });
    });
}

int ShengStoreStart(void (*finish)(ShengStoreResult)) {
    if (finish == nullptr || getuid() != 501 || geteuid() != 501 ||
        getgid() != 501 || getegid() != 501) return SHENG_WRONG_CONTEXT;
    static dispatch_once_t once;
    __block int status = SHENG_WRONG_CONTEXT;
    dispatch_once(&once, ^{
        serial = dispatch_queue_create("org.unixnu.sheng.store-start", DISPATCH_QUEUE_SERIAL);
        network = nw_path_monitor_create();
        if (!network) { status = SHENG_FRAMEWORK_ERROR; return; }
        done = finish;
        nw_path_monitor_set_queue(network, serial);
        nw_path_monitor_set_update_handler(network, ^(nw_path_t path) {
            state.online = nw_path_get_status(path) == nw_path_status_satisfied;
            startIfReady();
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_SEC), serial, ^{
            if (state.stop())
                end({ state.online ? SHENG_BUDGET : SHENG_WAIT_NETWORK, state.attempt, state.known });
        });
        status = 0;
        nw_path_monitor_start(network);
    });
    return status;
}
#elif !defined(SHENG_STORE_REPLAY)
#error "A host build may use only the offline replay."
#endif
