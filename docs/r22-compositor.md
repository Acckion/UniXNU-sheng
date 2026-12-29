# R22 on sheng

R22 uses the R20 production kernel and dual menu. Only the iPadOS NativeMetal
runtime changes. R21Q tried a display capability query. During the recorded
scrolls there were no eligible compressed presents, multi-layer flips or CPU
copies. The two quieter Settings sections averaged 46.09 fps together. The
R20 default-transparency run averaged 46.77 fps with a higher CPU load.
A GPU submission span includes waits and memory traffic. It does not by itself
identify a slow shader.

## Scope

NativeMetal [aligns partial writes to 64 by 32 pixels](https://github.com/UniXNU/NativeMetal/commit/2c77683af35a7757dd4d60176b4c3a377e9b654d)
and [reuses per-command-buffer slots](https://github.com/UniXNU/NativeMetal/commit/3706d81e18c8f2231a36df77ab2efbd7463b0d53).
Its 16-entry list collapses on the next distinct write. R22 packs the four
tile distances in one word for eligible A740 compositor passes. This leaves
room for 64 runs. Only single-color, single-layer, single-sample passes up to
4096 square with no depth, stencil, visibility, GL or resolves qualify.
Other passes keep 16 wide rectangles. A full draw, malformed tile boundary in
compact mode or overflow forces conservative synchronization. An actual
overlap keeps the clean and wait. Only successful draws update history.
Each live encoder has its own slots. The arm64e encoder instance shrinks
from 1112 to 848 bytes. Its reusable slot table grows by up to 264 bytes.

The [Fuxi runtime](https://github.com/Kerfand/NativeMetal/blob/e682eb81b780d8a8592c15d657942c3ba766baa1/objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm)
and [ios-hyper attachment check](https://github.com/melvincarroz/ios-hyper/commit/79d6dc4e85a68831908d8823750d37255e59c8e3)
informed the comparison. The latter works through a different rendering path.
The [three-plane sheng change](https://github.com/UniXNU/UniXNU-sheng/commit/10ff21718285eb188870e6d63751f861203697f8)
is separate from this single-surface experiment.

## Verification

Run `python3 tests/tablet-gpu/fetch_regions.py R20_TREE R22_TREE` with the
staged NativeMetal sources. The host test extracts both encoder decisions,
checks 2,113,536 interval probes and 1,075,200 draw decisions, then feeds the
A740 emitter. Of 32 synthetic replays, 12 disjoint sequences with 17, 32 or
64 regions emitted 48 waits instead of 60 and 24 color cleans instead of 36.
The other 20 kept the same counts. These are packet counts. Only an on-device
trace can establish actual exposure or a frame-time change.

Run `python3 -m unittest discover -s tests/dual`. The candidate verifier
requires the R20 boot image, payload and receipt via `--reference-r20`.
The menu, Android path, kernel, source identity and 65 unchanged add-on
entries are checked independently of the Metal executable and its metadata.

On a paired tablet, collect the normal performance counters and the numeric
`nmv2-sheng-region-v1` records from the compositor. Within one process,
`ext` counts transitions to 17 runs. `disjoint` counts the first non-overlapping
fetch after that point, `later` a subsequent barrier in that interval and
`full` overflow at 65. These counters can straddle samples. Do not subtract
them to infer exact savings. If there is no coverage, report the negative
result. Repeat identical home and Settings scrolls after idle at the same
brightness. Compare long frames as well as rate, ensure no visible artifacts,
check wake and re-open the desktop. Revert to the complete R20 runtime on
regression. See the [device comparison](r22-on-device.md).
