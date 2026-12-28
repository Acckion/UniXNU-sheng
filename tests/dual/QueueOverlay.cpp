// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the real tablet stage size, including every interrupted vector position.
#define main upstream_direct_main
#include "Test/direct.cpp"
#undef main
#include <algorithm>

constexpr unsigned stages = 8, pagesPerStage = 64, pageCount = stages * pagesPerStage;
constexpr uint64_t span = pageCount * kBlock;

struct Model : VMedium {
    bool cached = false;
    std::vector<uint8_t> durable;
    unsigned syncs = 0, failSync = ~0u;
    Model() : VMedium(windowBlocks(pageCount)), durable(blocks) {}
    bool write(uint64_t pos, uint32_t n, const void *src) {
        bool ok = Medium::write(pos, n, src);
        if (ok && !cached) durable = blocks;
        return ok;
    }
    bool sync() {
        if (++syncs == failSync) return false;
        durable = blocks;
        return true;
    }
    // Use the same write counter and fault position for status pages and data.
    bool writev(const DirectWriteRun *batch, unsigned n) {
        assert(n > 0 && n <= stages);
        ++writevCalls;
        writevRuns += n;
        for (unsigned i = 0; i < n; ++i) {
            assert(batch[i].count && batch[i].count <= pagesPerStage);
            assert(batch[i].block == pageBlock(pageCount, i * pagesPerStage));
            if (!write(batch[i].block, batch[i].count, batch[i].src)) return false;
        }
        return true;
    }
};

struct Trial {
    uint8_t hash[32] = {9}, bits[kBlock] = {}, dirty[1] = {};
    std::vector<uint8_t *> empty = std::vector<uint8_t *>(pageCount);
    RamSparseDisk seed = {};
    Model medium;
    Overlay ov;
    std::vector<uint8_t> pages = std::vector<uint8_t>(span);
    std::vector<uint8_t> stage = std::vector<uint8_t>(span);
    uint8_t *extra[stages - 1] = {};
    bool error = false;
    explicit Trial(bool cached) {
        seed.bytes = span;
        seed.pages = empty.data();
        for (uint64_t i = 0; i < span; ++i) pages[i] = (uint8_t)(1 + (i / kBlock + 31 * i) % 253);
        for (unsigned j = 0; j < stages - 1; ++j) extra[j] = stage.data() + (j + 1) * pagesPerStage * kBlock;
        medium.cached = cached;
        if (cached) ov.dirty = dirty;
        assert(ov.open(medium, pageCount, hash, false, bits, true) == Open::Fresh);
        medium.syncs = 0;
        medium.writes = 0;
    }
    uint64_t write(uint64_t limit = span) {
        Buffer input{pages, limit};
        return directDiskIO(seed, ov, medium, stage.data(), pagesPerStage, extra, stages - 1,
                            true, 0, span, input, &error);
    }
    void restart(uint64_t expected) {
        medium.blocks = medium.durable; // discard all volatile writes
        uint8_t map[kBlock] = {};
        Overlay boot;
        assert(boot.open(medium, pageCount, hash, true, map) == Open::Resumed);
        assert(boot.present == expected);
        std::vector<uint8_t> result(span, 0xdd);
        Buffer output{result};
        assert(directDiskIO(seed, boot, medium, stage.data(), pagesPerStage, extra, stages - 1,
                            false, 0, span, output, &error) == span && !error);
        assert(std::equal(result.begin(), result.begin() + expected * kBlock, pages.begin()));
        assert(std::all_of(result.begin() + expected * kBlock, result.end(), [](auto c){ return !c; }));
        if (expected == pageCount) assert(medium.readvCalls == 1 && medium.readvRuns == stages);
    }
};

int main()
{
    static_assert(span == 2 * 1024 * 1024 && kDirectMaxExtra + 1 == stages, "queue dimensions");
    for (bool cached : {false, true}) {
        {
            Trial t(cached);
            assert(t.write() == span && !t.error);
            assert(t.medium.writevCalls == 1 && t.medium.writevRuns == stages);
            assert(t.ov.flush(t.medium));
            t.restart(pageCount);
        }
        for (unsigned fail = 0; fail < stages; ++fail) {
            Trial t(cached);
            t.medium.failWriteAt = fail;
            assert(t.write() == 0 && t.error && !t.ov.present);
            t.restart(0);
        }
        for (unsigned filled = 0; filled < stages; ++filled) {
            Trial t(cached);
            uint64_t n = filled * pagesPerStage;
            assert(t.write(n * kBlock + 111) == n * kBlock && !t.error);
            assert(t.ov.flush(t.medium));
            t.restart(n);
        }
        {
            Trial t(cached);
            --t.ov.pages;
            assert(t.write() == 0 && !t.medium.writes);
            ++t.ov.pages;
            t.ov.readOnly = true;
            assert(t.write() == 0 && !t.medium.writes);
        }
        {
            Trial t(cached);
            t.medium.failWriteAt = stages; // bitmap is the ninth write
            if (cached) {
                assert(t.write() == span && !t.error);
                assert(!t.ov.flush(t.medium));
            } else {
                assert(t.write() == 0 && t.error);
            }
            t.restart(0);
        }
    }
    for (unsigned cut = 0; cut <= 2; ++cut) {
        Trial t(true);
        assert(t.write() == span && !t.error);
        if (cut) {
            t.medium.failSync = cut;
            assert(!t.ov.flush(t.medium));
        }
        t.restart(0);
    }
    puts("PASS: 2 MiB vectors, both cache policies, interrupted new pages, bitmap and flush failures, short copies, reopen");
}
