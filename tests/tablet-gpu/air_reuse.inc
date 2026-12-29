// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compiled by air_reuse.py against NativeMetal's real cache loader and cloner.
static void check_copy(const NmAirCompiledShader &src, const NmAirCompiledShader &copy) {
    assert(compare_shaders_exact(src, copy, "R22C"));
    assert(src.ir3_bytes != copy.ir3_bytes);
    const auto &a = src.reflection, &b = copy.reflection;
    auto separate = [](auto *p, auto *q, size_t n) {
        assert(!n || (p && q && p != q && !std::memcmp(p, q, sizeof(*p) * n)));
    };
    separate(a.bindings, b.bindings, a.binding_count);
    separate(a.inputs, b.inputs, a.input_count);
    separate(a.outputs, b.outputs, a.output_count);
    separate(a.func_constants, b.func_constants, a.func_constant_count);
    separate(a.ubo_ranges, b.ubo_ranges, a.ubo_range_count);
    separate(a.inline_samplers, b.inline_samplers, a.inline_sampler_count);
    separate(a.imm_words, b.imm_words, a.imm_word_count);
}

static void check_limits() {
    ShengAirCache cache;
    uint8_t byte = 0x5a;
    NmAirCompiledShader value{}, result{};
    value.ir3_bytes = &byte;
    value.ir3_byte_count = 1;
    uint64_t epoch = 0;
    auto key = [](uint32_t i) {
        // Exercise a single hash chain with full keys differing only at the end.
        NmAirCacheKey k{};
        std::memcpy(k.bytes + 28, &i, 4);
        return k;
    };
    for (unsigned i = 0; i < 512; ++i) {
        assert(!cache.lookup(key(i), &result, epoch));
        assert(cache.store(key(i), value, epoch));
    }
    assert(cache.lookup(key(0), &result, epoch));
    *result.ir3_bytes ^= 0xff;
    nm_air_shader_free(&result);
    assert(!cache.store(key(0), value, epoch));
    assert(cache.store(key(512), value, epoch));
    assert(!cache.lookup(key(1), &result, epoch));
    assert(cache.lookup(key(0), &result, epoch));
    assert(cache.stats().entries == 512 && cache.stats().evicted == 1);
    cache.purge();
    assert(cache.stats().entries == 0 && cache.stats().bytes == 0);
    assert(*result.ir3_bytes == byte);
    nm_air_shader_free(&result);
    assert(!cache.store(key(513), value, epoch));
    assert(!cache.lookup(key(513), &result, epoch));
    assert(cache.store(key(513), value, epoch));
#ifdef SHENG_TEST_OOM
    failClone = true;
    assert(!cache.lookup(key(513), &result, epoch));
    assert(!cache.store(key(511), value, epoch));
    failClone = false;
    assert(cache.stats().entries == 1);
#endif
    auto invalid = value;
    invalid.ir3_byte_count = ShengAirCache::kMaxItem + 1;
    assert(!cache.store(key(520), invalid, epoch));
    invalid = value;
    invalid.reflection.input_count = 1;
    assert(!cache.store(key(520), invalid, epoch));
    invalid = value;
    invalid.disasm_bytes = 1;
    assert(!cache.store(key(520), invalid, epoch));
    invalid = value;
    uint32_t imm = 0;
    invalid.reflection.imm_words = &imm;
    invalid.reflection.imm_word_count = 0xffffffffu;
    assert(!cache.store(key(520), invalid, epoch));
    std::vector<uint32_t> payload(1u << 18, 1234);
    value.reflection.imm_words = payload.data();
    value.reflection.imm_word_count = (uint32_t)payload.size();
    for (unsigned i = 0; i < 11; ++i) {
        assert(cache.store(key(i), value, epoch));
        assert(cache.stats().bytes <= ShengAirCache::kMaxBytes);
    }
    assert(cache.stats().entries == 3 && cache.stats().bytes > 3 * 1024 * 1024);
    assert(!cache.lookup(key(7), &result, epoch));
    assert(cache.lookup(key(8), &result, epoch));
    cache.purge();
    assert(result.reflection.imm_words != payload.data());
    assert(result.reflection.imm_words[payload.size()-1] == 1234);
    nm_air_shader_free(&result);
}

