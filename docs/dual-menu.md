# Dual boot on sheng

The menu has two entries, **Android** (HyperOS) and **iPadOS 27**. The R9I through R19 profiles wait five seconds and starts iPadOS 27. Press Volume Up to select Android. A short press of Power confirms the selection. A volume key cancels the timer. The menu uses a solid dark background, physical keys and no saved last-boot preference.

This is an offline host tool for the existing 1 TB sheng layout with a dedicated 256 GiB `darwin` partition. It never communicates with a tablet or changes partitions. Keep every device image, backup, payload report and output outside the source checkout. The tested layout has a 192 MiB `boot_b` partition. Check the device layout and keep an independent recovery backup before considering deployment. An Android update can change the required base image.

## R18A and R19 menu inputs

[The R18A profile](r18-monitoring.md) pairs a reviewed 16 GiB FD with a 10 GiB XNU handoff. Both build and verify must use the same FD and the release's own FAT. [R19](r19-monitoring.md) keeps the same loader and requires its own kernel and matching signed Metal plug-in. The v0 donor supplies only its shim and appended DTB when an FD is passed. The menu refuses a cross-profile loader, an ambiguous automatic window, or a different handoff. Select the complete historical menu when rolling back. Keep the old and new loaders separate.

## Timeout and rollback

The current host tools default to `--default-os ipados` for both build and verification.
`Image-01` (index 1) is the second entry. `Image-00` (index 0) retains the
original Android kernel. Each target has an independent manifest hash after
normalizing only the compressed initrd length. Selecting a different target
for verification must fail. To reproduce an Android-first control use
`--default-os android` on both commands and `MENU_DEFAULT=android` on the
fixture tests. The integrated release check requires iPadOS first and
selects Android explicitly for its historical R4 through R8 controls.

The installed R9I changed one byte relative to the R9 control, the low
byte of default_entry at offset 12 in the v0.1 manifest. The 5 s timeout,
selector, both kernels, EFI contents and stock Android backup were identical.
The full 192 MiB readback matched and a hands-off reboot reached iPadOS.
A bootloader may still count attempts on an unconfirmed B slot. After
writing a boot image, start HyperOS once and verify its slot confirmation
before repeated iPadOS reboots. Keep both the pre-change menu and the
original stock image for recovery.

## Source and dependencies

