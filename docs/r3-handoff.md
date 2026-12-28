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
python3 -B scripts/summarize-sheng-startup.py --window "$SAVED_WINDOW" --tag dual-r3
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
