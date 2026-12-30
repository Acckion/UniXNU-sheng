# Rebuild the local sheng dual candidate

The branch is for an existing Wi-Fi Xiaomi Pad 6S Pro 12.4 with 16 GiB RAM, 1 TB UFS, a matching HyperOS 4.0.4.0.XNXCNXM boot image and a separate 256 GiB darwin partition. The reference uses logical blocks 190636800 through 257745663 at 4096 bytes each. The legacy configuration key `userdata` supplies sizing to the core. Android userdata is **never** the iPadOS root or a destination for this branch. Stop if the device or layout differs. This is not a first-install procedure.

See [project layout and host checks](project-layout.md) for the current script locations and the six graphics profiles. For the R26E graphics selection, export `SHENG_GRAPHICS_PROFILE=transitions` before running the kernel, runtime and packaging steps. Keep version-specific commands below with their matching source revisions.

## Inputs

Use an isolated local build directory on macOS with Xcode and the iOS 27 SDK, arm64 cross tools, Python 3.12 or newer, Pillow, lz4, Git, mtools, dtc, CMake, Ninja, a compatible Rust toolchain and the [UniXNU prerequisites](https://unixnu.com/building). Set the following to absolute paths. Keep the output, build caches, local system volumes and all owner-specific files outside the Git checkout. Use a fresh output directory for every run. No step here flashes a device.

| Variable | Required contents |
| --- | --- |
| D | This device checkout with its submodules at the committed gitlinks |
| U | [UniXNU e839161](https://github.com/UniXNU/UniXNU/tree/e839161d2405ef2fcb4bea26ba72e6203aabc1bf) with the selected SoC, drivers, kits, board firmware inputs and build caches |
| F | [Kerfand fuxi 58bfdad](https://github.com/Kerfand/UniXNU-fuxi/tree/58bfdad8572895ab0b5055d5af529b1aa25cfc69), with its pinned driver objects available for offline comparison |
| M | Independent [NativeMetal 19d7e705](https://github.com/UniXNU/NativeMetal/tree/19d7e705ad716b3659908a7bc2eb7536de0b65e0) checkout |
| UEFI, EDK2, FD | [R18A firmware inputs](r3-handoff.md#firmware-inputs-and-checks), including the matching panic font, approved 3 MiB sheng FD and the 32 MiB placement rule for 16 KiB XNU. |
| KC, CACHE | Decompressed 24A446 J820AP kernelcache and the three corresponding original IPSW trust caches named in [build-mounted-runtime.py](../scripts/build-mounted-runtime.py) |
| OS_ROOT | The owner's matching 24A446 J820AP OS volume mounted read-only, with accessible runtime resources |
| PREVIOUS | The same tablet's prior private EFI Payloads folder with kernel.macho.adt, kernel.macho.vroot and scratch-data.img. The sparse seed describes 215 GiB. |
| SHENG_B1_ENDPOINT | The matching [sheng brightness executable](#prepare-the-display-input) for 24A446. The [display builder](tablet-input.md#manual-brightness) verifies its digest and rebuilds the brightness library from source. |
| KSHIM, DEPS, ARM_BIN, STOCK, IPADOS_BOOT | [Menu inputs](dual-menu.md) including the unmodified stock boot and the pinned local v0 intermediate. Supply the R18A 16 GiB sheng FD separately. Preserve the existing AS1 boot backup separately. Set LEGACY_BOOT to the older v0 donor for the firmware replacement test. |
| R10_RUNTIME, R10_RUNTIME_CHECK | The local R10 runtime and its verified receipt provide the Wi-Fi control. R19 always rebuilds the Metal plug-in. |
| R18A_MENU, R18A_PAYLOAD, R18A_RECEIPT | Matching 192 MiB R18A image, its separate FAT and host verification receipt. Keep the original payload report beside each reference FAT. |
| R17_MENU, R17_PAYLOAD, R16_MENU, R16_PAYLOAD, R15_MENU, R15_PAYLOAD | Complete earlier menus and their original verified FAT payloads. R14 is an optional additional control. |
| OUT | A fresh private directory for reports and images. Use a volume with enough space for the kernel build, intermediate graphics compiler and local verification. |

Read [the source index](fuxi-port.md) for the boundaries of this migration. Building a kernel with the standard package workflow alone does not assemble a dual menu.

## Prepare the display input

For 24A446, `SHENG_B1_ENDPOINT` points to a local sheng display service
linked against `/usr/lib/ShengBacklight.dylib`. The executable stays
outside Git. An existing endpoint with the current digest needs no
migration. To import the previous B1 build once, run from the board
checkout with a new private destination and your own earlier tablet
runtime archive.

```sh
export SHENG_B1_ENDPOINT="$PRIVATE_INPUTS/brightness/24A446/backboardd"
python3 -B scripts/sheng/brightness/migrate.py \
  --archive "$PREVIOUS_ADDON" --out "$SHENG_B1_ENDPOINT"
```

The importer accepts only the pinned, locally built B1 service. It
preserves the other imports and entitlements and checks the resulting
signature and file digest. The previous runtime remains unchanged.
An original OS binary, the old library or a phone executable cannot
replace this input. Rebuild the kernel and runtime as a pair. Reuse
neither a pre-migration kernel nor its runtime with the new display
component.

## Build the kernel and runtime

For an existing dual installation, give the kernel build the same preserved
Data seed as the runtime and EFI package. The seed is private. Keep the
generated configuration, header and system images outside Git. The
[Data check](../scripts/sheng/sheng_data_volume.py) rejects a default-volume
kernel even when the EFI seed digest matches. See the [R4 record](r3-handoff.md#r4-data-binding).

For the macOS host regressions, leave the system `/usr/bin/clang` and `/usr/bin/clang++` wrappers first in the compiler search path so they supply the macOS SDK. The device compiler still uses the selected iOS SDK. On this build, Homebrew Clang 23 diagnosed unused counters in three host fixtures with warnings treated as errors. Direct Xcode toolchain binaries without an SDK path missed system headers. The system wrappers passed without suppressing warnings.

The reference build used a 16 KiB CPU page, 4 KiB GPU pages, the native backend and seven build jobs. A wall-clock hint and fresh per-boot entropy make separate EFI images differ. Independent prelinks from identical inputs should match.

```sh
set -eu
umask 077
mkdir "$OUT"
export PYTHONDONTWRITEBYTECODE=1 SHENG_RAM_GB=16 UNIXNU_PAGE_SIZE=16384
export UNIXNU_GPU_BACKEND=native SHENG_NATIVE_METAL_SOURCE="$M" SHENG_B1_ENDPOINT UNIXNU_IOS_AIR_CACHE=1
export NATIVE_METAL_DIR="$U/drivers/NativeMetal" UNIXNU_NATIVEMETAL_DIR="$U/drivers/NativeMetal"
export XNU_EXTRA_CFLAGS="-Os -Wno-reserved-identifier -Wno-pre-c11-compat -Wno-missing-designated-field-initializers -Wno-suggest-override -Wno-unnecessary-virtual-specifier -Wno-suggest-destructor-override -Wno-ms-bitfield-padding"
cd "$U"
python3 ./unixnu defconfig sheng_ipados27_defconfig --device "$D" --os 27
python3 ./unixnu status -D "$D" --os ipados-27 --json > "$OUT/status.json"
python3 ./unixnu tree -D "$D" --os ipados-27
T="$U/out/sheng/ipados-27.0.1-24A446/sheng_ipados27/tree"
UNIXNU_KERNELCACHE_DECOMPRESSED="$KC" python3 ./unixnu build kernel -D "$D" --os ipados-27 --gpu-backend native --data-ramdisk "$PREVIOUS/scratch-data.img" --kernelcache "$KC" -j 7
cd "$D"
python3 scripts/verify-sheng-prelink.py --unixnu "$U" --device "$D" --kernelcache "$KC" --out "$OUT/prelink.json"
python3 scripts/check-fuxi-port.py --fuxi "$F" --unixnu "$U" --metal "$M" --status "$OUT/status.json" --tree "$T"
python3 scripts/build-mounted-runtime.py --tree "$T" --status "$OUT/status.json" --os-root "$OS_ROOT" \
  --ipsw-cache "$CACHE" --seed "$PREVIOUS/scratch-data.img" \
  --hardware-runtime "$R10_RUNTIME" "$R10_RUNTIME_CHECK" --out "$OUT/runtime"
python3 scripts/verify-sheng-runtime.py --runtime "$OUT/runtime" --tree "$T" --ipsw-cache "$CACHE" \
  --seed "$PREVIOUS/scratch-data.img" --out "$OUT/runtime-check.json"
```

## Package, decode and verify

```sh
python3 scripts/pack-sheng-dual.py --unixnu "$U" --device "$D" --prelink "$OUT/prelink.json" \
  --runtime "$OUT/runtime" --runtime-check "$OUT/runtime-check.json" --uefi "$UEFI" \
  --previous "$PREVIOUS" --boot-log --out "$OUT/efi"
python3 tools/dual-menu/menu.py runtime --kshim "$KSHIM" --deps "$DEPS" --toolchain "$ARM_BIN" \
  --out "$OUT/selector.bin"
FAT="$OUT/efi/payload/payload.img"
python3 tools/dual-menu/menu.py build --kshim "$KSHIM" --stock-boot "$STOCK" \
  --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --report "$OUT/efi/payload/payload.json" --payload "$FAT" \
  --runtime "$OUT/selector.bin" --out "$OUT/menu.img" --pad-to-slot --default-os ipados
python3 scripts/verify-dual-candidate.py --image "$OUT/menu.img" --payload "$FAT" \
  --kshim "$KSHIM" --stock-boot "$STOCK" --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --tree "$T" \
  --os-root "$OS_ROOT" --ipsw-cache "$CACHE" --runtime "$OUT/runtime" --prelink "$OUT/prelink.json" \
  --previous "$PREVIOUS" --reference-r18a "$R18A_MENU" "$R18A_PAYLOAD" "$R18A_RECEIPT" \
  --reference-r17 "$R17_MENU" "$R17_PAYLOAD" \
  --reference-r16 "$R16_MENU" "$R16_PAYLOAD" \
  --reference-r15 "$R15_MENU" "$R15_PAYLOAD" --out "$OUT/receipt.json"
python3 scripts/check-tablet-suite.py --unixnu "$U" --tree "$T" --fuxi "$F" \
  --metal "$M" --os-root "$OS_ROOT" --out "$OUT/host"
KSHIM_SOURCE="$KSHIM" STOCK_SAMPLE="$STOCK" MENU_SAMPLE="$OUT/menu.img" SHENG_V0_LEGACY="${LEGACY_BOOT:-}" \
  python3 -B tools/dual-menu/test_menu.py -v
python3 -B tests/dual/test_service_sample.py
```

The combined check reads the compact FAT back out of the menu and matches all eight extracted files to the source. It compares the prelinked candidate with its map, checks the later EFI kernel including the panic display, validates the original OS resources and checks the signed archive. The boot parent is still B. Nothing here selects a slot, erases Android, formats a volume or changes TWRP.

## R5 audio

The [NativeIOA2Audio driver](https://github.com/UniXNU/NativeIOA2Audio/tree/7811db0)
carries different bindings for 24A446 and V57AP. Neither layout matches
the J820AP kernelcache. The [fuxi build](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614/scripts/build-fuxi-touch-hid-27.py)
selects its own V57AP bindings. The sheng build uses the same upstream
driver and BSD-2-Clause-Patent thunk macro with a [J820AP table](../scripts/sheng/sheng_ioa2.py).
Keep the decompressed kernelcache available during assembly. The prelink
also checks it independently, including when the cache variable is absent.

The R4 fault occurred while constructing NativeIOA2Device. Its base
constructor landed at `0xfffffff009f85bf0` in IOAVFamily, an epilogue
ending at the photographed `autibsp` at `0xfffffff009f85c00`. The actual
J820AP constructor starts at `0xfffffff00a084f70` after relocation. All
39 distinct targets in R4 and R4D failed the ownership check. Retain
these as negative controls. The code leaves pointer authentication on.

R5 checks the 197 method types, the two nonvirtual entries, the owning
section and function starts, and all 46 linked call destinations including
aliases. The same checks run on the kernel extracted from the final menu.
Both independent prelinks matched. The hardware suite passed 52 commands,
the dual tests passed 49 cases and the menu passed nine private cases.
The permanent B-slot readback matched all 192 MiB. Seven other boot
partitions and both GPT copies matched their previous values. Check the
menu, lock screen, input, USB, sleep, speaker and microphone separately.
Do not infer playback from a correct call target.

## R6 display

R5 produced 1,312 CPU copies of half-float frames and no direct flips.
A single layer excludes that format from direct presentation in the
legacy backend. The sheng DPU9 backend supports two layers. R6 explicitly
selects `dpu-layers=2` while retaining the R5 kernel, audio bindings,
graphics binaries, power policy and the entire R4 user-space archive.
The only other boot option changes are the epoch and the build label.
The same K2 button policy, B1 brightness support, data seed, independent
darwin partition and five-second HyperOS default apply.

The B-slot readback matched 192 MiB. Seven other boot partitions, both
GPT copies, the root manifest and the data overlay header passed their
checks. All 323 tagged log rounds parsed without writer errors. The DPU
reported 11,315 direct flips and latches, zero CPU or GPU copies, zero
map errors and one blank transition. This includes idle periods and
boot work. The user observed much smoother swiping, working brightness
and a successful screenshot. No timed comparison against AS1 was made.

The same run had zero USB power-on calls and interrupts. A reconnect
changed the cable state, but the last power request returned 8 and the
Mac saw no iPad interface. The last recorded registry change was a busy
`defaults` service at ten seconds. The volume slider was unavailable,
a timer made no sound and the App Switcher gesture still failed.
Audio counters were disabled in this early-log build. Test playback,
USB, gestures and wake independently.

### Reproduce the paired check

Use R5 commit `0d7e5c4` to reproduce the intermediate control below.
Keep that R5 menu with its original payload and adjacent report. Build
the R6 package from the same prelink and the same private files. In the
final R6 verification command pass both controls together.

```sh
--reference-r4 "$R4_TREE" "$R4_MENU" "$R4_PAYLOAD" \
--reference-r5 "$R5_MENU" "$R5_PAYLOAD"
```

The verifier reads each packed menu, compares the runtime back to R4
and checks both R5 kernel hashes plus the six fixed EFI entries. It
rejects unexpected option changes and duplicate keys. The R6 tag is
`dual-r6`. The host suite passed 52 commands, 51 dual tests and nine
menu tests. Compare readback and tagged counters separately.

## R7 platform service

R7 adds the tablet registration path for SoftwareAES and replaces the
early checkpoint option with `log-audio=1`. Retain the R6 control in
addition to the R4 and R5 inputs above.

```sh
--reference-r6 "$R6_MENU" "$R6_PAYLOAD"
```

The build checks the pinned provider and ABI header, all 181 virtual
method attributes, ten imported calls and the parent class pointer.
The paired verifier checks the unchanged runtime, storage seed and
two-layer setting. Two independent prelinks matched. The host passed
52 commands, 57 dual tests including the final import checks and nine
menu tests. See [source and license](fuxi-port.md#platform-service-and-audio).

All 192 MiB matched on readback. The display reached iPadOS. The
`dual-r7` log contained 79 accepted samples over 157 seconds with
no write errors. The provider reported state 1 and IOKit busy count
zero at the ten-second check. The Mac still saw no tablet interface.
The speaker endpoint was published by second four. After one buffer
mapping the output engine recorded no starts. The volume stayed at 100
and the control returned to maximum. No playback test was requested.
The shared service counters in this driver record starts, control calls
and buffer mappings. Older HAL labels can be misleading.
The last display sample recorded 1,114 direct flips with zero copies.
Repeated button reports during blanking sometimes preceded no new frames.
Only a timed test can distinguish key handling from a slow display transition.

## R8 audio and wake

For `dual-r8`, keep the R4, R5 and R6 comparisons above. Add a verified
R7 control to the final check using its paired menu and EFI payload.

```sh
--reference-r7 "$R7_MENU" "$R7_PAYLOAD"
```

The packed device tree selects J820AP acoustic ID 2029 for 24A446.
Keep the original amplifier limits, the two-layer display, the 68-file
runtime and the original storage seed. The [combined button path](tablet-input.md#r8-power-reports)
retains the 175 ms release policy. The diagnostics distinguish physical
button edges, HID acceptance and display transitions.

Two prelinks matched. The host passed 52 commands, 60 dual tests and
nine menu tests. The B-slot readback matched all 192 MiB. Seven other
protected partitions and both partition tables matched the baseline.

## R9I device results

Keep the verified R4, R5, R6 and R7 comparisons. Add the installed R8
control to compare runtime, ABI, device tree and kernel changes.

```sh
--reference-r8 "$R8_MENU" "$R8_PAYLOAD"
```

Use the iPadOS-first [dual menu](dual-menu.md#timeout-and-rollback) for
the primary image. The R9 control and R9I contain the same dual-r9 kernel.
Both prelinks matched with six retained stubs and no missing symbols.
The R9I checks passed 52 host commands, 62 dual tests and 11 menu tests.
All eight EFI files, 68 runtime files and the storage seed were checked.

The installed menu timed out into iPadOS. A 195 s run yielded 98 records
with no log write errors. Volume control and wake remained unreliable.
The service published, but no speaker stream started. USB observed cable
changes and 260 retries with no controller power-on. The Mac did not see
an iPad interface. These observations supersede any inference of working
hardware from the offline checks. See [driver notes](fuxi-port.md#r9i-observations).

## R10 driver comparison

The installed R9I confirmed the five-second iPadOS default. A physical press
reached backboardd during two consecutive display waits of about five
seconds. The old driver accepted the first black fill and the test
reproduced a stuck queue with a second black fill. The device trace lacks
the frame types needed to confirm this sequence. The sheng hook accepts a
logical blank only after the hardware fill succeeded, with mode zero,
active clocks and no real standby or sleep transition. The real standby
worker retains control of physical power transitions. The host replay uses
the same synchronization fix in both test harnesses. It releases the spin
callback only after the PM thread exits and the wake worker is idle.

The audio server discovered the speaker and the mic but the virtual device
used a null endpoint. The last observed input setup was stream creation.
The R10 tablet path advertises the connected mono internal input with a
fixed source. It leaves the eight-channel speaker mapping and level limit
unchanged. The two audio-path rows record entry and exit counts and result
codes for the individual endpoints. A visible slider, audible playback and
working hardware keys each need a separate check.

The R9I cable state changed without USB enumeration. An early power request
returned 8 on every retry. R10 waits for controller matching, PM and a
descriptor property. It can request ordinary service registration once per
attachment if the controller is still absent after the grace period and
the provider is ready. It records service visibility and a boolean system
notification state. Neither proves that a cable peer is trusted. No pairing
record or device identity is read by this probe.

For the matched comparison add the following to the runtime build command
using the exact private R9I runtime and its independently verified receipt.
The GPU bundle and the signed Wi-Fi program come from those verified bytes.
A standalone source rebuild does not guarantee an identical binary.

```sh
--hardware-runtime "$R9I_RUNTIME" "$R9I_RUNTIME_CHECK"
```

## R11 USB startup

On R10 the hardware reported host disconnects and reconnects. The device
controller was registered and matched. Its firmware-facing power count
and device-mode interrupt count both stayed at zero. The Mac never saw
an iPad. The mobile self-check observed both controller classes and did
not see a ready notification at the one sample time. This does not
distinguish absence, exit, a pending operation or a later notification.

The same R10 run confirmed three short-press sleep and wake cycles, no
key sequence gaps and balanced display retirement. The user confirmed
volume controls worked and reported quieter output. R11 keeps the power,
audio and graphics code. Network stack counters do not affect Wi-Fi
power transitions, scans or association. No pairing files are changed.

Use the independently checked R10 runtime directory and its matching
report for the paired build. The decoder requires the full R10 addon,
trust list, seed and root policy to match. Earlier controls retain the
R9I to R10 self-check comparison.

The sheng 27 trace uses the existing log writer. Leave `usb=1` and
`log-sys=1` on. The first 180 seconds of the existing stuck-thread pass
also sample three services. The time on a row is the sample time, so
deduplicate repeated rows by time and job. No additional process pass
is scheduled. Each sample examines at most 64 threads per job and
translates up to eight send destinations after dropping scheduler and
task locks. No message or user memory is read by this extension.

| Row | Meaning |
| --- | --- |
| `usb ready` | Low bits retain R10 meanings. Bits 16, 17 and 18 show the platform resource, network stack and a live stack user client at that sample. No resource value is read. |
| `usb net` | Cumulative hex bits 0–2 mark ifnet start, allocation and attach. Bits 3–5 mark stack start, allocation and publication. Bits 6–9 mark client request, open, properties and close. |
| `usb exits` | Cumulative counts for lockdownd, configd and notifyd in the order status 0, 9, 15 and other. |
| `usb svc` | Jobs 1–3 are lockdownd, configd and mobileactivationd. Live and destination masks use the ordered labels in [ShengUsbService.h](../package/ShengUsbService.h), bit zero for job 1. |
| `st`, `n` | Absent, seen but unavailable, sampled or ambiguous (0–3). Thread counts are visited, waiting and busy. |
| `lead`, `wait` | First visited thread's wait hint plus one, destination class and switch count. Zero means unavailable, 254 runnable and 255 unknown. Wait is the set of block hints across sampled sleeping threads, saturating at bit 31. |
| `tx` | Sampled sends, dropped events or truncation, and a mask of candidate destinations. Class 30 means another or ambiguous receiver and 31 means unresolved. A receive-only wait has no send destination. |

A task may change state or move a port between the sample and the
lookup. A destination indicates a possible dependency. Compare repeated
samples, switch counts, controller flags and physical enumeration before
attributing the failure. Before testing sleep or audio, unlock once and
check the host USB tree and native pairing service. A prior pairing can
suppress the prompt. Do not erase trust settings as a connectivity test.

## R12 USB comparison

R11 saved 64 rounds over 127 seconds with no write errors. The host saw
no USB device after unlock. The controller matched and the network stack
registered. The first sampled thread of lockdownd had the same switch
count for the last 20 of 21 samples. A destination classified as launchd
does not establish which job owns the outstanding request.

The A2 media job exited repeatedly about ten seconds apart in both R10
and R11. R12 restores the original sheng exclusion for that job alone on
iPadOS 27, while retaining the full profile and its native pairing path.
Clients receive no A2 service. Features that require it remain unavailable.
No licenses, authorization responses or account data are supplied. Stock
jobs and client programs in the runtime are unchanged. The next boot
rewrites the launch policy, so an R11 rollback also restores its job list.

Use the same cable. Check host enumeration, availability in usbmux, a
trusted session and recovery after one reconnect separately. If enumeration
is still absent, compare the counter sequence with R11 and revisit the
hypothesis before making any further service changes.

For the optional historical comparison, pass all of the following controls.
For R19 supply the R18A, R17, R16 and R15 controls. Earlier pairs extend the historical comparison.

```sh
--reference-r4 "$R4_TREE" "$R4_MENU" "$R4_PAYLOAD" \
--reference-r5 "$R5_MENU" "$R5_PAYLOAD" \
--reference-r6 "$R6_MENU" "$R6_PAYLOAD" \
--reference-r7 "$R7_MENU" "$R7_PAYLOAD" \
--reference-r8 "$R8_MENU" "$R8_PAYLOAD" \
--reference-r9i "$R9I_MENU" "$R9_PAYLOAD" \
--reference-r10 "$R10_MENU" "$R10_PAYLOAD" \
--reference-r11 "$R11_MENU" "$R11_PAYLOAD" \
--reference-r12 "$R12_MENU" "$R12_PAYLOAD" \
--reference-r13 "$R13_MENU" "$R13_PAYLOAD" \
--reference-r14 "$R14_MENU" "$R14_PAYLOAD" \
--reference-r15 "$R15_MENU" "$R15_PAYLOAD" \
--reference-r16 "$R16_MENU" "$R16_PAYLOAD" \
--reference-r17 "$R17_MENU" "$R17_PAYLOAD" \
--reference-r18a "$R18A_MENU" "$R18A_PAYLOAD" "$R18A_RECEIPT"
```

The R9I control uses the R9 payload. Decode the archives from the menus.
R9I and R10 differ only by the signed self-check among 68 entries.
All 68 entries must match across R10, R11, R12, R13, R14, R15, R16, R17 and R18A.
The [R19 comparison](r19-monitoring.md) requires exactly three changes from R18A in the Metal bundle.
Check the signed program, its build record and signature resources. Keep the other 65 files byte-identical.
The verifier also rebuilds the trust module list, compares the stock
kernel, verifies the Data seed and checks the candidate for the new display,
audio and USB paths. Keep the verified R13 readback locally for recovery.

## R18A fixed memory window

Read [R18A memory and monitoring](r18-monitoring.md) before selecting firmware or comparing results. The two on-device trials share the same release tag. Only the revised image contains the interrupt counters and reports unsupported platform requests. The control comparison checks the final FAT, two approved loader profiles, unchanged runtime and GPU policy.

## R17 GPU input window

Only the iPadOS 27 built-in GPU input window changes, from 100 to 200 ms.
The last observed touchscreen, button or keyboard report refreshes the window.
This covers the start of a fling or page snap. The same cap, L5 active
floor, temperature policy, panel-off and low-power gates apply. A short
interaction may consume a little more energy. Constant touch and saturated
rendering can already request the highest permitted level.

Run `python3 scripts/checks/check-tablet-gpu.py`. With a 16 ms sample period,
4% synthetic GPU busy time and no new input, the first lower vote moves
from 112 to 208 ms. A 128 ms gap between reports no longer drops a level
in this trace. The test also checks pending input under thermal pressure,
low power, panel blanking and GPU cooldown. These are requested levels.
They do not establish delivered frames or battery life on a tablet.

The release verifier extracts both built-in argument strings from the
actual R16 and R17 menus and checks the single change. External arguments
must match except for the boot epoch and release tag. The board tree
must match except for its seed. Keep the full R16 menu for rollback.

After startup settles, flip between the same two Home Screen pages, then
fling the General list in Settings. Watch the first part of the glide
after lifting your finger, page settling, local flicker and warmth.

## R16 internal display

The [Xiaomi panel](https://www.mi.com/global/product/xiaomi-pad-6s-pro-124/specs/)
runs at 3048 by 2032 with 294 pixels per inch. The sheng
[HyperOS 4.0.4.0 package](https://bn.d.miui.com/OS4.0.4.0.XNXCNXM/sheng-ota_full-OS4.0.4.0.XNXCNXM-user-17.0-6200ca6cb6.zip)
sets the general, top and bottom rounded corner radii to 66 pixels in
DevicesAndroidOverlay.apk under both default and anydpi. The 86 pixel
status bar and 208 pixel mask strips describe different dimensions.

R15 reported a display scale of 2 over USB. Use 66 / 2 = 33 points in the
[paired little-endian format used by fuxi](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/board.toml#L320-L322).
R15 omitted the product radius. The stock J820AP product value is 30/1.
The stock four-byte zero under chosen is a separate placeholder.

| Location | R16 value | Check |
| --- | --- | --- |
| product / display-corner-radius | 33/1, eight bytes | Inspect the four outer screen corners in both orientations. Keep the 2x scale. |
| product / ui-background-quality and ui-weather-quality | 100 each, unsigned 32-bit | Compare the same wallpaper, Control Center and weather page without changing accessibility preferences. |
| product / compatible-device-fallback | iPad16,5, NUL-terminated | Both M5 variants use this resource fallback in Xcode. The main identity remains iPad17,3. |
| chosen / display-rotation and display-boot-rotation | 0 from the internal GOP handoff | Check USB after boot. The display scale remains 2. |
| arm-io / gop-display | dot-pitch 294 and dot-pitch-float 294.0, default color 0 | Inspect the NativeGOPFramebuffer provider. The binary32 representation is 0x43930000. |

Only the iPadOS 27 builder enables the new internal panel metadata. The
[GOP driver](../package/LegacyDisplayProbe.cpp) publishes it before attaching
the framebuffer. Its getDotPitch method consumes a four-byte integer from
the provider. The additional binary32 property follows the J820AP layout.
The sheng panel keeps its own driver, timing, sRGB, scanout and power limits.
The build creates no Apple disp0 controller. No DPI value is applied to an
external monitor. A successful property read establishes publication only.
Check actual UI layout, corner clipping, gestures and window resizing on the tablet.

### Other J820AP properties reviewed

| Keys | Decision |
| --- | --- |
| bluetooth-lea2 | The private flag alone cannot prove LE Audio. Keep the existing Bluetooth path until transport support is measured. |
| supports-audio-mix, supports-auto-mic-mode | Separate software candidates. Check [Audio Mix](https://support.apple.com/en-euro/guide/ipad/ipada587259a/27/ipados/27) with a compatible video and [microphone modes](https://support.apple.com/zh-cn/101993) in a supported app. The exact mapping of these private keys remains unverified. |
| stereo-sound-recording | The current [input route](../package/AudioProbe.cpp) uses AMIC3. Speaker channels do not establish two independent microphone inputs. |
| wireless-splitter | A paired headset does not prove simultaneous playback or independent volume control on two headsets. |
| iap2-protocol-supported | Test a real accessory session independently of USB enumeration. |
| device-perf-memory-class, memory-configurations | The J820AP tree has 8 and 12:16. Xcode lists 12 and 16 for the two app resource variants. The R16 window was 4.75 GiB. R18A changes the actual window separately from these declarations. |

The release comparison requires the R15 control image. It checks the four
product additions, the rebuilt display kernel, its integrity metadata and
all 68 runtime entries. R14 is optional for a longer comparison.

## R15 iPad interface support

R14 booted with the expected iPad17,3, J820AP and A3360 labels. Settings
showed the automatic brightness control, but the user saw no useful
automatic response. The sensor sent events without direct backlight writes.
Keep the same manual path. Both peers failed to discover each other in
AirDrop even though the tablet registered awdl0 and ran the sharing services.

### Changes from R14

Only the iPadOS 27.0.1 build receives these 21 typed properties from the
matching DeviceTree.j820ap on the local 24A446 restore image. The
[profile verifier](../scripts/sheng/sheng_ipad_features.py) checks every value
and the compact image is checked again. A zero-length marker occupies zero
bytes, including no terminator.

| Property group | Values | Test on the tablet |
| --- | --- | --- |
| Tablet UI resources | product description, sub-product type, unique model, pad idiom, subtype 2752 and scale 2 | Confirm model, layout and icons after unlock. |
| App windows and video | medusa-overlay-app-capability, ui-floating-live-app, ui-overlay-app, ui-pinned-app, ui-pip | Test two actual windows, a bottom-edge pause, the app switcher and picture in picture separately. |
| Discovery and video output | bluetooth-le and display-mirroring | Check peer discovery in both directions and screen mirroring independently. Wired DP still probes a link only. |
| Interaction | assistant, dictation, offline-dictation, supports-apple-pencil, natural-volume-arrangement | Check the Settings panes and the volume buttons after rotation. Keep permission prompts and user preferences intact. |
| Other | ptp-large-files, supports-avatars, maps/adaptive-ui | Check import with a trusted computer, the avatar editor and Maps layout. |

The Pencil setting is an explicit UI compatibility flag. The Novatek frame
filter still discards stylus packets. Pencil pairing, ink, tilt and pressure
have no device acceptance yet. The voice flags request the stock UI without
enabling a microphone, wake word, speech uploads or any permission. System
language, microphone routing, assets and service availability still matter.

The generator preserves sRGB, the original audio node, real memory and CPU
features, button layout, K2, the B1 manual slider and the native light event
service. No other Apple device's calibration, hardware serial, account,
key, cloud or network identifier is imported. Keep the physical camera,
modem, HDR, video capture and secure hardware declarations unchanged.

### AirDrop discovery

The station interface now follows the
[fuxi CARD_CAPS implementation](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/package/WifiNet.cpp#L1333-L1342)
([BSD-2-Clause-Patent](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/LICENSE)).
The [official fuxi revision](https://github.com/UniXNU/UniXNU-fuxi/blob/46b01e5cb41736a029aa7050f9238d6c4c95cade/package/WifiNet.cpp#L1332-L1341)
has the same behavior. When AWDL has attached and the caller provides at
least 23 bytes, return the extended size with zero padding. Short calls and
a missing interface keep the original response. Preserve station capabilities,
report bit 32 only when ready, and leave NAN off. No change to transport
selection, pairing, contacts policy, receiving mode or prompts.

The existing periodic thread publishes a versioned numeric snapshot at
`IO80211P2PInterface.ShengAWDL`. Its 22 little-endian 32-bit fields are
version, station state, station MHz, interface up, link, client opens,
denials, event subscriptions, link starts, enabled, sync, master, peers,
escalation, current MHz, built PSF, received PSF, built MIF, received MIF,
built data, received data and drops. Only fields 0 through 8 are useful
without a link. Frame construction does not prove reception.

The Bluetooth entry keeps its existing 24 words and adds `ShengBLE`.
Version 1 contains four groups for advertising enable, scan enable,
advertising data, and advertising parameters. Each group has request,
completion, failure and last error counts or codes. The last two words
count advertising and scan disable requests. Enable completions include
the matching disable opcode. No names, addresses or packets are published.

For the previous R15 release comparison also supply `--reference-r14 "$R14/menu.img" "$R14/efi/payload/payload.img"`
to the candidate verifier. Older control images are optional as a group.
The 68 runtime entries, original Android boot input, independent Data volume
and policy must be identical. The host checks 72 stock jobs and eight
Settings bundles including Pencil and handwriting. A passing check only
establishes what is in the image. Check each menu and the activity behind
it separately after boot.


### R15 device results

The R15 B-slot build reached iPadOS. Over USB the product node matched 20
of the 21 new properties. The packed tree contains the Maps marker. The
USB query did not return it. Treat this one as verified in the image only.

| Check | Observation | Limit |
| --- | --- | --- |
| Choose Windowed Apps, open Safari and try resizing or placing it beside Settings | Windowing worked | App Switcher gestures and Stage Manager need separate checks |
| Look for Apple Pencil in Settings | The page appeared | The panel driver still filters pen packets |
| Set the receiver to Everyone for 10 Minutes, browse on the sender, then swap roles | Neither list showed a peer | No file was sent |

During 128 USB samples over 158.88 seconds, the registered peer interface
was up. Successful user client opens, recorded privilege denials, event
subscriptions and link starts remained at zero. See the
[discovery notes](tablet-network.md#r15-discovery-results) for what these
counters can establish.

## R14 tablet integration

### Model and installation

The system and boot target stay on the original 24A446 iPad17,3 / J820AP profile.
The 13-inch Wi-Fi model uses [A3360](https://support.apple.com/en-us/108043).
The product name and chip label are `iPad Pro 13-inch (M5)` and `Apple M5`.
These labels have no effect on CPU instructions, the SM8550 board, the GPU,
the accessory descriptors or the physical SoC. The profile leaves per-device
values, the region, keys, pairing, the data volume and the Android entry alone.
A saved user-assigned device name is separate from a model name.

Compare against the R13 menu and matching EFI payload. The expected ADT changes
are the random seed and five public properties. The verifier checks every
value, including the old product node's J120AP to J820AP correction. All 68
runtime entries and both the OS and owner launch policy must match R13.

### Ambient light and sleep

R13 responded to shading, but the independent brightness loop could replace a
manual setting. R14 removes that loop from the iPadOS 27 build. `als=1`
publishes real QSH readings through an IOHIDEventService after the first valid
sample. The system owns brightness. A missing client leaves manual controls
available. The adapter uses the J820AP 24A446 collection, verifies the 219
service slots and derives its bindings only for the pinned image.
Check for ShengAlsHidService, new event counts, a CoreBrightness client and
the Accessibility switch separately. Compare the slider and both channels
with automatic brightness off and on, then lock and wake.

R13 recorded two platform waits. The last one ended with the 15-second
guard timer. The first cause cannot be reconstructed from the final row.
R14 preserves the boot CPU WFI policy and exposes the last four waits in
`IOPMrootDomain.ShengSleepHistory`. The history stores integer counts and
timings. A blank screen alone does not demonstrate suspend.

### Bluetooth and AirDrop

R13 logged 45 inquiry commands with 45 replies and three result reports.
The first result of the second search appeared about 26 seconds after its
start. The ring could not establish whether the experimental scan limit
engaged. R14 keeps the native scan timing and records the 24 discovery
counters on both radio nodes and at the end of an existing system log sample
when space permits. Reports can repeat. No peer names or addresses are added.

`awdl=1` uses one station startup path. The 248-byte availability event for
24A446 follows the [fuxi event layout](https://github.com/Mrioosts/UniXNU-fuxi/blob/6e24512/package/WifiAwdlCore.h#L209-L224)
and [native BLE timing policy](https://github.com/Mrioosts/UniXNU-fuxi/blob/6e24512/package/BluetoothProbe.cpp#L472-L476)
from Mrioosts/UniXNU-fuxi at 6e24512. The event code and sheng adapter retain
BSD-2-Clause-Patent notices. The staged
[Ath12kWifi aa9a1b0](https://github.com/UniXNU/Ath12kWifi/blob/aa9a1b0/src/nw_awdl_proto.c)
update aligns the CN discovery slots while preserving country changes and
explicit schedules. The existing transport mode remains selected. Platform
sleep, station power, display and interface state have independent gates.

The check includes the stock sharingd, AirDrop UI, wifip2pd, bluetoothd,
BlueTool, nearbyd, devicesharingd and rapportd jobs. The system controls
visibility and consent. Keep both endpoints awake for the first test.
Check Wi-Fi, Bluetooth, awdl0, discovery, accepted transfer and Wi-Fi recovery
individually. Successful linking alone cannot verify transfer.

## R13 hardware checks

R12 enumerated over USB with the existing trust record and reconnected after
a cable cycle. An OS-initiated reboot stalled once. Keep the hardware
bootloader shortcut as the recovery route. Before the radio change R12
paired with AirPods in discovery mode. During the second comparison the
tablet showed one other device and a nearby Mac showed four or five. The
last ten classic inquiry requests in the R12 ring received five results.
Those results and the LE advertising count can include repeated devices.

R13 retains the R12 launch policy, audio routes, GPU runtime, B1 backlight
and K2 power-key timing. ArmCpu reads the two IPI defaults through
`PE_parse_boot_argn`. Both remain 1 in the compiled defaults, freeing loader
space for `als=2 dp=1 platform-sleep=1`. The verification chain checks both
defaults and the exact argument delta. The 68 runtime files, Android boot
inputs, Data seed and volume bindings must match R12.

### Bluetooth

The generated sheng overlay is pinned to
[QcaBluetooth 2e10ce0c](https://github.com/UniXNU/QcaBluetooth/tree/2e10ce0cb3282d24ba511dc3ac11b9d108ec2073).
It uses the scheduling idea in Linux
[hci_start_interleaved_discovery_sync](https://github.com/torvalds/linux/blob/master/net/bluetooth/hci_sync.c#L7060-L7070).
The board implementation acts on complete HCI frames. After the controller
accepts a general Classic inquiry it doubles the interval of a requested
active 1M scan with an open filter, at least 50 percent duty and interval
at most 100 ms. The window stays unchanged. Coded PHY, multiple PHYs, passive
scans and Wi-Fi coexistence keep their original policy. The adapter emits
no extra commands and leaves the upstream restore buffer intact.

Inquiry completion, timeout, cancellation, service closure or reset ends
eligibility. A scan parameter error inhibits pacing until controller restart.
The next native parameter command outside the inquiry restores normal timing.
An already enabled scan can keep its last timing until the stack reconfigures it.
The overlay leaves pairing, persisted keys and device visibility to the OS.
Run `python3 tests/tablet-bluetooth/replay.py` with the pinned submodule present.

Read the `ShengDiscovery` property on the bluetooth service as 24 little-endian
32-bit words. The order is version, enabled, active, requests, accepts, completions,
cancels, failures, requested length, requested result limit, current and total
results, inquiries with results, first and best milliseconds, overlapping active
parameter sets, changed sets, original interval, window, sent interval, scan
errors, raw inquiry results, legacy LE reports and extended LE reports.
Use deltas during a stable 20-second Settings scan and compare with a known
discoverable accessory. Confirm that the changed-set count moves before
attributing any improvement. No names, addresses or packet bodies are exported.

### Light, USB-C and sleep

- The ADSP sensor path feeds the tablet's paired backlight work loop. Valid
  samples drive bounded fades. Manual changes take priority and a blank
  panel ignores stale targets. On AppleARMBacklight read `ShengALS`. Verify
  Stage 6, rising Samples, changing MilliLux under shade and ambient light,
  then compare A, B and LastDBV when Hold and Fading clear. The driver's
  internal target does not establish the position of a system slider or the
  availability of the accessibility switch.
- The `dp=1` build checks the cable, physical mode, orientation, HPD, DPCD and
  EDID. A Mac USB connection must keep its ordinary role. There is no automatic
  test image and no desktop output in the link probe. Replug a real display
  to test detection, then restore the normal data cable.
- `platform-sleep=1` enables a guarded suspend-to-idle experiment. The boot CPU
  waits with context retained, and secondary cores can power off. The PM root
  requires a registered board callback and checks the actual key, panel and
  cable before the final transition. Connected USB or unknown role blocks it.
  A 15-second fallback wakes the test and prevents repeated cycles after a
  timer or failed wake. This never schedules a reboot. Boot-core collapse and
  cluster collapse stay off. Test a short power-key cycle off cable, reconnect
  after unlocking, then verify the counters, audio, brightness and Bluetooth.
- On AppleARMBacklight, `ShengSleep` contains 18 little-endian words in order.
  These are version, registration, sleeps, lid and power wakes, will-sleep and
  has-powered-on counts, last blocker, CPU phase, entries, interrupt, reason,
  unarmed, masked, CPU-off failures, ticks and the low/high halves of elapsed
  counter ticks. A dark screen alone cannot verify entry. Check the change
  in CPU entries and power wakes, the completed phase and the wake source.
  A blocker of zero before the first entry carries no completion evidence.

Recover with the verified R12 B-slot readback if needed. Leave the other slot,
HyperOS, recovery and the dedicated darwin volume intact.

## Compare with installed R4

Keep an independent verified R4 menu, its payload and report, its staged
kernel tree, its runtime directory and the original runtime check. Rebuild
the R5 kernel with the same original private Data seed. In a fresh output
directory use the R4 runtime and check for the R5 packaging invocation.
Pass that runtime again to the final R5 verification command, adding
`--reference-r4 "$R4_TREE" "$R4_MENU" "$R4_PAYLOAD"`. Keep the R5 tree,
prelink, menu and payload as the primary inputs. The normal single-build
check still requires the runtime to have been built from that build's own
tree.

The paired check extracts both compact EFI filesystems independently and
checks both kernel bindings to the Data seed. It verifies the runtime
against its original build tree, matches the runtime verification tools,
compares the two installed payload inventories, and rejects changes to
the addon, trust bundle, root policy, Data seed or kernel arguments apart
from the unique epoch and build tag. Keep the two immutable input trees.
Editing their runtime receipts invalidates the experiment.

Keep both image digests with the test. The paired R5 uses all 68 R4
runtime files and the `dual-r5` tag. Its kernel also includes the R4D
watchdog data import and startup job visibility check. The latter checks
the existence of a file and does not establish that the job ran.

## Qualification boundary

The earlier reference is [R4](https://github.com/Acckion/UniXNU-sheng/tree/ipados27-r4). The R19 recipe uses the dual-r19 build tag and window-auto=0. Never install old artifacts from R3, R3W, R3D or R3N with mismatched Data bindings. The [previous R3W](https://github.com/Acckion/UniXNU-sheng/tree/e0ed80ba3f21af4baeec7cba3844abadba1671c1) remains available for comparison. To reproduce the R3 code use the [R3 revision](https://github.com/Acckion/UniXNU-sheng/tree/5382d1ed59aab0e799901756c81cff480f331e9b). The diagnostic profile uses the last 32 MiB of the dedicated log reserve. R6 used startup checkpoints and R7 records audio counters. Omit both log flags for a separate logging-off build. Use a distinct build tag for a new experiment.

R5 selects 57 entries with 13 board-reviewed function bindings and two board-reviewed data bindings. The IOHIDFamily and AppleARMWatchdogTimer GOT entries are checked in the prelink, the EFI payload and the compact menu. The prelink has zero missing references and six inherited function stubs. [The pinned core emitter](https://github.com/UniXNU/UniXNU/blob/e839161d2405ef2fcb4bea26ba72e6203aabc1bf/kits/XnuPrelink/fileset_emit.py#L753) sets `runtime_qualified` and `loadable` to false and derives `mapping_complete` from missing references. Only `mapping_complete` is true. Keep the [owner and address limits](../scripts/sheng-prelink/24A446-limits.json) and count stubs separately.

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
