// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed account *type* metadata from the 24A446 system bundles. No account,
// user identifiers, sign-in, secrets, service overrides or prompt requests.
#pragma once
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#import <Accounts/Accounts.h>
#elif !defined(SHENG_ACCOUNT_TYPE_REPLAY)
#error "Only the mock replay may build this for another platform"
#endif

struct typeResult {
    unsigned match, unseen, different, failed;
};

static struct typeResult typeLookups(NSString *(^lookup)(NSString *)) {
    NSString *const types[] = {
        @"com.apple.account.iTunesStore", @"com.apple.account.AppleID",
        @"com.apple.account.AppleAccount", @"com.apple.account.AppleIDAuthentication",
        @"com.apple.account.CloudKit"
    };
    struct typeResult r = {0};
    for (unsigned i = 0; i < sizeof(types) / sizeof(types[0]); ++i) {
        const unsigned bit = 1u << i;
        @try {
            NSString *actual = lookup(types[i]);
            if (!actual) r.unseen |= bit;
            else if ([types[i] isEqualToString:actual]) r.match |= bit;
            else r.different |= bit;
        } @catch (__unused NSException *error) {
            r.failed |= bit;
        }
    }
    return r;
}

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
// This synchronous public API is deprecated. It is diagnostic only. An
// unavailable result in this caller cannot establish a missing database row.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static struct typeResult systemTypes(void) {
    ACAccountStore *store = [[ACAccountStore alloc] init];
    if (!store) return (struct typeResult){.failed=31};
    return typeLookups(^NSString *(NSString *key) {
        ACAccountType *kind = [store accountTypeWithAccountTypeIdentifier:key];
        return kind.identifier;
    });
}
#pragma clang diagnostic pop
#endif

static bool checkTypeRound(unsigned round, uint64_t limitNs) {
    __block struct typeResult result = {.failed=31};
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            @try { result = systemTypes(); }
            @catch (__unused NSException *exception) { result = (struct typeResult){.failed=31}; }
            dispatch_semaphore_signal(done);
        }
    });
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)limitNs)) != 0) {
        logLine("types-v1 round=%u timeout", round);
        return false;
    }
    logLine("types-v1 round=%u match=%02x unseen=%02x different=%02x failed=%02x",
            round, result.match, result.unseen, result.different, result.failed);
    return true;
}

static void checkAccountTypes(void) {
    if (getuid() != 501 || geteuid() != 501 || getgid() != 501 || getegid() != 501) {
        logLine("types-v1 skipped");
        return;
    }
    // Compare two independent stores. Avoid holding up any hardware checks.
    if (checkTypeRound(1, 3 * NSEC_PER_SEC)) {
        sleep(45);
        (void)checkTypeRound(2, 3 * NSEC_PER_SEC);
    }
}
