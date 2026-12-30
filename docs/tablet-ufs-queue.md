# Experimental UFS queue on sheng

**The R1 boot image does not select this experiment.** The two upstream changes in the [Xiaomi 13 update](https://github.com/Kerfand/UniXNU-fuxi/commit/1db980a45803c54760f8025ae3180f9816639a1a) refer to separate repositories. The phone tree still selects ShengUfs d9cdb02. The tablet uses the same UFS revision with its existing darwin partition checks. Keep the release driver and the rollback image together for the first device check.

| Code | Exact input | Source and license |
| --- | --- | --- |
| [ShengUfs.patch](../patches/tablet-ufs/ShengUfs.patch) | [d9cdb02 to aa9a346](https://github.com/UniXNU/ShengUfs/pull/27/files) | [Contributor commit](https://github.com/UniXNU/ShengUfs/commit/aa9a346980490afc33a630085e7298976e8ac2cb), [repository license](../patches/tablet-ufs/ShengUfs.LICENSE) and original file notices |
| [RamBlock.patch](../patches/tablet-ufs/RamBlock.patch) | [847e720 to 2da237f](https://github.com/UniXNU/RamBlock/pull/10/files) | [Contributor commit](https://github.com/UniXNU/RamBlock/commit/2da237fbcd6aa97ae15812347a098498ec7fe26b), [repository license](../patches/tablet-ufs/RamBlock.LICENSE) |
| [Dual guard](../patches/tablet-ufs/dual-guard.patch) | After the R1 window checks and both patches | Tablet bounds, sorted Data runs, complete preflight and error handling. Retain both upstream notices. |

The first two patch files preserve the upstream diffs. The trial stages them over immutable copies of the selected drivers and applies the tablet guard last. No network, firmware, device connection, writable disk image or change to the build tree is required.

## Why test separately

The original four test programs passed. A separate simulated WRITE(10) batch with a valid first block and an oversized second run returned an argument error after the controller fixture had received the first payload. A second fixture accepted overlapping runs. The normal DirectDisk producer emits disjoint, bounded runs. These are defensive checks on internal callers. No data loss on hardware was observed or inferred.

The tablet guard checks the store identity, limits, ordering and all segments before the first command. The serial fallback uses the same checks. A write vector never targets the diagnostic log. All issued slots are awaited before retry. A permanent failure stops subsequent groups. The overlay checks the last page before issuing a vector. A valid in-flight write is still subject to media errors. The bitmap protocol cannot make overwrites of already published pages into atomic transactions.

## Reproduce the host tests

Use a resolved R1 tree with the original clean driver checkouts and Git, Python 3.12+ and a C++17 compiler with sanitizers. In the device repository run

```sh
python3 -B scripts/checks/check-tablet-ufs-queue.py --tree "$T" --tsan
```

- Six executables ran with AddressSanitizer and UndefinedBehaviorSanitizer. The concurrency test ran a second time with ThreadSanitizer. The register model covers eight simultaneous one-page commands, slot pressure, FUA, cached writes, retry, release, invalid batches and the two independent windows. Its DMA model has no zero-copy path.
- The separate [overlay model](../tests/dual/QueueOverlay.cpp) exercises eight 256 KiB stages per 2 MiB vector, failure at every stage of a new-page vector, short copies, durable bitmap order and reopen. Hardware scatter-gather timing and throughput remain unmeasured. The upstream crash simulation is a different fixture.
- A separate local cross-build reused the XNU compile records for NativeUfs and NativeRamBlock with scratch input and output paths. Both arm64e objects compiled. Both vector exports matched the two imports. The 12 existing UFS conversion warnings did not increase. A separate Clang frame check found the same 4,272-byte attachStore frame in both RamBlock objects. The new storeWritev and hostWriteRuns frames were 480 and 752 bytes. Individual frames do not establish worst-case kernel stack usage.

No tablet bandwidth, boot, power, flush-after-power-loss or durability result follows from these tests. A future integration would need a separate prelink and test candidate, actual DMA evidence, staged persistence tests on expendable data and explicit permission before device use.
