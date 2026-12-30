// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional library for owner clients. No requests, hooks or global state.
#import <Foundation/Foundation.h>

typedef NS_ENUM(NSInteger, ShengEndpoint) {
    ShengEndpointUnknown,
    ShengEndpointArtwork,
    ShengEndpointCatalogue,
    ShengEndpointICloud,
    ShengEndpointICloudContent
};

#ifdef __cplusplus
extern "C" {
#endif
ShengEndpoint ShengStoreEndpoint(NSURL *url);
// Accepts a public URL and constructs a new, unsent, cookieless GET.
NSURLRequest *ShengMetadataRequest(NSURL *url);
// Takes public, unsigned JSON for rendering. Returns a new object or nil.
// It does not modify a network response or any account material.
id ShengCatalogueArtwork(NSData *metadata, NSUInteger *changes);
#ifdef __cplusplus
}
#endif
