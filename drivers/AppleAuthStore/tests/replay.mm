// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compiles the same pure startup decisions as the device. The iOS framework
// providers and executable are deliberately not linked on the host.
#define SHENG_STORE_REPLAY 1
#include "../compat/AppleAuthStoreCompat.mm"
#import "../compat/StoreMetadata.h"
#include <cassert>
#include <cstdio>
#include <initializer_list>

static void jobs(const char *file) {
    NSData *content = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:file]];
    assert(content != nil);
    NSDictionary *real = [NSPropertyListSerialization propertyListWithData:content
                        options:NSPropertyListImmutable format:nullptr error:nullptr];
    assert(providers(real));
    assert(!providers(@{}));
    assert(!providers(@{@"LaunchDaemons":@[]}));
    for (NSString *role in @[@"accountsd",@"storekitd",@"amsaccountsd",@"jetpackassetd",
                              @"appstored",@"itunesstored",@"amsengagementd",@"appstorecomponentsd",
                              @"appleaccountd",@"akd",@"adid"]) {
        NSString *key = [NSString stringWithFormat:@"/System/Library/LaunchDaemons/com.apple.%@.plist",role];
        NSMutableDictionary *copy = [real[@"LaunchDaemons"] mutableCopy];
        NSDictionary *table = @{@"LaunchDaemons":copy};
        NSDictionary *old = copy[key];
        [copy removeObjectForKey:key];
        assert(!providers(table));
        for (NSDictionary *change in @[@{@"Label":@"bad"},@{@"UserName":@"root"},
                                        @{@"Disabled":@YES},@{@"Program":@"relative"},
                                        @{@"Program":@"/unexpected/file"}]) {
            NSMutableDictionary *job = [old mutableCopy];
            [job addEntriesFromDictionary:change];
            copy[key] = job;
            assert(!providers(table));
        }
    }
}

static void gate() {
    StoreBoot state;
    assert(!state.begin());
    state.online = true;
    for (unsigned i = 1; i <= 3; ++i) {
        assert(state.begin()==i && !state.begin());
        assert(!state.done(i-1, 0, SHENG_HAS_STOREFRONT));
        assert(state.done(i, 0xff, SHENG_NO_STOREFRONT));
        assert(state.known == StoreBoot::allTypes && !state.begin());
        assert(!state.done(i, 0, SHENG_HAS_STOREFRONT));
        state.cooling = false;
        state.online = false;
        assert(!state.begin());
        state.online = true;
    }
    assert(state.stopped && !state.begin());
    StoreBoot slow;
    slow.online = true;
    assert(slow.begin() == 1 && slow.stop() && !slow.stop());
    assert(!slow.done(1, 31, SHENG_HAS_STOREFRONT) && !slow.begin());
    for (auto outcome : {SHENG_HAS_STOREFRONT, SHENG_DISABLED, SHENG_FRAMEWORK_ERROR,
                         SHENG_BUDGET, SHENG_WRONG_CONTEXT}) {
        StoreBoot run;
        run.online = true;
        assert(run.begin() == 1 && run.done(1, 3, outcome) && run.stopped && !run.begin());
    }
    __block int calls = 0;
    Lookup all = ^NSString *(NSString *identifier) { ++calls; return identifier; };
    Storefront storefront = ^bool { ++calls; return true; };
    assert(activate(1,true,all,storefront).outcome == SHENG_WRONG_CONTEXT && !calls);
    ShengStoreResult missing = activate(1,false,^NSString *(NSString *key) {
        return [key hasSuffix:@"AppleID"] ? nil : key;
    },storefront);
    assert(missing.outcome == SHENG_WAIT_ACCOUNT_TYPES && missing.matched==29 && !calls);
    assert(activate(2,false,all,^bool { return false; }).outcome == SHENG_NO_STOREFRONT && calls==5);
    ShengStoreResult ready = activate(3,false,all,storefront);
    assert(ready.outcome == SHENG_HAS_STOREFRONT && ready.matched==31 && calls==11);
    assert(activate(3,false,all,^bool {
        @throw [NSException exceptionWithName:@"absent" reason:nil userInfo:nil];
    }).outcome == SHENG_FRAMEWORK_ERROR);
}

