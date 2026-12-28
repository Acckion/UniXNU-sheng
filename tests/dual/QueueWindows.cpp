// SPDX-License-Identifier: BSD-2-Clause-Patent
// The pinned transport fixture supplies the simulated controller and DMA region.
#include "tests/model.inc"

static uint64_t gStoreRegionFirst, gStoreRegionBlocks;
static volatile uint64_t native_ufs_store_wr_ops, native_ufs_store_wr_ticks;
static unsigned mode = 2;
static unsigned storeMode() { return mode; }
static void storeAccount(volatile uint64_t *, volatile uint64_t *, uint64_t, char, uint32_t) {}
#include "store.inc"

static constexpr uint64_t first = ShengDual::storeFirst, blocks = ShengDual::storeBlocks;
static constexpr uint64_t logStart = ShengDual::end - ShengDual::logBlocks;
static constexpr unsigned pool = (1U << (kRegionSlots - 1)) - 1;
static_assert(kReadPipe == 8 && kWritePipe == 8 && kRegionSlots > 8, "queue geometry");
static std::array<std::array<uint8_t, 4096>, 8> data;
static std::array<NativeUfsStoreWriteRun, 8> runs;
static bool expectedFua;
static unsigned seen;

static uint64_t record(unsigned op, uint64_t addr, uint64_t val, void *bytes)
{
    auto ret = io(op, addr, val, bytes);
    if (op == 1 && addr == 0x58) {
        const uint8_t *cmd = device.data() + ufsSlotUcdOffset(lastSlot);
        assert(cmd[16] == 0x2a && cmd[2] == 0 && cmd[17] == (expectedFua ? 8 : 0));
        const uint64_t pos = loadBe32(cmd + 18);
        assert(pos >= first && pos < first + data.size());
        assert(cmd[23] == 0 && cmd[24] == 1 && written.size() == 4096);
        assert(memcmp(written.data(), data[pos - first].data(), 4096) == 0);
        seen |= 1u << (pos - first);
    }
    return ret;
}

static void begin(Fault f = Fault::None)
{
    reset(f);
    callback = record;
    assert(ufs_test_store_open(first, blocks) && ufs_test_log_open(logStart, ShengDual::logBlocks));
    gStoreRegionFirst = first;
    gStoreRegionBlocks = blocks;
    seen = 0;
    gSlotsPeak = 0;
    mode = 2;
    expectedFua = true;
    native_ufs_writev_enabled = 1;
    for (unsigned i = 0; i < runs.size(); ++i) {
        data[i].fill(uint8_t(i + 1));
        runs[i] = {i, 1, data[i].data()};
    }
}

static void drained()
{
    assert(!gOutstanding && !gSlotsBusy && ufs_test_free_slots() == pool);
}

int main()
{
    for (unsigned enabled : {0u, 1u}) {
        begin();
        native_ufs_writev_enabled = enabled;
        const uint64_t oldWrites = writes;
        auto reject = [&](NativeUfsStoreWriteRun bad) {
            auto trial = runs;
            trial.back() = bad;
            assert(!native_ufs_store_writev(trial.data(), trial.size()));
            assert(!native_ufs_store_writev_cached(trial.data(), trial.size()));
            assert(writes == oldWrites && !seen);
            drained();
        };
        reject({0, 1, data[0].data()});     // overlap
        reject({7, 0, data[0].data()});
        reject({7, 1, nullptr});
        reject({7, kXferMax / 4096 + 1, data[0].data()});
        reject({blocks - 1, 2, data[0].data()});
        reject({logStart - first, 1, data[0].data()});
        reject({UINT64_MAX, 1, data[0].data()});
        assert(!native_ufs_store_writev(nullptr, 1));
        assert(!native_ufs_store_writev(runs.data(), 0));
        assert(!native_ufs_store_writev(runs.data(), 17));
        mode = 1;
        assert(!native_ufs_store_writev(runs.data(), runs.size()));
        mode = 2;
        ++gStoreRegionFirst;
        assert(!native_ufs_store_writev(runs.data(), runs.size()));
        --gStoreRegionFirst;
        UfsWriteRun direct[] = {{first, 1, data[0].data()}, {first + 1, 1, data[1].data()}};
        assert(hostWriteRuns(1, direct, 2) == kIOReturnBadArgument);
        for (auto wrong : {first - 1, first, logStart, ShengDual::end, UINT64_MAX}) {
            direct[1].lba = wrong;
            assert(hostWriteRuns(0, direct, 2) == kIOReturnBadArgument);
        }
        direct[1] = {first + 1, kXferMax / 4096 + 1, data[1].data()};
        assert(hostWriteRuns(0, direct, 2) == kIOReturnBadArgument);
        assert(writes == oldWrites && !seen);
        assert(native_ufs_store_writev(runs.data(), runs.size()) && seen == 0xff);
        assert(gSlotsPeak == (enabled ? 8 : 1));
        drained();
        seen = 0;
        expectedFua = false;
        assert(native_ufs_store_writev_cached(runs.data(), runs.size()) && seen == 0xff);
        drained();
    }
    begin();
    std::vector<unsigned> held;
    while (__builtin_popcount(ufs_test_free_slots()) > 1) held.push_back(ufs_test_slot_take());
    assert(native_ufs_store_writev(runs.data(), runs.size()) && seen == 0xff);
    for (auto s : held) ufs_test_slot_give(s);
    drained();
    for (Fault f : {Fault::Busy, Fault::TaskSetFull}) {
        begin(f);
        busyLeft = 3;
        assert(native_ufs_store_writev(runs.data(), runs.size()) && !busyLeft && seen == 0xff);
        drained();
    }
    begin(Fault::TaskSetFull);
    busyLeft = 1000;
    assert(!native_ufs_store_writev(runs.data(), runs.size()));
    drained();
    begin();
    callback = io;
    std::array<UfsReadRun, 8> reads;
    for (unsigned i = 0; i < reads.size(); ++i) reads[i] = {first + i, 1, data[i].data()};
    assert(ufs_test_read_runs(0, reads.data(), reads.size()) == 0 && gSlotsPeak == 8);
    for (unsigned i = 0; i < reads.size(); ++i)
        for (auto byte : data[i]) assert(byte == 0x7b + i);
    drained();
    puts("PASS: 8 read/write slots, Data-only preflight, FUA, cached writes, retries and slot release");
}
