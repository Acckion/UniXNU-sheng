# R3 handoff on sheng

This is a hardware bring-up record for iPadOS 27.0.1 (24A446), sheng 16 GiB / 1 TB and an existing 256 GiB `darwin` partition. Use the [branch build instructions](r1-build.md) and [dual menu](dual-menu.md).

## Why R2 stopped before C

The first XNU translation tables use block entries. With 16 KiB pages and 8 bytes per entry, the block spans 16 KiB × 2048 = 32 MiB. A block translation preserves the low 25 bits. The offsets of the physical and virtual load bases must agree modulo 32 MiB. Correct page alignment alone cannot establish that. The previous donor supplied a loader using a 2 MiB alignment rule. The sheng menu's separate 64 KiB packing alignment controls the position of its UEFI entry. Changing that alignment would not fix XNU's in-memory placement.

The probe after enabling the MMU reached its immediate return, while the one at the first instruction of `arm_init` did not. A second probe returned immediately only if the low 25 bits of the two addresses in the boot arguments differed. These checks ran as separate volatile boots. No early-return code, periodic reset, automatic account action or screenshot capture is in the R3 payload.

| Checkpoint | Firmware | USB return to the same Fastboot device |
| --- | --- | --- |
| First kernel instruction | Previous | 19.3 s |
| Immediately after MMU enable | Previous | 19.6 s |
| After MMU enable, conditional on unequal offsets | Previous | 19.2 s |
| First instruction of `arm_init` | Previous | 74.3 s |
| Before `PE_init_platform` in `arm_init` | Previous | 73.8 s |
| Same diagnostic RAM disk, byte for byte, before `PE_init_platform` | Rebuilt | 19.9 s |
| Before `machine_startup` after VM setup | Rebuilt | 18.9 s |
| Before `PE_init_iokit` in the kernel bootstrap thread | Rebuilt | 20.4 s |

Times include USB re-enumeration. The long return matches the original timeout path. The successful short checks show that the updated handoff reached the selected locations. Rebuilding the firmware also rebuilt other firmware modules. The controlled comparison held the Android header geometry, shim code, appended DTB and the complete compressed RAM disk fixed. It did not isolate every loader instruction.

## Firmware inputs and checks

