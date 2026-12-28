# Rebuild the local sheng dual candidate

The branch is for an existing Wi-Fi Xiaomi Pad 6S Pro 12.4 with 16 GiB RAM, 1 TB UFS, a matching HyperOS 4.0.4.0.XNXCNXM boot image and a separate 256 GiB darwin partition. The reference uses logical blocks 190636800 through 257745663 at 4096 bytes each. The legacy configuration key `userdata` supplies sizing to the core. Android userdata is **never** the iPadOS root or a destination for this branch. Stop if the device or layout differs. This is not a first-install procedure.

## Inputs

Use an isolated local build directory on macOS with Xcode and the iOS 27 SDK, arm64 cross tools, Python 3.12 or newer, Pillow, lz4, Git, mtools, dtc, CMake, Ninja, a compatible Rust toolchain and the [UniXNU prerequisites](https://unixnu.com/building). Set the following to absolute paths. Keep the output, build caches, local system volumes and all owner-specific files outside the Git checkout. Use a fresh output directory for every run. No step here flashes a device.

| Variable | Required contents |
| --- | --- |
| D | This device checkout with its submodules at the committed gitlinks |
| U | [UniXNU e839161](https://github.com/UniXNU/UniXNU/tree/e839161d2405ef2fcb4bea26ba72e6203aabc1bf) with the selected SoC, drivers, kits, board firmware inputs and build caches |
| F | [Kerfand fuxi 6f0cb0d](https://github.com/Kerfand/UniXNU-fuxi/tree/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c), used only for comparisons |
| M | Independent [NativeMetal 19d7e705](https://github.com/UniXNU/NativeMetal/tree/19d7e705ad716b3659908a7bc2eb7536de0b65e0) checkout |
| UEFI, EDK2, FD | [R3 firmware inputs](r3-handoff.md#firmware-inputs-and-checks), including the matching panic font, approved 3 MiB sheng FD and the 32 MiB placement rule for 16 KiB XNU. |
| KC, CACHE | Decompressed 24A446 J820AP kernelcache and the three corresponding original IPSW trust caches named in [build-mounted-runtime.py](../scripts/build-mounted-runtime.py) |
| OS_ROOT | The owner's matching 24A446 J820AP OS volume mounted read-only, with accessible runtime resources |
| PREVIOUS | The same tablet's prior private EFI Payloads folder with kernel.macho.adt, kernel.macho.vroot and scratch-data.img. The sparse seed describes 215 GiB. |
| SHENG_B1_ENDPOINT | The matching display-only backboardd endpoint from the previous sheng build. The code verifies its digest. Never supply an account library. |
| KSHIM, DEPS, ARM_BIN, STOCK, IPADOS_BOOT | [Menu inputs](dual-menu.md) including the unmodified stock boot and the pinned local v0 intermediate. The commands below explicitly supply the R3 FD. Preserve the existing AS1 boot backup separately. Set LEGACY_BOOT to the older v0 donor for the ninth menu test. |
| OUT | A fresh private directory for reports and images. Use a volume with enough space for the kernel build, intermediate graphics compiler and local verification. |

Read [the source index](fuxi-port.md) for the boundaries of this migration. Building a kernel with the standard package workflow alone does not assemble a dual menu.

## Build the kernel and runtime

For an existing dual installation, give the kernel build the same preserved
Data seed as the runtime and EFI package. The seed is private. Keep the
generated configuration, header and system images outside Git. The
[Data check](../scripts/sheng_data_volume.py) rejects a default-volume
kernel even when the EFI seed digest matches. See the [R4 record](r3-handoff.md#r4-data-binding).

For the macOS host regressions, leave the system `/usr/bin/clang` and `/usr/bin/clang++` wrappers first in the compiler search path so they supply the macOS SDK. The device compiler still uses the selected iOS SDK. On this build, Homebrew Clang 23 diagnosed unused counters in three host fixtures with warnings treated as errors. Direct Xcode toolchain binaries without an SDK path missed system headers. The system wrappers passed without suppressing warnings.

The reference build used a 16 KiB CPU page, 4 KiB GPU pages, the native backend and seven build jobs. A wall-clock hint and fresh per-boot entropy make separate EFI images differ. Independent prelinks from identical inputs should match.

```sh
set -eu
umask 077
mkdir "$OUT"
export PYTHONDONTWRITEBYTECODE=1 SHENG_RAM_GB=16 UNIXNU_PAGE_SIZE=16384
export UNIXNU_GPU_BACKEND=native SHENG_NATIVE_METAL_SOURCE="$M" SHENG_B1_ENDPOINT
export NATIVE_METAL_DIR="$U/drivers/NativeMetal" UNIXNU_NATIVEMETAL_DIR="$U/drivers/NativeMetal"
export XNU_EXTRA_CFLAGS="-Os -Wno-reserved-identifier -Wno-pre-c11-compat -Wno-missing-designated-field-initializers -Wno-suggest-override -Wno-unnecessary-virtual-specifier -Wno-suggest-destructor-override -Wno-ms-bitfield-padding"
cd "$U"
python3 ./unixnu defconfig sheng_ipados27_defconfig --device "$D" --os 27
python3 ./unixnu status -D "$D" --os ipados-27 --json > "$OUT/status.json"
python3 ./unixnu tree -D "$D" --os ipados-27
T="$U/out/sheng/ipados-27.0.1-24A446/sheng_ipados27/tree"
python3 ./unixnu build kernel -D "$D" --os ipados-27 --gpu-backend native --data-ramdisk "$PREVIOUS/scratch-data.img" --kernelcache "$KC" -j 7
cd "$D"
python3 scripts/verify-sheng-prelink.py --unixnu "$U" --device "$D" --kernelcache "$KC" --out "$OUT/prelink.json"
python3 scripts/check-fuxi-port.py --fuxi "$F" --unixnu "$U" --metal "$M" --status "$OUT/status.json" --tree "$T"
python3 scripts/build-mounted-runtime.py --tree "$T" --status "$OUT/status.json" --os-root "$OS_ROOT" \
  --ipsw-cache "$CACHE" --seed "$PREVIOUS/scratch-data.img" --out "$OUT/runtime"
python3 scripts/verify-sheng-runtime.py --runtime "$OUT/runtime" --tree "$T" --ipsw-cache "$CACHE" \
  --seed "$PREVIOUS/scratch-data.img" --out "$OUT/runtime-check.json"
```

## Package, decode and verify

The default path below recompiles the graphics and station executables.
For a controlled R4N comparison, keep the original verified R4D runtime
directory, its original tree, full menu, payload and adjacent payload report.
Use a separate output directory. In the packing command supply the original
R4D directory and receipt to `--runtime` and `--runtime-check`. Keep the R4N
prelink and tree. In the final verification command use that same runtime
directory and add `--reference-r4d "$R4D_TREE" "$R4D_MENU" "$R4D_PAYLOAD"`.
The verifier decodes both images, checks the original tools and runtime,
and requires identical addon, trust cache, root policy and Data seed.
The only accepted boot option differences are epoch and build tag.
The reference image must have its own R4D tag. Never edit the input receipts.

The local comparison uses the original sheng Wi-Fi user service from R4D.
The newer Ath12kWifi interface changes the kernel callback structure. A
fresh service build had the same ten file-backed Mach-O section contents
as R4D. The full signed files differed. The separately rebuilt Metal plugin
also had different code bytes. The paired image uses all 68 original files.
The boot record alone cannot distinguish a fresh R4N from a paired R4N.
Keep the image digest and the verification report with each run.

The prelink verifier and the menu verifier each check the eight arm64e
station callback targets in order, the unused ninth slot, the new driver
cache routine and pending request storage. R4D fails the first slot check.
A fresh runtime with changed files must fail the frozen runtime comparison.

```sh
python3 scripts/pack-sheng-dual.py --unixnu "$U" --device "$D" --prelink "$OUT/prelink.json" \
  --runtime "$OUT/runtime" --runtime-check "$OUT/runtime-check.json" --uefi "$UEFI" \
  --previous "$PREVIOUS" --boot-log --early-log --out "$OUT/efi"
python3 tools/dual-menu/menu.py runtime --kshim "$KSHIM" --deps "$DEPS" --toolchain "$ARM_BIN" \
  --out "$OUT/selector.bin"
FAT="$OUT/efi/payload/payload.img"
python3 tools/dual-menu/menu.py build --kshim "$KSHIM" --stock-boot "$STOCK" \
  --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --report "$OUT/efi/payload/payload.json" --payload "$FAT" \
  --runtime "$OUT/selector.bin" --out "$OUT/menu.img" --pad-to-slot
python3 scripts/verify-dual-candidate.py --image "$OUT/menu.img" --payload "$FAT" \
  --kshim "$KSHIM" --stock-boot "$STOCK" --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --tree "$T" \
  --os-root "$OS_ROOT" --ipsw-cache "$CACHE" --runtime "$OUT/runtime" --prelink "$OUT/prelink.json" \
  --previous "$PREVIOUS" --out "$OUT/receipt.json"
python3 scripts/check-tablet-suite.py --unixnu "$U" --tree "$T" --fuxi "$F" \
  --metal "$M" --os-root "$OS_ROOT" --out "$OUT/host"
KSHIM_SOURCE="$KSHIM" STOCK_SAMPLE="$STOCK" MENU_SAMPLE="$OUT/menu.img" SHENG_V0_LEGACY="${LEGACY_BOOT:-}" \
  python3 -B tools/dual-menu/test_menu.py -v
python3 -B tests/dual/test_service_sample.py
```

The combined check reads the compact FAT back out of the menu and matches all eight extracted files to the source. It compares the prelinked candidate with its map, checks the later EFI kernel including the panic display, validates the original OS resources and checks the signed archive. The boot parent is still B. Nothing here selects a slot, erases Android, formats a volume or changes TWRP.

## Qualification boundary

The installed reference is [R4](r3-handoff.md#r4-data-binding). Use the original seed for compilation. Discard all artifacts built against any other Data volume. These instructions build [R4N](tablet-network.md#r4n-scan-completion) for host testing. Use [R4D](https://github.com/Acckion/UniXNU-sheng/tree/96584e8d403d0952df95b3ccd8458d8578d1796a) with its own driver checkout for a comparison. The [previous R3W](https://github.com/Acckion/UniXNU-sheng/tree/e0ed80ba3f21af4baeec7cba3844abadba1671c1) remains available for comparison. To reproduce the R3 code use the [R3 revision](https://github.com/Acckion/UniXNU-sheng/tree/5382d1ed59aab0e799901756c81cff480f331e9b). The diagnostic profile uses the last 32 MiB of the dedicated log reserve and trades the audio log group for startup checkpoints. Omit both log flags for a separate logging-off build. Use a distinct build tag for a new experiment.

R4N selects 57 entries with 13 board-reviewed function bindings and two board-reviewed data bindings. The IOHIDFamily and AppleARMWatchdogTimer GOT entries are checked in the prelink, the EFI payload and the compact menu. The prelink has zero missing references and six inherited function stubs. [The pinned core emitter](https://github.com/UniXNU/UniXNU/blob/e839161d2405ef2fcb4bea26ba72e6203aabc1bf/kits/XnuPrelink/fileset_emit.py#L753) sets `runtime_qualified` and `loadable` to false and derives `mapping_complete` from missing references. Only `mapping_complete` is true. Keep the [owner and address limits](../scripts/sheng-prelink/24A446-limits.json) and count stubs separately.

The R3 build passed 52 host checks, nine menu tests with private fixtures and six DarwinBoot host suites. See [the recorded exceptions](fuxi-port.md) and [graphics limitations](tablet-graphics.md) for the unchanged upstream failures. On hardware verify the current slot, both OS selections, display and input, network and time, and service behavior separately. A boot image rollback cannot reverse changes already made to Data by the running OS.

## Device checkpoint

On the 1 TB sheng, the two GPT copies, darwin root manifest and SHNGDATA header including the seed matched the recorded installation. Two independent B-slot readbacks matched R1 and then R1L, respectively, in full. The hashes of boot_a, init_boot_b, vendor_boot_b, dtbo_b, vbmeta_b, recovery_a and recovery_b stayed the same.

R1 reached the green loader handoff, then the display went black and the device returned to Fastboot. No iPadOS USB interface appeared. Recovery had no retained panic and the diagnostic ring still identified the previous build. The power controller recorded several resets without enough information to attribute the failure to a particular component. Neither a kernel panic nor a graphics failure is established by this symptom.

For R1L, add `--boot-log` to the pack-sheng-dual.py invocation and use a separate empty output directory. The default remains `log=0`. This diagnostic run uses `log=1 diag=0 log-sys=1 log-display=1 log-power=1 log-gpu=1 log-audio=1`. It saves kernel messages and status sections in the reserved darwin ring. It adds no scene capture, file export, erase or automatic restart. Treat raw kernel logs as private.

The tested pair had identical prelinked and final kernel hashes, GPU addon, trust cache, Data seed, root policy and companion metadata. The board trees differed only in per-boot entropy. Only the diagnostic arguments and epoch changed in the EFI configuration. A matching on-disk image establishes installation integrity. Boot and device behavior require their own checks.

## R2 layout comparison

The R1L diagnostic image reached Fastboot again. Its header and first four log slots still belonged to the prior AS1 build. No R1L panic was captured. On the 24A446 headless profile, the normal writer starts after the UFS driver and Data disk. The entry markers in this build are small blue and magenta squares near the bottom right. The green loader mark alone cannot distinguish those stages.

R2 retains the same compiled kernel input, 57-entry dependency closure, runtime files, 13 reviewed bindings, driver settings and menu. The build tag is `dual-r2`. See [the board layout helper](../scripts/sheng-prelink/sheng_j820_layout.py). Only the private copy of the pinned XnuPrelink tool receives this J820AP policy. Use the build and verification commands above with `--boot-log` on the packing step for the diagnostic configuration.

The native data span was 0x250000 bytes. The original collection had only 0x1e8000 free bytes before the first retained kext. The regular emitter placed these data after boot data in a separate mapping. In R2 the code ends 0x90000 bytes below the old data start. The board policy expands the front of the original data mapping by the required 0x68000 bytes and keeps the zero-sized prelink marker at the end of the native data. All retained kext addresses and file ranges are preserved. The standard emitter performs relocation and reconstructs the chains. The helper refuses a layout with insufficient room or incompatible protections.

Two independently emitted candidates had the same digest and map. Before and after EFI packaging, the new layout left 160 KiB before writable data. All 190 retained non-linkedit segments were disjoint from the native data range. The checks found 1,976,448 cleared bytes in common and BSS and walked 241,585 chained fixup sites. The two unresolved data references and six stubs remain.

The installed R2 B-slot image matched a full 192 MiB readback. A short USB read was retried during verification. The other seven checked partitions and both GPT copies matched. R2 also returned to Fastboot. The header and four oldest slot positions still showed AS1. This test did not restore startup and does not establish where the reset occurred.