[The menu tools](../tools/dual-menu/) and [the reviewed patch](../tools/dual-menu/kshim-dual.patch) are a separate GPL-3.0-only integration of [KuriyamaMirai08/kShimC4sheng-3OS](https://github.com/KuriyamaMirai08/kShimC4sheng-3OS/tree/1a7620e16d9ac5560080680d4a5de183dd4ab289). See [COPYING](../tools/dual-menu/COPYING) and [upstream licensing and credits](https://github.com/KuriyamaMirai08/kShimC4sheng-3OS/blob/1a7620e16d9ac5560080680d4a5de183dd4ab289/LICENSES.md). The patch adapts the menu, removes the background image, increases DT scratch space and removes saved boot selection. The manifest in the outer boot image sets the default entry. It preserves upstream attribution. The wrapper reuses the upstream runtime builder, MultiBootKernelPatcher, Android boot parser, FDT editor, FAT parser and LZ4 compressor. This repository carries source changes only. The menu license does not grant distribution rights to vendor kernels, firmware or OS payloads.

Prepare local Git checkouts containing these commits. The tool reads committed trees in a temporary directory. CrDK's upstream builder also checks its checkout's current revision.

| Input | Revision |
| --- | --- |
| `KSHIM` | `1a7620e16d9ac5560080680d4a5de183dd4ab289` |
| [CrDK](https://github.com/Project-Aloha/CrDK) at `DEPS/lib/CrDK` | `b6c3335136b7f6b28271917de11e8f11982975fc` |
| [picolibc](https://github.com/picolibc/picolibc) at `DEPS/lib/picolibc` | `f7edb0869e64b9d687f46961adeef7154921fe92` |
| [LVGL](https://github.com/lvgl/lvgl) at `DEPS/third_party/lvgl` | `7f07a129e8d77f4984fff8e623fd5be18ff42e74` |

Use Python 3.12 or later, Git, CMake, Ninja, a host C compiler, mtools and `fsck_msdos` or `fsck.fat`. Runtime compilation uses `kconfiglib` 14.1.0 and Arm GNU Toolchain 14.3.Rel1 for `aarch64-none-elf`. Packing and verification use Python `lz4` 4.4.5. Reading a compressed UniXNU boot RAM disk also needs the matching UniXNU checkout and EDK II `TianoCompress`. The build and verification commands use local files only.

## Local inputs

Run from the device repository root. Use a new private output directory. Set these shell variables to your own paths.

- `KSHIM` points to the pinned kShim repository. `DEPS` is the dependency root, normally `$KSHIM/vendor/kshim`. `ARM_BIN` contains `aarch64-none-elf-gcc`, `g++` and the matching binutils.
- `STOCK` is an unmodified sheng HyperOS 4.0.4.0.XNXCNXM stock boot image (96 MiB) or the matching full B-slot backup (192 MiB). The stock file's SHA-256 is `687e0ae27ee3bbc1ff7d747edb8d5ed125008cd6a6289dcb5345b94e970046d3`. The tool accepts only the reviewed inputs.
- `IPADOS_BOOT` is a local **v0 UniXNU boot image** with the tested gzip-wrapped 3,145,920-byte BootShim and firmware, plus its appended sheng DTB. A combined dual menu cannot serve as this donor. The tool checks both firmware and DTB digests. R3 requires the [qualified 32 MiB loader](r3-handoff.md). With the previous 2 MiB donor supply both `--uefi-fd "$FD"` and `--payload "$FAT"` to build and verify. Only the old shim and DTB are reused. An old donor alone is refused.
- `BUILD` is the UniXNU `out/sheng/ipados-27.0.1-24A446/sheng_ipados27` build directory. Use its `payload/payload.img` and matching `payload/payload.json`. `CORE` points to the UniXNU checkout for the alternative boot-image workflow.
- `OUTPUT` is a private directory outside the repository. Existing output files are rejected. Keep `TMPDIR` outside the repository too.

## Build

The runtime can be reused for later payloads as long as its digest still matches. Rebuild it after changing the menu source and review any digest drift.

```sh
python3 -B tools/dual-menu/menu.py runtime \
  --kshim "$KSHIM" --deps "$DEPS" --toolchain "$ARM_BIN" \
  --out "$OUTPUT/selector.bin"
```

Check a prelinked kernel or a complete `libShengSourceStorage.a` before packaging. The marker check looks for five strings produced by the dual UFS implementation and rejects legacy root diagnostics. It cannot certify the live partition table or prove every storage access is safe. A single `SourceStorage.o` lacks most of these strings.

```sh
python3 -B tools/dual-menu/menu.py check-kernel \
  --kernel "$BUILD/kernel/kernel.macho"
```

For an updated iPadOS payload, keep the tested firmware donor and replace the entire FAT with one from the new build. This also works when the kernel configuration changes. Compatibility between that kernel and firmware still needs device testing.

```sh
python3 -B tools/dual-menu/menu.py build \
  --kshim "$KSHIM" --stock-boot "$STOCK" --runtime "$OUTPUT/selector.bin" \
  --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --report "$BUILD/payload/payload.json" \
  --payload "$BUILD/payload/payload.img" --out "$OUTPUT/menu.img"
```

For historical self-contained donors only, remove the FD override. To take the FAT from the same new `IPADOS_BOOT` instead, replace `--payload "$BUILD/payload/payload.img"` with `--unixnu "$CORE"` in both commands. This path decodes `UNXNFAT1` and compares the result with the report. For a complete zero-padded B-slot image, use `--pad-to-slot` and a separate new output name. Neither form performs installation.

## Verify

```sh
python3 -B tools/dual-menu/menu.py verify \
  --kshim "$KSHIM" --stock-boot "$STOCK" \
  --ipados-boot "$IPADOS_BOOT" --uefi-fd "$FD" --report "$BUILD/payload/payload.json" \
  --payload "$BUILD/payload/payload.img" --image "$OUTPUT/menu.img"
```

Both build and verify compare the restored 47,643,136-byte Android kernel with stock, inspect all five manifest entries, check the firmware, menu runtime, DTB and padding, verify the KSHMLZ41 lengths and CRCs, check the decoded FAT and compare all eight EFI files byte for byte. The dual UFS checks run against the kernel in the actual FAT. The inner EFI configuration must contain only XNU, Restart and Power off, use `data-persist=2` and carry the exact boot arguments from the payload report. Extra install, erase, automatic reset and UFS benchmark options are rejected.

The two operating systems are the only selectable entries. The other manifest entries are the DTB, initrd and attached runtime. UEFI uses 64 KiB alignment to keep the DTB below the decompression window at kernel offset 56,623,104. The tested profile caps the menu at 184,549,376 bytes including the Android header. With the 4,096-byte header, 8-byte alignment and 396-byte manifest, the compressed initrd has at most 127,921,776 bytes. The compact FAT reserves 5 MiB and rounds up to an 8 MiB boundary between 136 and 176 MiB. Both the 179,306,496-byte content budget and the compressed limit apply.

## Host regression checks

```sh
cd tools/dual-menu
KSHIM_SOURCE="$KSHIM" STOCK_SAMPLE="$STOCK" MENU_SAMPLE="$OUTPUT/menu.img" \
  python3 -B -m unittest -v test_menu
```

Set `SHENG_V0_LEGACY` to the older approved v0 donor to test the explicit FD replacement and rejection paths. Omit all fixture variables to run only synthetic tests. The optional image test changes bytes in memory. It does not write to its inputs.

The host checks reproduced the 4 MiB K2 selector, verified an existing K2 full-slot image and an AS1 menu, then compared a fresh AS1 build with a K2 firmware donor carrying the same AS1 payload. Both routes produced the same unpadded menu. Fixed FAT timestamps can change the compressed bytes from an older build while preserving the EFI files. These tests cover image assembly. A newly built kernel still needs separate HyperOS timeout and iPadOS selection tests on hardware.
