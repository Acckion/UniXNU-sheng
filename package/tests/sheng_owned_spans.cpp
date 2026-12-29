// SPDX-License-Identifier: MIT
#include "XnuMemoryFixture.h"
#include "NativeAdrenoMemory.h"
#include <cassert>
#include <cstdio>
extern "C" uint32_t sheng_bo_spans[2];
extern "C" uint64_t sheng_bo_saved_bytes;
IOReturn NativeAdrenoQueryCpuPages(NativeAdrenoCpuState *out) { *out = {}; return kIOReturnSuccess; }
// Kernel-mapped allocations here use the owned mapping, never a physical
// cleanup or a change of memory attributes. The system fixture covers those.
IOReturn NativeAdrenoMaintainPhysicalPages(uint64_t, size_t, NativeAdrenoCacheOperation) { std::abort(); }
IOReturn NativeAdrenoSetPagesCacheMode(const NativeAdrenoPhysicalSpan *, size_t, bool) { std::abort(); }
IOReturn NativeAdrenoReassertWriteCombined(const NativeAdrenoPhysicalSpan *, size_t, uint32_t *) { std::abort(); }
static size_t maintained;
IOReturn NativeAdrenoMaintainOwnedPages(void *, size_t bytes, NativeAdrenoCacheOperation) {
    maintained += bytes;
    return kIOReturnSuccess;
}
int main() {
    static_assert(sizeof(NativeAdrenoPhysicalSpan) == 24);
    for (size_t cpu : {4096u, 16384u}) {
        for (auto mode : {Scattered, Contiguous}) {
            for (size_t bytes : {4096u, 12288u, 16384u, 20480u, 4u << 20}) {
                fixture = MemoryFixture{};
                fixture.mode = mode;
                fixture.cpu_page_bytes = cpu;
                maintained = 0;
                const size_t backing = (bytes + cpu - 1) & ~(cpu - 1);
                const bool tail = bytes != backing;
                const size_t expected = (mode == Scattered ? backing / cpu : 1);
                const auto calls = sheng_bo_spans[tail];
                const auto saved = sheng_bo_saved_bytes;
                NativeAdrenoMemory bo;
                assert(bo.allocate(bytes, 40, false, bytes, backing) == kIOReturnSuccess);
                assert(bo.backingSpanCount() == expected && bo.spanCount() == expected);
                assert((bo.spans() != bo.backingSpans()) == tail);
                const auto &last = bo.spans()[expected - 1];
                const auto &whole = bo.backingSpans()[expected - 1];
                assert(last.offset + last.bytes == bytes && whole.offset + whole.bytes == backing);
                assert(maintained == backing && fixture.segment_calls == backing / 4096);
                assert(fixture.metadata.size() == (tail ? 2u : 1u));
                assert(sheng_bo_spans[tail] == calls + 1);
                const auto oldBytes = (backing / 4096) * 2 * sizeof(NativeAdrenoPhysicalSpan);
                const auto tableBytes = (backing / cpu) * (tail ? 2 : 1) * sizeof(NativeAdrenoPhysicalSpan);
                assert(sheng_bo_saved_bytes - saved == oldBytes - tableBytes);
                assert(bo.release() == kIOReturnSuccess && fixture.metadata.empty() && fixture.live.empty());
            }
        }
    }
    for (auto mode : {ZeroPhysical, UnalignedPhysical, ShortSegment, HighPhysical, Paired}) {
        fixture = MemoryFixture{};
        fixture.cpu_page_bytes = 16384;
        fixture.mode = mode;
        NativeAdrenoMemory bo;
        assert(bo.allocate(4096, 40, false, 4096, 16384) == kIOReturnUnsupported);
        assert(fixture.metadata.empty() && fixture.live.empty());
    }
    std::puts("PASS: sheng owned tables, 20 allocation profiles, 5 backing refusals, every 4 KiB checked");
}