static NSData *json(id obj) {
    return [NSJSONSerialization dataWithJSONObject:obj options:0 error:nullptr];
}

static void assets() {
    for (NSString *url in @[@"https://is1-ssl.mzstatic.com/image.jpg",
                            @"https://amp-api.apps.apple.com/v1/catalog/test",
                            @"https://amp-api.music.apple.com"]) {
        NSURL *u = [NSURL URLWithString:url];
        NSURLRequest *r = ShengMetadataRequest(u);
        assert([r.URL isEqual:u] && [r.HTTPMethod isEqual:@"GET"] && !r.assumesHTTP3Capable &&
               !r.HTTPShouldHandleCookies && !r.HTTPBody && !r.allHTTPHeaderFields.count);
    }
    for (NSString *url in @[@"http://mzstatic.com", @"https://mzstatic.com.bad.example",
                             @"https://examplemzstatic.com", @"https://mzstatic.com@other.example/",
                             @"https://example.org@is1.mzstatic.com", @"https://amp-api.example",
                             @"https://-test.icloud.com", @"https://icloud.com.example/",
                             @"https://icloud..com", @"https://example.icloud.com:80",
                             @"https://icloud-content.com.cn.example", @"https://foo..mzstatic.com",
                             @"https://mzstatic.com/#example",@"https://example.org/?url=mzstatic.com"]) {
        NSURL *u = [NSURL URLWithString:url];
        assert(ShengStoreEndpoint(u) == ShengEndpointUnknown && !ShengMetadataRequest(u));
    }
    for (NSString *url in @[@"https://icloud.com", @"https://Example.iCloud.com.cn:443/test"]) {
        NSURL *u = [NSURL URLWithString:url];
        assert(ShengStoreEndpoint(u) == ShengEndpointICloud && !ShengMetadataRequest(u));
    }
    for (NSString *url in @[@"https://icloud-content.com", @"https://cdn.icloud-content.com.cn/"]) {
        NSURL *u = [NSURL URLWithString:url];
        assert(ShengStoreEndpoint(u) == ShengEndpointICloudContent && !ShengMetadataRequest(u));
    }
    NSString *good = @"https://is1-ssl.mzstatic.com/image/{w}x{h}.jpg";
    NSString *placeholder = @"https://is1-ssl.mzstatic.com/Placeholder.mill";
    NSArray *icons = @[@"iconArtwork",@"customIconArtwork",@"circularIconArtwork",@"ovalIconArtwork"];
    NSArray *art = @[@"artwork",@"customArtwork",@"circularArtwork",@"ovalArtwork"];
    NSMutableDictionary *values = [NSMutableDictionary dictionary];
    for (NSUInteger i = 0; i < icons.count; ++i) {
        values[icons[i]] = @{@"url":placeholder,@"height":@16};
        values[art[i]] = @{@"url":good};
    }
    NSData *document = json(@[@{@"attributes":values}]);
    NSUInteger changes = 99;
    id rendered = ShengCatalogueArtwork(document,&changes);
    assert(changes==4);
    NSDictionary *result = rendered[0][@"attributes"];
    for (NSString *key in icons) {
        assert([result[key][@"url"] isEqual:good] && [result[key][@"height"] isEqual:@16]);
        assert([values[key][@"url"] isEqual:placeholder]);
    }
    assert([ShengCatalogueArtwork(json(rendered),&changes) isEqual:rendered] && !changes);
    values[@"artwork"] = @{@"url":@"https://example.org/new.jpg"};
    assert(!ShengCatalogueArtwork(json(values),&changes) && !changes);
    assert(!ShengCatalogueArtwork([@"{" dataUsingEncoding:NSUTF8StringEncoding],&changes));
    assert(!ShengCatalogueArtwork([NSMutableData dataWithLength:(4u<<20)+1],nullptr));
    id nested = @[];
    for (int i=0; i<33; ++i) nested = @[nested];
    assert(!ShengCatalogueArtwork(json(nested),nullptr));
}

int main(int argc, char **argv) {
    @autoreleasepool {
        gate();
        assets();
        for (int i = 1; i < argc; ++i) jobs(argv[i]);
        std::printf("PASS role/policy, metadata, serial startup, native errors, %d launch caches\n",argc-1);
    }
}
