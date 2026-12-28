// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

// The verified 1 TB sheng layout, in 4 KiB LUN 0 blocks. End is exclusive.
// The GUID varies per installation and must be unique in the primary GPT.
namespace ShengDual {
constexpr uint64_t first = 190636800ULL;
constexpr uint64_t end = 257745664ULL;
constexpr uint64_t blocksPerGiB = 262144ULL;
constexpr uint64_t reserve = blocksPerGiB;
constexpr uint64_t logBlocks = 8192ULL + 65536ULL; // 32 MiB ring, 256 MiB export
constexpr uint64_t storeBlocks = 215ULL * blocksPerGiB + 1721ULL; // Data plus map
constexpr uint64_t storeFirst = end - reserve - storeBlocks;
static_assert(end - first == 256ULL * blocksPerGiB, "unexpected root span");
static_assert(storeFirst > first && logBlocks <= reserve && end <= 0xffffffffULL,
              "invalid persistent windows");

constexpr bool matches(uint64_t start, uint64_t last)
{
    return start == first && last == end - 1;
}

constexpr bool canOpenStore(uint64_t start, uint64_t blocks)
{
    return start == storeFirst && blocks == storeBlocks;
}

constexpr bool canOpenLog(uint64_t start, uint64_t blocks)
{
    return start == end - logBlocks && blocks == logBlocks;
}
} // namespace ShengDual
