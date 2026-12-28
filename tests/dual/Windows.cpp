// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "tests/RootCommandsBridge.cpp"

static uint64_t unexpectedIO(unsigned, uint64_t, uint64_t, void *)
{
    assert(false && "out-of-policy command reached the transport");
    return 0;
}

int main()
{
    constexpr uint64_t data = 201120839, dataCount = 56362681;
    constexpr uint64_t log = 257671936, logCount = 73728;
    static_assert(ShengDual::first == 190636800 && ShengDual::end == 257745664, "split");
    static_assert(data + dataCount + 262144 == log + logCount, "reserve");
    static_assert(ShengDual::storeBlocks == dataCount, "Data extent");
    uint8_t sector[4096] = {};
    for (unsigned order = 0; order < 2; ++order) {
        ufs_test_reset(unexpectedIO, 0x40000000);
        assert(!hostInWindow(data, 1) && !hostInWindow(log, 1));
        const uint64_t outside[] = {0, 1, 3094592, 190636799, 190636800, data - 1,
                                    data + dataCount, log - 1, log + logCount, UINT64_MAX};
        for (auto pos : outside) {
            assert(!ufs_test_store_open(pos, dataCount));
            assert(!ufs_test_log_open(pos, logCount));
        }
        for (uint64_t delta = 1; delta <= 4; ++delta) {
            assert(!ufs_test_store_open(data + delta, dataCount));
            assert(!ufs_test_store_open(data, dataCount - delta));
            assert(!ufs_test_store_open(data, dataCount + delta));
            assert(!ufs_test_log_open(log + delta, logCount));
            assert(!ufs_test_log_open(log, logCount - delta));
            assert(!ufs_test_log_open(log, logCount + delta));
        }
        if (order) assert(ufs_test_store_open(data, dataCount));
        assert(ufs_test_log_open(log, logCount));
        if (!order) assert(ufs_test_store_open(data, dataCount));
        assert(!ufs_test_store_open(data, dataCount) && !ufs_test_log_open(log, logCount));
        for (auto pos : outside) {
            assert(!hostInWindow(pos, 1));
            assert(ufs_test_write(0, pos, 1, sector) == kIOReturnBadArgument);
        }
        assert(hostInWindow(data, dataCount) && hostInWindow(log, logCount));
        assert(hostInWindow(data + dataCount - 1, 1) && hostInWindow(log + logCount - 1, 1));
        assert(!hostInWindow(data + dataCount - 1, 2) && !hostInWindow(log + logCount - 1, 2));
        assert(ufs_test_write(0, data + dataCount - 1, 2, sector) == kIOReturnBadArgument);
        assert(ufs_test_write(0, log + logCount - 1, 2, sector) == kIOReturnBadArgument);
        assert(ufs_test_write(1, data, 1, sector) == kIOReturnBadArgument);
        assert(ufs_test_write(0, log, 0, sector) == kIOReturnBadArgument);
    }
    puts("PASS: both opening orders, exact Data/log windows, wrong LUN and boundary-crossing writes");
}
