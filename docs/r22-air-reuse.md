# R22C on sheng

R22C extends [R22](r22-compositor.md). The R20 kernel, EFI firmware, memory
window, thermal policy and Android entry remain unchanged. The boot argument
budget is exactly 1000 bytes. The eight-byte tag for R22C is `dual-c22`.
A complete menu carries 192 MiB. Only use the verified unpadded prefix for
the one-time boot test.

## AIR cache

The implementation follows [Kerfand's NativeMetal LRU](https://github.com/Kerfand/NativeMetal/blob/e682eb81b780d8a8592c15d657942c3ba766baa1/objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm#L772-L846)
and its [lookup and fill points](https://github.com/Kerfand/NativeMetal/blob/e682eb81b780d8a8592c15d657942c3ba766baa1/objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm#L23095-L23217).
Both the source and adaptation are BSD-2-Clause-Patent under [LICENSE](../LICENSE).
Apply it to the reviewed NativeMetal 19d7e705 implementation after the R22
encoder patch. The build checks each patch, header and the final Objective-C++.
The full 32-byte key, compiler revision, target, pack format, debug paths and
clone/free contract come from NativeMetal. The normal single-flight compiler,
source ordering on misses and on-disk namespaces stay intact.

The sheng implementation only runs in iOS A740 compositor processes, the
home screen, Settings and the WebKit GPU process. It requires an existing key.
It skips capture, cache-only requests and disk-cache opt-out. A fixed bucket
array indexes a process-private doubly linked list. Each valid entry owns
IR3 and all seven reflection arrays. Consumers receive independent copies.
NativeMetal's allocation-recovery and memory-pressure callbacks purge the
cache. A generation check stops pending jobs from refilling an old cache.

Each participating process has a 512-entry, 4 MiB accounting limit and a
2 MiB individual charge limit. The charge includes the entry, IR3, reflection
and 256 bytes of slack. Bookkeeping, allocator internals, in-flight copies and
caller-owned results can add memory beyond that budget. A failed cache
allocation falls back to the prior loader path.

## Host replay

Run the following from this board tree with a freshly staged candidate
and the existing 384-entry pack. Keep the pack and the binaries private.

```sh
python3 tests/tablet-gpu/air_reuse.py "$TREE" "$PACK" --sanitize address
python3 tests/tablet-gpu/air_reuse.py "$TREE" "$PACK" --sanitize thread
python3 tests/tablet-gpu/air_reuse.py "$TREE" "$PACK"
python3 -m unittest discover -s tests/dual
```

All 384 shader copies compared equal, with independent array storage.
The host measured 2,575,732 charged bytes. Each sanitizer run included
48,000 concurrent probes, 120 pressure purges, collision chains, entry
and byte limits, clone failure, delayed writes and post-purge readers.
Median time per load over 15 interleaved blocks was 3,238 ns from the warm
pack, 242 ns on a hit and 3,588 ns for a miss with pack load and insertion.
These measurements exclude key calculation, GPU execution and the surrounding
application. A native recompilation miss has a different cost.

## Measurement

Read the [R22 and R22C device comparison](r22-on-device.md) for the
measurement windows, negative findings and manual stop option.

Use a separate file for each capture. The optional stream uses the existing
paired USB connection and limits the device stream to one PID. The host
persists only elapsed receiver times, a category and numeric counters.

```sh
python3 scripts/sheng/sheng_metal_stats.py --process backboardd --seconds 150 --capture "$RUN/backboardd.jsonl"
python3 scripts/sheng/sheng_metal_stats.py --process SpringBoard --seconds 150 --capture "$RUN/spring.jsonl"
python3 scripts/sheng/sheng_perf.py --usb "$RUN/perf.jsonl" --seconds 150 --wait 60
```

Start the commands in separate terminals. Hand off a connected device to one
test at a time. The existing performance tool can also analyze saved numeric
captures. For displaced logs, `--recover-r22` and `--recover-r22c` require
separate slot tags and overlapping USB anchors.

A single AIR sample gives cumulative totals for that process. Two ordered
samples are needed for an interval rate. A missing log is inconclusive.
Do not infer a per-frame cache hit count from asynchronous log receipt.
The latch analysis partitions an interval at validation and flip, clips
work overlapping the previous frame and keeps unknown durations. The fence
wait is part of the queue. Time before validation includes app pacing and
any work before the request. The stock Jobs list, signed resources and
hashes of the prior controls remain part of the release verification.
