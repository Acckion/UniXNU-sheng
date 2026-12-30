# sheng GPU policy for iPadOS 27

The 24A446 tablet build uses NativeAdrenoMetalV2 and Adreno740. Keep the
16 KiB page size, tablet display geometry and brightness controller. The
120 Hz display setting describes the requested cadence. Measure rendered
frames on the tablet separately.

## Source and scope

| Input | Tablet build | Reference |
| --- | --- | --- |
| Device policy | [GpuPowerProbe.cpp](../package/GpuPowerProbe.cpp) and [GpuDcvsPolicy.h](../package/GpuDcvsPolicy.h) | [fuxi change acf4c3e](https://github.com/UniXNU/UniXNU-fuxi/commit/acf4c3e720e02620731ba69e2561348d01b10478), also in [Kerfand's 5449614](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/GpuDcvsPolicy.h) |
| NativeMetal core gitlink | [6e484f52](https://github.com/UniXNU/NativeMetal/tree/6e484f522ef620d1fa93a58a32f3f27ea054b43e) | [Three commits beyond fuxi's 13fdbead](https://github.com/UniXNU/NativeMetal/compare/13fdbead63070f54d7f0a95dfbbac80874fc1c81...6e484f522ef620d1fa93a58a32f3f27ea054b43e) |
| Adreno740 | [9bf91609](https://github.com/UniXNU/Adreno740/tree/9bf9160945029173f2c64a688f8caed8d74927c5) | [Six commits beyond fuxi's f24b2ab3](https://github.com/UniXNU/Adreno740/compare/f24b2ab38acba6ba0bfbde88f94f1d4bed8ffd31...9bf9160945029173f2c64a688f8caed8d74927c5) |

The [companion pins](../configs/companion-pins.toml) and the two gitlinks
in [UniXNU e839161](https://github.com/UniXNU/UniXNU/tree/e839161d2405ef2fcb4bea26ba72e6203aabc1bf/drivers)
select the tablet drivers. Keep the pair together for
[NativeMetal #140](https://github.com/UniXNU/NativeMetal/pull/140) and
[Adreno740 #48](https://github.com/UniXNU/Adreno740/pull/48).
The [fuxi workflow](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/.github/workflows/package.yml#L88-L110)
also accepts a manual revision. Its defaults describe a reproducible source
comparison only.

The rolling sample helper comes verbatim from fuxi. A poll of at least
50 ms replaces the earlier samples. The first fast poll after a slow poll
starts a new window. Resume also clears this window. This prevents idle
samples from diluting a burst. The tablet keeps its wake policy, clock
table and downshift history. R1 limits the input boost to 100 ms and keeps thermal protection.

Only the sheng iOS target with a 27.x deployment version selects this path.
Clang preprocessing checks both 27.0 and 27.3, and checks the original
path on iOS 17, 26, 28 and macOS 27.3. These are source selection checks.
They do not establish boot compatibility on other systems.

## Offline verification

Run in this device checkout with Python 3.11 or newer, Git and Clang with
ASan and UBSan. Set `U` to the pinned UniXNU checkout with both driver
submodules populated. Set `Y` to Kerfand fuxi at `58bfdad`. The GPU check also accepts the earlier `6f0cb0d` fixture.
Use the generated tree for the selected device. Omit `--fuxi` or `--tree`
when those inputs are unavailable.

```sh
python3 -B scripts/host/check-gpu-dcvs-policy-host.py
python3 -B scripts/host/check-gpu-power-host.py
python3 -B scripts/checks/check-tablet-gpu.py
tree="$U/out/sheng/ipados-27.0.1-24A446/sheng_ipados27/tree"
python3 -B scripts/checks/check-tablet-gpu.py --unixnu "$U" --tree "$tree" --fuxi "$Y" --pm4
```

All 4,000 fast-window comparisons matched the prior arithmetic. In a
synthetic 220 MHz case with no touch or display boost, two idle 100 ms
samples precede a 100 ms sample with 81.3 ms of work. The old estimate
was 27.1% busy and requested level 1 at 119 MHz calculated demand. The
new estimate was 81.3% busy and requested level 4 at 357 MHz calculated
demand. The test does not measure physical clocks, power or frame times.

## Integrated kernel and runtime

The [isolated runtime](../scripts/build-sheng-runtime.py) exports [NativeMetal 19d7e705](https://github.com/UniXNU/NativeMetal/tree/19d7e705ad716b3659908a7bc2eb7536de0b65e0). The core keeps its original 6e484f52 gitlink. [PM4 promotion #138](https://github.com/UniXNU/NativeMetal/pull/138) is already in the later driver. The comparison helper uses the older source to isolate that patch and never layers it on the release driver a second time.

The tablet runtime applies six local patches in a private source export. They preserve the tablet's function and AIR fixes, guard an empty instruction block, add the compiler cache from [#139](https://github.com/UniXNU/NativeMetal/pull/139), and limit [#134](https://github.com/UniXNU/NativeMetal/pull/134) and [#147](https://github.com/UniXNU/NativeMetal/pull/147) to the verified path selections below. [verify-sheng-runtime.py](../scripts/verify-sheng-runtime.py) compares the patch digests, driver revision, binary metadata, 384 indexed shaders, signatures and owner records. The unmodified inputs are separate from the staged output.

[Single-tile specialization](../patches/tablet-gpu/runtime/optional-a740-single-tile.patch) is selected in the R1 runtime. It applies to specific non-layered 1x UBWC color passes, with one full target tile, a clear followed by store, no depth attachment and 8 to 128 draws. The wide version changed 2,787 of 6,060 host command streams and regressed stock coverage. The specialization changed 160. All 480 tablet full-screen cases stayed on the previous path. The broad FMA routing experiment is excluded. No clock or power ceiling was raised.

```sh
python3 -B scripts/host/test-a740-single-tile.py "$M"
python3 -B scripts/verify-sheng-runtime.py --tree "$T" --runtime "$OUT/runtime" \
  --seed "$PREVIOUS/scratch-data.img" --ipsw-cache "$CACHE" --out "$OUT/runtime-check.json"
```

Test the first wallpaper frame, icon detail, video planes, brightness after wake and USB readback of two different Settings screens. For a performance comparison, keep brightness fixed and compare the same two Home Screen pages, then the Settings list. Record dropped frames, intervals over 50 ms, flicker and temperature alongside the mean. Host comparisons do not predict FPS.