The first bullet below describes R3 through R17. For R18A use the [16 GiB sheng firmware](https://github.com/UniXNU/uefi-sheng/tree/f8cd5789f33614fabee0901fbb512b050efbaa58), the same Basecore and 32 MiB DarwinBoot placement, and the checked R18A board overrides. Export SHENG_RAM_GB=16 before configuration. [R18A qualification](r18-monitoring.md) lists the exact build and test boundary.

* [uefi-sheng b303410](https://github.com/UniXNU/uefi-sheng/tree/b303410c8e401fc9419ae65a024356ed09a438ef) at FD base `0xa7100000`, 3 MiB, plus the pinned [Mu Basecore](https://github.com/microsoft/mu_basecore/tree/cfb93724a06ff86ff5ba971413368a7809ee42a5).
* [DarwinBoot e27fa7b](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L25-L29) uses `SIZE_32MB` during memory placement. The build tree also supplies UniXNUPkg.
* Existing verified sheng OS3.0.305.0.WNXMIXM UEFI input, 96 modules and 56 raw files. The sheng checker found 34 device-tree reservations, 77 descriptors, 27 stock regions, no static errors and no missing board inputs. The firmware DTB in the v0 donor remains a separate pinned input. The XNU ADT is separate from both.
* Use the sheng firmware build target with the selected device, the iPadOS 27 profile and DEBUG CLANGPDB. The reference used the firmware builder with nine jobs, staged dependencies and previously verified vendor inputs. The board defines include SHENG_BOOT_GUARD. Keep the matching private FD and donor for future builds. Fresh debug builds can contain different PDB paths. A changed digest requires reviewing the new build and qualifying its inputs again.

With the same build environment as [the build guide](r1-build.md), the ordinary build entry point is

```sh
cd "$U"
python3 ./unixnu build firmware -D "$D" --os ipados-27 --uefi "$UEFI" --edk2 "$EDK2" -j 9
A="$UEFI/Build/shengPkg/DEBUG_CLANGPDB"
FD="$A/FV/SILICIUM_UEFI.fd"
```

Retain the 192-byte BootShim produced by `unixnu.bootimg.compile_shim` with the board's base, size and ARM64 header enabled. The board importer pins the A76 UEFIExtract archive. Run the following checks with that extracted macOS executable and the corresponding private build files.

```sh
cd "$D"
python3 -B tools/dual-menu/verify_firmware.py --fd "$FD" --shim "$SHIM" \
  --driver "$A/AARCH64/DarwinBoot.efi" --extractor "$UEFIEXTRACT"
```

This unpacked the actual FD and matched the one PE32 image under DarwinBoot GUID `1B64AF87-8415-4B57-9B16-680D70913B9F` to the linked driver. The firmware parser also emits a volume-top-file warning for these raw Qualcomm files, including the earlier working base. The exact FD, PE section, shim and appended DTB have independent checks. The [menu profile](../tools/dual-menu/menu.py) accepts the approved combined bytes and rejects the obsolete loader. Passing the older pinned v0 donor together with an explicit new FD and a fresh FAT rebuilt all 192 MiB identically to the installed readback.

## Installation and remaining evidence

The R3 release used the regular kernel with the panic display, the reviewed IOHID data binding, `log=1`, `storage-probe=1` and `build-tag=dual-r3`. A single Fastboot write updated `boot_b`. Both GPT copies, the dedicated root manifest, Data header, seed and seven other boot-related partitions matched their preflight references. Readback retried one zero-length USB transfer at 24 MiB. All 192 MiB then matched, including padding. The two entries and the Android default after five seconds are unchanged.

To avoid requiring a physical menu selection, a separate RAM boot used the same new BootShim, FD and decoded eight-file FAT. Its first 300 seconds produced neither the previous Fastboot reset nor an iPadOS USB session. That test bypassed the menu. Actual display state, user space, USB enumeration, input, graphics, networking, account services and both permanent menu selections still need observation. The last observed B slot was bootable with seven attempts remaining and its success flag unset after the write. Do not infer that Android has marked B successful.

## Recovery and acceptance

Keep a verified copy of the original AS1 B image, the original stock B backup and the R3 readback outside Git. R2 reproduces the failed handoff. Use the previously booted AS1 menu for a functional rollback on this tablet. Check the product, current slot, partition sizes, bytes and backup digest before restoration. Restore only the matching B boot image if a rollback is needed. Read back the full slot and compare the seven controls and both partition tables again. Neither restoring a boot image nor reverting a source commit restores any iPadOS Data changes.

On the next attended start, record the current screen before rebooting. If the UI is available, unlock and check USB first. If it is stuck, retain the diagnostic window before another iPadOS launch can overwrite it. With a physically available operator, check the default HyperOS entry and the B success flag, then the iPadOS selection. Preserve A and the existing recovery.

## Reading the next log

The early path requires the dedicated GPT layout, root plan, a valid log region and both opt-in flags. It can write tail checkpoints before the regular writer starts. With a matching header the writer's normal slots include USB controller, XDCI and role information in the system group. A fresh checkpoint can coexist with an old header.

```sh
python3 -B scripts/diagnostics/summarize-sheng-startup.py --window "$SAVED_WINDOW" --tag dual-r3
python3 -B tests/dual/test_startup.py
```

The input is an existing private 32 MiB v5 log window for this particular partition layout. The tool does not open a device or write files. It prints approved stage labels and counts. It ignores raw messages, frame data, identity, paths and unrecognized text. It checks the slot sequence and tag after wrapping and stops each slot at its first NUL. The two sources of USB status `-9` are a rejected DWC3 hardware ID and a failed AppleUSBXDCI load. The collector reports ambiguity without sufficient supporting fields. A published controller cannot establish enumeration or trust. A swap counter cannot establish the contents of the screen.

A tag can be reused by multiple boots. The v5 tail format lacks a boot ID, so compare with a prior capture or use a unique build tag before attributing a checkpoint to a particular attempt. Keep raw logs private.

### Distinguishing the next failure

An offline comparison used the saved AS1 and R3 payloads and the sealed 24A446 OS. Both prelinks retained the same twelve USB-related entries, with the same two host-property personality exclusions. The generated XDCI header and both sets of USB address and binding objects matched. The XHCI header gained a forward declaration. The QcomDwc3 implementation changed. Both launch caches kept the original configd, mobile.lockdown and accessoryd jobs. The sealed USBDeviceConfiguration bundle is present and its standardMuxOnly profile specifies AppleUSBMux. These checks leave controller initialization, role selection, enumeration and the running system open.

Read the rows in sequence within one boot. A missing field means no usable sample. The logger can omit a row before its provider starts, when a group is disabled or when it runs out of slot space.

| Captured fields | Interpretation |
| --- | --- |
| data, addon | Storage progress and the plugin, launch job, wallpaper, audio and wallpaper layer mount stages. Stage 5 is the producer's completed mount check. A staged file can still fail to run. |
| prepare, display | Compositor requests, scanout paths and swap lifecycle counts. The prepare row can truncate before the path breakdown. The swap row is conditional on a nonzero validated count. Compare consecutive samples before attributing a stall. |
| panel | The two engine levels are the initial readbacks. They cannot establish the current brightness. |
| phase, ucsi, phy | Controller phase, port-manager status bits and retimer progress. The producer nests the USB rows inside the battery probe guard. The port manager does not record a status-valid bit. A zero status word is inconclusive. |
| requested, wanted, core | Snapshot after the role thread completed a cycle. A device role is a prerequisite for this Mac connection. Confirm enumeration on the Mac and verify trust separately. |

The host tests render the board's own BootLog and LegacyDisplayProbe format strings. They also check missing rows, truncated counters and stale data. They have no device transport.

## R3W host candidate

R3W is an offline follow-up. The test tablet still has R3. An identical prelink gap existed in AS1, which booted successfully, so this change alone does not explain the absent USB session.

The J820AP release kernel exports `_PE_arm_debug_panic_hook` as an empty constant. The development XNU has a writable variable initialized to `_PE_arm_panic_hook`. The watchdog's GOT entry must point at the variable. A direct pointer to the callback has the wrong level of indirection. See the selected XNU's `pexpert/arm/hwtrace/hwtrace.c`, `pexpert/pexpert/pexpert.h` and `config/IOKit.arm64.exports`.

1. [The checker](../scripts/sheng-prelink/sheng_panic_hook.py) compares a unique 192-byte window in the donor kernel and the independently built RELEASE reference. It checks the adjacent exports and both original clients. Only the watchdog is selected for this build.
2. The checker follows the named variable to its initializer in the native development kernel. It compares the variable's offset in the relocated data section, then follows the watchdog import and the initializer in the emitted image. Independent prelinks, the EFI payload and the compacted menu all undergo checks. Mixing the old R3 image with the new map fails.
3. R3 and R3W use the same 57 entries and the same native kernel. All 241,585 fixup positions match. Exactly one destination changed. Only four bytes in the eight-byte pointer at file offset `0xf833f0` changed across the 96,813,056-byte prelinks and again across the extracted EFI kernels. The other 96,813,048 bytes are identical. This comparison is limited to the kernel.
4. The stock emitter uses `--allow-missing` to provide its diagnostic stub for six historical function sites. A separate run without the flag failed at exactly those six sites. The shipped build checks each owner, donor address and count. The missing-reference set must be empty. A complete map leaves the six stubs and all hardware qualification work outstanding.

The host run passed 52 test commands using the macOS SDK through the system compiler wrappers, including 20 release tests, and nine menu tests with real inputs. The two independent prelinks and maps matched byte for byte. The 192 MiB candidate uses `dual-r3w`, the existing 32 MiB loader and a freshly compiled runtime. The runtime's graphics plugin, its build metadata and resource signature, and the Wi-Fi supplicant differ from the retained R3 archive. All four services still require device tests.

A private, RAM-only comparison build tagged `dual-r3wc` pairs that same checked kernel with the original R3 runtime, trust bundle, root policy and Data seed. It keeps the R3 boot options except for the diagnostic tag and normal per-build timing. The full FAT was decoded and compared after packaging. Neither build has been started on the tablet. Do not write a RAM-only container to a slot.

## R3D host candidate

R3D keeps the R3W watchdog binding and changes one pathname in `bsd/kern/kern_exec.c`. The [patch](../patches/ipados27-dual/sheng-job-visibility.patch) changes the lookup after the read-only union mount. Stage 3 checks the lower `com.apple.backboardd.plist`. Stage 4 tries to resolve the owner job and stage 5 records success. The previous lookup named `org.blu-sharky.adrenoprobed.plist`, which is absent from the selected OS and the sheng archive. The new target is `org.unixnu.sheng-selfcheck.plist`. Job policy, privileges, mount flags and launch order stay unchanged. This corrects a diagnostic. It leaves the cause of the missing R3 USB session open.

The [service check](../scripts/check-apple-services.py) reads the lower job label, excludes a preexisting owner file on the sealed volume, and matches the actual owner job to the archive, launch cache and tracked source. The packer checks both path strings and excludes the obsolete path in the prelink and extracted kernel. The final menu verification repeats the check on the exact files extracted from the compact image. Both R3 and R3W fail this new pathname check as expected. Keep their existing code revisions to reproduce those builds.

### Evidence and limits

* The independent R3D prelinks and maps matched. There were 57 entries, zero missing references and six inherited function stubs. The emitter still reports `runtime_qualified=false` and `loadable=false`. The test tablet has R3 and has not run R3D.
* A fresh development and reference build shortened the prelink by one 16 KiB page. Compared with R3W, all 17,146 function mappings and 130,884 chained pointers inside the selected non-kernel entries retained their addresses, targets and metadata. Of 1,217 data mappings, 246 string and log locations moved. The only two changed string values among those mappings were compiler source paths.
* A fresh runtime retained all 68 paths and modes. The same four files varied between builds as in the R3W comparison, including the graphics executable and Wi-Fi supplicant. Avoid attributing any future performance difference to the diagnostic alone.
* All 52 host commands passed, including the 22 release, 14 startup and three service sampling tests. Nine menu tests with local images passed separately. Rebuilding the prior menu from the selected inputs reproduced the R3W image exactly. The sheng port check accounted for 291 fuxi paths, 21 gitlinks, 30 fuxi XNU patches, 25 selected components and 141 patches in order. These are source and packaging checks only.

### Reading the timeline

For historical data, R3 used `--tag dual-r3` and R3D used `--tag dual-r3d`. Use the tag from the actual boot. Never retag a saved log. The [decoder](../scripts/diagnostics/summarize-sheng-startup.py) reads only an existing 32 MiB window. `first_observed` gives a retained slot and its elapsed `writer_seconds`. The log writer starts after power-on and the circular buffer can discard older slots. Missing observations are unknown. Absence of an IRQ in one sample does not identify a cable or controller fault.

| Field | What the retained sample supports |
| --- | --- |
| `addon_files_complete`, `addon_failed`, `data_error` | File counts balance with no error, or a positive staging failure or Data error was reported. Compare the separate events over time. |
| `plugin_visible`, `job_visible` | Stage 5 and status 0 for the respective lookup. The latter does not prove that launchd started the process. In R3 and R3W a stage 4 status 2 may refer to the obsolete path. |
| `iokit_last_change` | Last change seen by the separate ten-second busy probe. The probe has its own clock and stops after the registry settles or after 60 rounds. |
| `*_lookup`, `*_open`, `*_refusal` | Metal property reads, GPU opens or refusals reported for backboardd, SpringBoard and PreBoard only. An open does not establish a frame. |
| `display_prepare`, `display_validated`, `display_retired` | Separate counters in the display driver. These counts alone cannot establish visible content or touch response. |
| `usb_published`, `usb_device_role`, `usb_interrupt` | Controller publication, all three role fields at device after a role cycle, and IRQ activity. Confirm the actual host interface and pairing independently. |

For comparison only, four older single-system windows supplied 621 valid rows to the row parser. The dual-system reader rejected all four layouts. Three historical sessions showed frame retirements despite the old stage 4 status 2. The fourth reported all 103 files failed, and lacked observed GPU opens, retirements and USB interrupts even though the controller was published. None of those observations belongs to the current R3 attempt.

## R4 Data binding

The R3 RAM boot reached `native_owner_data_prepare`. The photograph showed
`offline scratch Data mount failed: 2` at `kern_exec.c` line 9513. The R3 log
writer recorded 3,487 rounds with zero write errors. It showed no staged
user-space files. The panic site reports the entire preparation result.
The return code alone cannot identify the failing substep.

In this kernel the first lookup asks the typed provider to match an IOMedia
UUID before mounting the volume. The preserved sparse Data seed from the
actual EFI image matched the earlier working installation. The R3 configuration,
generated header, native kernel and decoded EFI kernel all used the unrelated
default volume. The expected identifier was absent. The earlier sheng check
for this failure reproduced the same mismatch. A matching seed hash alone
therefore cannot qualify an existing installation.

R4 uses the supported `--data-ramdisk` input at kernel compilation and keeps
the original Data seed, user-space addon, trust bundle, root policy, loader
and board profile. Use `dual-r4` for the next log. The build checks the
configuration and generated header against the APFS volume in the packed
seed, checks the prelink and EFI kernel, then checks the kernel and seed
extracted from the compact boot menu. No identifier belongs in a public
defconfig or report. A stale build must be rebuilt, never corrected by
formatting the existing volume.

## R4D host candidate

The R4 boot partition was read back in full. All 192 MiB matched the compact
menu. Both partition tables, seven other boot-related partitions, the root
manifest and the Data header and seed matched the preflight. These checks
establish what was installed. A device boot and each service need separate
verification.

R4D combines the R4 Data binding with the R3D watchdog data import and
job-visibility check. Use `dual-r4d` only for its own recordings. R3, R3W,
R3D and the first Wi-Fi experiment R3N all had a stale Data binding. Their
older test results cover host behavior only. Rebuild from a known original
seed before testing any derivative. Keep the original Android inputs and
the separate darwin partition unchanged.