static void pressure_test(const std::vector<NmAirCacheKey> &keys,
                          const std::vector<NmAirCompiledShader> &values) {
    ShengAirCache cache;
    std::atomic<unsigned> ready{0}, finished{0}, rounds{0};
    std::vector<std::thread> threads;
    for (unsigned i = 0; i < 4; ++i) threads.emplace_back([&, i] {
        ++ready;
        while (ready.load() != 5) std::this_thread::yield();
        for (unsigned n = 0; n < 12000; ++n) {
            const size_t j = (i * 13 + n * 37) % keys.size();
            NmAirCompiledShader s{};
            uint64_t ticket = 0;
            if (cache.lookup(keys[j], &s, ticket)) check_copy(values[j], s);
            else cache.store(keys[j], values[j], ticket);
            nm_air_shader_free(&s);
            if (n % 100 == 0) ++rounds;
        }
        ++finished;
    });
    ++ready;
    for (unsigned r = 1; r <= 120; ++r) {
        while (rounds.load() < 4 * r && finished.load() != 4) std::this_thread::yield();
        cache.purge();
    }
    for (auto &t : threads) t.join();
    const auto stats = cache.stats();
    assert(stats.hits + stats.misses == 48000 && stats.purges == 120);
    assert(stats.entries <= ShengAirCache::kMaxEntries && stats.bytes <= ShengAirCache::kMaxBytes);
    cache.purge();
    assert(cache.stats().bytes == 0 && cache.stats().entries == 0);
    std::printf("concurrent %llu %llu %llu\n", (unsigned long long)stats.hits,
        (unsigned long long)stats.misses, (unsigned long long)stats.purges);
}

int main(int argc, char **argv) {
    assert(argc == 3);
    const int repeats = std::atoi(argv[2]);
    std::ifstream in(argv[1], std::ios::binary);
    char magic[8];
    uint32_t n = 0, flags = 0;
    in.read(magic, 8);
    in.read((char*)&n, 4);
    in.read((char*)&flags, 4);
    assert(!std::memcmp(magic, "NMAIRPK1", 8) && n == 384 && flags == 0);
    std::vector<NmAirCacheKey> keys(n);
    std::vector<NmAirCompiledShader> values(n);
    ShengAirCache cache;
    uint64_t raw = 0;
    auto load = [&](const auto &k, NmAirCompiledShader &s) {
        return nm_air_cache_load_pack_ex(argv[1], NM_AIR_CHIP_ADRENO_740, &k, 1, &s)
               == NM_AIR_CACHE_HIT;
    };
    for (size_t j = 0; j < n; ++j) {
        auto &key = keys[j];
        in.read((char*)key.bytes, 32);
        in.seekg(16, std::ios_base::cur);
        for (unsigned i = 0; i < 32; ++i)
            std::snprintf(key.hex + 2*i, 3, "%02x", unsigned(key.bytes[i]));
        auto &s = values[j];
        assert(load(key, s));
        uint64_t ticket;
        NmAirCompiledShader result{};
        assert(!cache.lookup(key, &result, ticket) && cache.store(key, s, ticket));
        assert(cache.lookup(key, &result, ticket));
        check_copy(s, result);
        raw += s.ir3_byte_count;
        nm_air_shader_free(&result);
    }
    const auto stats = cache.stats();
    assert(stats.entries == n && stats.evicted == 0 && stats.bytes <= ShengAirCache::kMaxBytes);
    std::printf("seed %u %llu %zu\n", n, (unsigned long long)raw, stats.bytes);
    // The pack is already hot. Alternate order. Price the first fill separately.
    for (int pass = 0; pass < repeats; ++pass) {
        for (int mode = 0; mode < 3; ++mode) {
            const int method = (pass + mode) % 3;
            const int iterations = method == 2 ? 1 : 8;
            if (method == 2) cache.purge();
            uint64_t bytes = 0;
            auto start = std::chrono::steady_clock::now();
            for (int q = 0; q < iterations; ++q) for (const auto &k : keys) {
                NmAirCompiledShader s{};
                uint64_t epoch = 0;
                if (method == 0) assert(load(k, s));
                if (method == 1) assert(cache.lookup(k, &s, epoch));
                if (method == 2) {
                    assert(!cache.lookup(k, &s, epoch) && load(k, s));
                    assert(cache.store(k, s, epoch));
                }
                bytes += s.ir3_byte_count;
                nm_air_shader_free(&s);
            }
            auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::steady_clock::now()-start).count();
            assert(bytes == raw * iterations);
            std::printf("time %d %lld\n", method, (long long)ns/(n*iterations));
        }
    }
    cache.purge();
    check_limits();
    pressure_test(keys, values);
    for (auto &v : values) nm_air_shader_free(&v);
    std::puts("ok");
}
