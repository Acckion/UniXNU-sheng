// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only exercise of the actual NativeMetal cache and retry blocks.
#import <Foundation/Foundation.h>
#include <CommonCrypto/CommonDigest.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstring>
#include <list>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

static const std::string &nm_v2_kern_osversion() {
    static const std::string version = "24A446";
    return version;
}
static NSString *testDirectory = nil;
static NSString *nm_v2_msl_cache_dir(BOOL *naming) {
    *naming = NO;
    return testDirectory;
}
#include "cache.inc"

using Key = NMV2MslMemCache::Key;
static Key key(unsigned i) {
    Key k{};
    std::memcpy(k.data(), &i, sizeof(i));
    return k;
}
static NSData *blob(NSUInteger size) {
    NSMutableData *bytes = [NSMutableData dataWithLength:size];
    if (size >= 4) std::memcpy(bytes.mutableBytes, "MTLB", 4);
    return bytes;
}
static void verifyKeys() {
    Key a{}, b{}, c{}, d{};
    NSData *src = [@"vertex shader test" dataUsingEncoding:NSUTF8StringEncoding];
    NSData *other = [@"fragment shader test" dataUsingEncoding:NSUTF8StringEncoding];
    assert(!nm_v2_msl_cache_path_and_digest(@"-O2", src, a.data(), nullptr));
    assert(!nm_v2_msl_cache_path_and_digest(@"-O3", src, b.data(), nullptr));
    assert(!nm_v2_msl_cache_path_and_digest(@"-O2", other, c.data(), nullptr));
    assert(a != Key{} && a != b && b != c && a != c);
    // Only the path string is computed. The test reads and writes no cache files.
    testDirectory = @"/unused-test-cache";
    NSString *path = nm_v2_msl_cache_path_and_digest(@"-O2", src, d.data(), nullptr);
    assert([path hasSuffix:@".mtlb"] && a == d);
    testDirectory = nil;
    auto &cache = nm_v2_msl_mem_cache();
    NSData *payload = blob(64);
    cache.store(a.data(), payload);
    assert(cache.lookup(a.data()) == payload && !cache.lookup(b.data()) && !cache.lookup(c.data()));
}
static void verifyBounds() {
    NMV2MslMemCache cache{};
    constexpr size_t limit = 2u * 1024u * 1024u;
    cache.store(key(1).data(), nil);
    cache.store(key(1).data(), blob(3));
    cache.store(key(1).data(), blob(limit+1));
    assert(cache.lru.empty() && cache.map.empty() && cache.totalBytes == 0);
    for (unsigned i = 0; i < 256; ++i) cache.store(key(i).data(), blob(4));
    assert(cache.lookup(key(0).data()));
    cache.store(key(256).data(), blob(4));
    assert(cache.lru.size() == 256 && cache.map.size() == 256);
    assert(cache.lookup(key(0).data()) && !cache.lookup(key(1).data()));
    cache.store(key(0).data(), blob(16));
    assert(cache.totalBytes == 255 * 4 + 16 && cache.lookup(key(0).data()).length == 16);
    NMV2MslMemCache large{};
    NSData *block = blob(limit);
    for (unsigned i = 0; i < 9; ++i) large.store(key(i).data(), block);
    assert(large.map.size() == 8 && large.totalBytes == 16u * 1024u * 1024u);
    assert(!large.lookup(key(0).data()) && large.lookup(key(1).data()));
}
static void verifyRace() {
    NMV2MslMemCache shared{};
    std::array<std::thread, 4> threads;
    for (unsigned i = 0; i < threads.size(); ++i) {
        threads[i] = std::thread([&, i] {
            @autoreleasepool {
                for (unsigned j = 0; j < 2000; ++j) {
                    auto k = key((j * 17 + i) % 320);
                    shared.store(k.data(), blob(4 + i));
                    NSData *item = shared.lookup(k.data());
                    if (item) assert(item.length >= 4 && item.length <= 7);
                }
            }
        });
    }
    for (auto &thread : threads) thread.join();
    assert(shared.lru.size() == shared.map.size() && shared.lru.size() == 256);
    size_t sum = 0;
    for (auto &item : shared.lru) sum += item.mtlb.length;
    assert(sum == shared.totalBytes);
}
static unsigned retries;
static BOOL succeeds;
static NSData *nm_v2_mtlcompiler_codegen(unsigned op, const std::vector<uint8_t> &request,
                                       NSString **warning, NSString **) {
    ++retries;
    assert(op == 13 && request.size() >= 16);
    uint64_t source = 0, options = 0;
    std::memcpy(&source, request.data(), 8);
    std::memcpy(&options, request.data()+8, 8);
    assert(source == 8 && options == 4 && request.size() == 16 + source + options);
    assert(std::memcmp(request.data()+16, "shader\0\0", 8) == 0);
    assert(std::memcmp(request.data()+16+source, "-O2", 4) == 0);
    *warning = @"second";
    return succeeds ? blob(8) : nil;
}
static void verifyRetry(BOOL hit, BOOL moduleFlag, BOOL success) {
    retries = 0;
    succeeds = success;
    NSString *warnings = @"first", *failure = hit ? nil : @"failure";
    NSData *metallib = hit ? blob(8) : nil;
    NSString *cacheKeyArgs = @"-O2";
    NSString *compileArgs = moduleFlag ? @"-O2 -fmodules-cache-path=unused" : cacheKeyArgs;
    NSData *srcUtf8 = [@"shader" dataUsingEncoding:NSUTF8StringEncoding];
    const uint64_t sourceBytes = 8;
#include "retry.inc"
    const bool retried = !hit && moduleFlag;
    assert(retries == (retried ? 1u : 0u));
    assert((metallib != nil) == (hit || (retried && success)));
    assert((failure == nil) == (metallib != nil));
    assert([warnings isEqualToString:(retried && success ? @"second" : @"first")]);
}
int main() {
    @autoreleasepool {
        verifyKeys();
        verifyBounds();
        verifyRace();
        for (unsigned c = 0; c < 8; ++c)
            verifyRetry((c & 1) != 0, (c & 2) != 0, (c & 4) != 0);
        puts("PASS: cache keys, entry and byte limits, replacement, 8000 concurrent operations, 8 retry paths");
    }
}
