// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "StoreMetadata.h"
#include <string.h>
static unsigned char rw_dd_ascii_tolower(unsigned char c) {
    return c >= 'A' && c <= 'Z' ? c + ('a' - 'A') : c;
}
#include "store_metadata.inc"

static BOOL domain(NSString *host, NSString *base) {
    return [host isEqualToString:base] || [host hasSuffix:[@"." stringByAppendingString:base]];
}

ShengEndpoint ShengStoreEndpoint(NSURL *url) {
    if (!url || url.baseURL || ![url.scheme.lowercaseString isEqualToString:@"https"] ||
        url.user || url.password || url.fragment || (url.port && ![url.port isEqual:@443]) ||
        url.absoluteString.length > 4096) return ShengEndpointUnknown;
    NSString *host = url.host.lowercaseString;
    if (!host.length || host.length > 253) return ShengEndpointUnknown;
    NSCharacterSet *notDNS = [[NSCharacterSet characterSetWithCharactersInString:
                               @"abcdefghijklmnopqrstuvwxyz0123456789-"] invertedSet];
    for (NSString *label in [host componentsSeparatedByString:@"."]) {
        if (!label.length || label.length > 63 || [label hasPrefix:@"-"] || [label hasSuffix:@"-"] ||
            [label rangeOfCharacterFromSet:notDNS].location != NSNotFound) return ShengEndpointUnknown;
    }
    if (domain(host, @"mzstatic.com")) return ShengEndpointArtwork;
    if ([host isEqualToString:@"amp-api.apps.apple.com"] ||
        [host isEqualToString:@"amp-api.music.apple.com"]) return ShengEndpointCatalogue;
    if (rw_url_is_icloud_host(url.absoluteString.UTF8String)) return ShengEndpointICloud;
    if (rw_cloudd_host_should_disable_http3(host.UTF8String)) return ShengEndpointICloudContent;
    return ShengEndpointUnknown;
}

NSURLRequest *ShengMetadataRequest(NSURL *url) {
    ShengEndpoint kind = ShengStoreEndpoint(url);
    if (kind != ShengEndpointArtwork && kind != ShengEndpointCatalogue) return nil;
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    request.HTTPShouldHandleCookies = NO;
    // Adapted from AppleAuthStoreCompat.mm 6001-6008. This disables the
    // advance assumption, not HTTP/3 negotiation, TLS or service discovery.
    request.assumesHTTP3Capable = NO;
    return [request copy];
}

// Limit both depth and breadth. Reject the entire correction if even one
// candidate could replace a placeholder with an unrecognised destination.
static bool allowed(id obj, unsigned depth, unsigned *budget) {
    if (depth >= 32 || *budget == 0) return false;
    --*budget;
    if ([obj isKindOfClass:NSArray.class]) {
        for (id value in obj) if (!allowed(value, depth+1, budget)) return false;
    } else if ([obj isKindOfClass:NSDictionary.class]) {
        for (NSString *prefix in @[@"", @"custom", @"circular", @"oval"]) {
            NSString *icon = [prefix stringByAppendingString:prefix.length ? @"IconArtwork" : @"iconArtwork"];
            NSString *art = [prefix stringByAppendingString:prefix.length ? @"Artwork" : @"artwork"];
            id a = obj[icon], b = obj[art];
            if (![a isKindOfClass:NSDictionary.class] || ![b isKindOfClass:NSDictionary.class]) continue;
            id from = a[@"url"], to = b[@"url"];
            if (![from isKindOfClass:NSString.class] || ![to isKindOfClass:NSString.class] ||
                ![from containsString:@"Placeholder.mill"] || [to containsString:@"Placeholder.mill"]) continue;
            if (ShengStoreEndpoint([NSURL URLWithString:to]) != ShengEndpointArtwork) return false;
        }
        for (id value in [obj allValues]) if (!allowed(value, depth+1, budget)) return false;
    }
    return true;
}

id ShengCatalogueArtwork(NSData *metadata, NSUInteger *changes) {
    if (changes) *changes = 0;
    if (!metadata.length || metadata.length > (4u << 20)) return nil;
    id obj = [NSJSONSerialization JSONObjectWithData:metadata
                     options:NSJSONReadingMutableContainers error:nullptr];
    unsigned budget = 50000;
    if ((![obj isKindOfClass:NSArray.class] && ![obj isKindOfClass:NSDictionary.class]) ||
        !allowed(obj, 0, &budget)) return nil;
    int updates = rw_fix_icons_walk(obj, 0);
    if (changes) *changes = static_cast<NSUInteger>(updates);
    return obj;
}
