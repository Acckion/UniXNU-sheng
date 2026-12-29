// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026, UniXNU contributors. All rights reserved.
// Adapted from Kerfand/NativeMetal e682eb81b780d8a8592c15d657942c3ba766baa1,
// objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm, NMV2AirMemCache.
// See LICENSE for the terms and disclaimer.
#pragma once

#include <array>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <new>

// One process, one A740. NativeMetal builds the key before lookup. Every
// consumer owns its own IR3 and reflection data. A fixed bucket array and
// nothrow entries keep insertion optional even without C++ exceptions.
class ShengAirCache {
public:
    static constexpr size_t kMaxEntries = 512;
    static constexpr size_t kMaxBytes = 4u << 20;
    static constexpr size_t kMaxItem = 2u << 20;
    struct Stats {
        uint64_t hits = 0, misses = 0, stores = 0, evicted = 0, purges = 0;
        size_t entries = 0, bytes = 0;
    };

private:
    using Key = std::array<uint8_t, 32>;
    struct Entry {
        Key key;
        NmAirCompiledShader shader{};
        size_t bytes;
        Entry *newer = nullptr, *older = nullptr, *chain = nullptr;
        ~Entry() { nm_air_shader_free(&shader); }
    };
    static_assert(sizeof(Key) == sizeof(NmAirCacheKey::bytes));
    std::mutex mu;
    std::array<Entry *, kMaxEntries> buckets{};
    Entry *newest = nullptr, *oldest = nullptr;
    Stats counters{};

    static Key keyOf(const NmAirCacheKey &key) {
        Key k;
        std::memcpy(k.data(), key.bytes, k.size());
        return k;
    }
    Entry *&bucket(const Key &key) {
        uint16_t h;
        std::memcpy(&h, key.data(), sizeof(h));
        return buckets[h % buckets.size()];
    }
    Entry *find(const Key &key) {
        for (auto *e = bucket(key); e; e = e->chain)
            if (e->key == key) return e;
        return nullptr;
    }
    void unlinkAge(Entry *e) {
        if (e->newer) e->newer->older = e->older;
        else newest = e->older;
        if (e->older) e->older->newer = e->newer;
        else oldest = e->newer;
    }
    void promote(Entry *e) {
        e->newer = nullptr;
        e->older = newest;
        if (newest) newest->newer = e;
        else oldest = e;
        newest = e;
    }
    void evictOldest() {
        auto *e = oldest;
        Entry **p = &bucket(e->key);
        while (*p != e) p = &(*p)->chain;
        *p = e->chain;
        unlinkAge(e);
        counters.entries--;
        counters.bytes -= e->bytes;
        counters.evicted++;
        delete e;
    }

    // Bound the entry, copies of all variable fields and allocation slack.
    // The static buckets, allocator internals and consumer copies are separate.
    static size_t charge(const NmAirCompiledShader &s) {
        if (!s.ir3_bytes || !s.ir3_byte_count || s.ir3_byte_count > kMaxItem ||
            s.disasm_utf8 || s.nir_utf8 || s.error_detail_utf8 ||
            s.disasm_bytes || s.nir_bytes) return 0;
        size_t bytes = sizeof(Entry) + 256u + s.ir3_byte_count;
        auto add = [&](const auto *ptr, size_t count) {
            if ((count && !ptr) || count > (kMaxBytes - bytes) / sizeof(*ptr)) return false;
            bytes += count * sizeof(*ptr);
            return true;
        };
        const auto &r = s.reflection;
        if (!add(r.bindings, r.binding_count) || !add(r.inputs, r.input_count) ||
            !add(r.outputs, r.output_count) || !add(r.func_constants, r.func_constant_count) ||
            !add(r.ubo_ranges, r.ubo_range_count) ||
            !add(r.inline_samplers, r.inline_sampler_count) ||
            !add(r.imm_words, r.imm_word_count)) return 0;
        return bytes <= kMaxItem ? bytes : 0;
    }

public:
    ~ShengAirCache() { purge(); }
    Stats stats() {
        std::lock_guard<std::mutex> guard(mu);
        return counters;
    }
    // A miss records the current generation. A callback can invalidate
    // pending compiles without holding a lock across I/O or compilation.
    bool lookup(const NmAirCacheKey &key, NmAirCompiledShader *out, uint64_t &generation) {
        const Key k = keyOf(key);
        std::lock_guard<std::mutex> guard(mu);
        generation = counters.purges;
        Entry *e = find(k);
        if (!e || !out || nm_air_shader_clone(&e->shader, out) != NM_AIR_OK) {
            counters.misses++;
            return false;
        }
        if (e != newest) {
            unlinkAge(e);
            promote(e);
        }
        counters.hits++;
        return true;
    }
    bool store(const NmAirCacheKey &key, const NmAirCompiledShader &src, uint64_t generation) {
        const size_t bytes = charge(src);
        if (!bytes) return false;
        const Key k = keyOf(key);
        std::lock_guard<std::mutex> guard(mu);
        if (generation != counters.purges || find(k)) return false;
        auto *e = new (std::nothrow) Entry{};
        if (!e) return false;
        if (nm_air_shader_clone(&src, &e->shader) != NM_AIR_OK) {
            delete e;
            return false;
        }
        e->key = k;
        e->bytes = bytes;
        while (counters.entries >= kMaxEntries || counters.bytes + bytes > kMaxBytes)
            evictOldest();
        e->chain = bucket(k);
        bucket(k) = e;
        promote(e);
        counters.entries++;
        counters.bytes += bytes;
        counters.stores++;
        return true;
    }
    void purge() {
        Entry *e;
        {
            std::lock_guard<std::mutex> guard(mu);
            e = newest;
            newest = oldest = nullptr;
            buckets.fill(nullptr);
            counters.purges++;
            counters.entries = counters.bytes = 0;
        }
        while (e) {
            Entry *next = e->older;
            delete e;
            e = next;
        }
    }
};
