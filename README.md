# Xiaomi Pad 6S Pro 12.4 · iPadOS 27 dual boot

[中文](README.zh-CN.md)

<!-- sheng vs fuxi: keep the tablet dual-boot guide here. The phone image layout is incompatible with the sheng darwin partition. -->

**ipados27-dual** is for a Wi-Fi Xiaomi Pad 6S Pro 12.4 with a separate `darwin` partition. Its B-slot menu starts iPadOS 27 after five seconds. To start HyperOS, select **Android** with Volume Up and confirm with Power. The [earlier R3 builds](docs/r3-handoff.md) used the wrong Data volume identity. Never install those images.

| Need | Start here |
| --- | --- |
| Locate scripts and tests | [Project layout and offline checks](docs/project-layout.md) · [Test runner](scripts/check-tablet-suite.py) |
| Choose graphics features | [Cumulative profiles](patches/tablet-gpu/series.toml) · Use `SHENG_GRAPHICS_PROFILE=transitions` for R26E. Existing flag sets remain supported. |
| What changed from Xiaomi 13 | [58bfdad alignment](docs/fuxi-port.md) · [290 paths](docs/fuxi-files.tsv) · [1,194 driver files](docs/fuxi-driver-files.tsv) |
| Reproduce the build | [Local build and limits](docs/r1-build.md) · [Dual menu](docs/dual-menu.md) |
| Check drivers | [GPU](docs/tablet-gpu.md) · [Graphics](docs/tablet-graphics.md) · [Input](docs/tablet-input.md) · [Wi-Fi](docs/tablet-network.md) |
| Check manual brightness | [System control, B1 wake restore and paired panel drivers](docs/tablet-input.md#manual-brightness) |
| Check rotation | [USB-down portrait, sensor axes and AssistiveTouch](docs/rf01-motion.md#panel-and-sensor-axes) |
| Test services | [Apple Account, App Store, iCloud and APNs](docs/apple-services.md) · [Boot self-check](docs/tablet-selfcheck.md) |

The stock Apple service paths are included. Apple Account sign-in with two-factor authentication persists across reboot, a free App Store app completes purchase, download, installation and launch, and Photos iCloud sync is verified. [Apple services](docs/apple-services.md) also covers AppSync, protected-app FairPlay decryption, the Health device-to-device encryption limitation, and the remaining iCloud and APNs checks. No system image, account credential or board identity is published.

**Use the dual build guide on this branch.** The inherited text below documents the upstream macOS target. Its package workflow, single-system installation and formatting directions do not apply to the dual layout. Never write an iPadOS image to Android userdata.

## Version notes

[R26E transitions](docs/r26e-transitions.md) · [R26D portrait](docs/r26d-portrait.md) · [R26 interaction](docs/r26-interaction.md) · [R25 compositor](docs/r25-compositor.md) · [R24](docs/r24-device.md) · [R23](docs/r23-device.md) · [R22](docs/r22-on-device.md) · [R21](docs/r21-query.md) · [R20](docs/r20-performance.md)

<details>
<summary>R5 through R19 notes</summary>

**R19** is an offline [graphics and monitoring candidate](docs/r19-monitoring.md) for the 16 GiB model. It covers the upper internal scanout slots, caches a validated two-layer resource plan and reduces descriptor and Metal retirement allocations. The fixed 10 GiB handoff remains. Boot, lock-screen stability and frame time changes need device tests.

**R18A** targets the 16 GiB sheng only. [Memory and telemetry](docs/r18-monitoring.md) covers the fixed 10 GiB window, 10,072.5 MiB in managed pages, USB and recovery diagnostics, and the unsupported platform request behind the observed panic. The outside table remains informational. R17's 200 ms GPU boost and the R16 panel profile are unchanged.

**R17** extends the [GPU input boost](docs/r1-build.md#r17-gpu-input-window) from 100 to 200 ms for swipe and scroll animations. The R16 panel profile, clock ceiling and thermal limits stay in place. The host test measures governor decisions only.

**R16** adds the [internal display profile](docs/r1-build.md#r16-internal-display). The panel is 294 ppi with 66 px corners at 2×. Both visual quality values follow the stock M5 tablet. App resources can fall back to iPad16,5. The primary model, graphics runtime and memory window are unchanged.

**R15** booted on sheng. [On-device checks](docs/r1-build.md#r15-device-results) confirmed resizable or side-by-side windows and the Apple Pencil settings page. The touch driver still filters stylus reports. AirDrop found no recipient in either direction. Automatic brightness remains on hold.

**R14** uses the [13-inch M5 Wi-Fi display profile, system light sensor and AWDL](docs/r1-build.md#r14-tablet-integration). The driver reports light samples and leaves brightness to iPadOS. The boot menu still defaults to iPadOS after five seconds. Check automatic brightness, Bluetooth discovery and AirDrop separately on hardware.

**R13** adds [Bluetooth discovery pacing, ambient brightness, USB-C display detection and guarded suspend](docs/r1-build.md#r13-hardware-checks). Display output and boot-core power collapse are outside this build. The menu still defaults to iPadOS after five seconds.

**R12** restored USB enumeration and trusted reconnection in device testing. AirPods paired in pairing mode. One USB reboot stalled. [Board service policy](docs/r1-build.md#r12-usb-comparison) keeps A2 unavailable. Select Android with volume up and power.

**R10** restored reliable short presses for sleep and wake, the volume slider and hardware volume buttons in testing. The speaker sounded quiet. After cable reconnection the host still saw no iPad. Wi-Fi joined at startup and showed intermittent scan errors.

**R8** uses the [J820AP audio profile and combined button path](docs/r1-build.md#r8-audio-and-wake). The entire 192 MiB B-slot image matched the readback. Assess volume control, speaker output and short-tap wake separately.

**R7** reached iPadOS after a verified B-slot install. The [registry and audio checks](docs/r1-build.md#r7-platform-service) confirmed a quiet registry and a published speaker. Volume remained unavailable, the Mac saw no iPad interface and wake needed repeated presses.

**R6** enables the [two-layer display path](docs/r1-build.md#r6-display). The tablet reached iPadOS. The user could scroll, change brightness and take screenshots. The display latched 11,315 direct frames with zero CPU copies. R5 had 1,312 CPU copies with no direct frames. These cumulative counts do not measure scrolling frame rate. USB enumeration, speaker output, volume control and the App Switcher are still open.

**R5** fixes a [J820AP audio binding mismatch](docs/r1-build.md#r5-audio) on the 1 TB sheng. The R4 menu reached a complete lock screen on one attempt and stopped in a kernel pointer authentication fault on another. The R4 and R4D audio thunks point into IOAVFamily. Keep those images for diagnosis only.

The [paired R5 build](docs/r1-build.md#compare-with-installed-r4) keeps the R4 runtime files, trust bundle, root policy and Data seed. Use the same private seed for the kernel build and EFI. The build checks 197 virtual methods and all 46 audio calls in the actual menu. A full 192 MiB R5 readback matched. R5 reached the lock screen and accepted touch input. Sound, USB and wake need separate observations.

</details>

<details>
<summary>Upstream macOS 27.3 single-system reference</summary>

## Upstream macOS reference

Part of [UniXNU](https://github.com/UniXNU/UniXNU). Xiaomi Pad 6S Pro 12.4 (`sheng`, SM8550), based on [UniXNU-sm8550-common](https://github.com/UniXNU/UniXNU-sm8550-common).

Target: **macOS 27.3 (`26C5035r`)** (16K CPU / 4K GPU hybrid, `NativeMetal`).
The iPadOS 27 dual-boot path is documented at the top of this page.

## Status (macOS 27.3)

| Feature | Status | Details |
| --- | --- | --- |
| CPU | ✅ Working | SM8550 8-core, 16K/4K hybrid, Edge, DVFS, DDR BCM, thermal |
| GPU | ✅ Working | Adreno 740 (`NativeMetal`), DCVS, LLCC |
| Internal Display | ✅ Working | 120 Hz dual-DSI, DPU 9.0 UBWC 4.0 scanout, HW VSync, backlight |
| External Display | ✅ Working | USB-C DP Alt-Mode, DPU 9.0 UBWC 4.0, HW VSync, hotplug |
| Video Decode | ✅ Working | `QcomIris` + VideoToolbox HW decode (H.264 / HEVC / VP9 / AV1) |
| Storage | ✅ Working | Native UFS root, persistent APFS Data |
| Touch | ✅ Working | Novatek SPI touch, palm rejection, wake recovery |
| Keyboard & Input | ✅ Working | Pogo cover, trackpad, backlight, lid Hall, USB/BT keyboards & mice |
| USB-C & OTG | ✅ Working | DWC3 Device + xHCI Host/OTG (drives, docks, hubs), UCSI, PS5169 |
| Wi-Fi & Net | ✅ Working | WCN7850 2.4/5 GHz, AWDL, USB Ethernet |
| AirDrop | ✅ Working | Everyone only |
| Bluetooth | ✅ Working | WCN7850 HCI, audio & HID |
| Audio & Mic | ✅ Working | 8-speaker Dolby/CS35L43 HAL, 4-mic SoundWire |
| Battery & Charge | ✅ Working | Dual-gauge, PD/MiPPS, official thermal & bypass, pogo coordination |
| Sleep & Wake | ✅ Working | Display standby, lid/power-button sleep & wake, core PSCI wait |
| Ambient Light | ✅ Working | QMI/SNS ALS auto-brightness |
| Fingerprint | ✅ Working | FPC1020 TA, `Xiaomi Fingerprint.app`, `sudo` PAM (owner TAs) |
| Buttons & LED | ✅ Working | Power/volume keys, status LED |
| Camera | ✅ Working | Virtual UVC 1.1 (`QcomCamera` via `cam=1`) |
| Apple Services | ✅ Working | Apple ID, Mac App Store, AirPlay, Apple Music |

## Setup, CI Build, and Flashing

### 1. Fork and Pin Release

Fork [UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng). You **must** run CI from the **`v1.0.1`** Release tag (`main` is still a work in progress and is not ready to flash).

> **Note for `v1.0.1+`**: [configs/companion-pins.toml](configs/companion-pins.toml) pins `UniXNU`, `NativeMetal`, and `uefi-sheng` automatically, so leave `unixnu_ref` and `nativemetal_ref` empty. (For historical `v1.0.0`, manually set `unixnu_ref=24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`.)

### 2. Account, Seed, and Data Size

- **Username / Password**: Default admin is `unixnu` (auto-login, OOBE skipped). Set GitHub Secret `UNIXNU_LAB_PASSWORD` (defaults to `password`; change after login). Local builds accept `--user NAME:PASSWORD` in `make-macos-data-seed.py`.
- **Seed (optional)**: Input `unique_chip_id` or Secret `UNIXNU_UNIQUE_CHIP_ID` (8 hex digits, default `00000001`). Fresh Data initialization (`aks-data-identity=2`) generates a unique AKS ID per device, while normal boots/upgrades default to `aks-data-identity=1` to preserve existing keychains and Apple ID logins; a custom seed also sets unique Wi-Fi/BT MACs.
- **Data Size (`data_size_gib`)**: Default `210` GiB (`215` GiB on iPadOS 27). Set `data_size_gib` for dual-boot or partitions under 210 GiB (used when `init_data=true`).

### 3. Optional Proprietary Files

- **Apple Music FairPlay (optional)**: Works via `MusicBridge` (EME) out of the box. For native FairPlay, extract `libCoreFP.so`, `libFPDIFor3P.so`, `libCoreADI.so`, `libCoreLSKD.so`, and `libstoreapi.so` from an `arm64-v8a` Android Apple Music APK to `/private/var/db/unixnu-corefp/lib/` on the tablet and reload `org.unixnu.corefp-helper`.

### 4. Official Apple IPSW and Root Image (First Install)

1. Download Apple's `UniversalMac_27.3_26C5035r_Restore.ipsw` (URL in `UniXNU/profiles/os/macos-27.3-26C5035r/profile.toml`).
2. Partition per the [dual-system guide](https://unixnu.com/porting/dual-system-partition) (or dedicate `userdata`).
3. Check out `UniXNU` at the commit pinned in `configs/companion-pins.toml` (for `v1.0.0`, `24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`) and build `userdata-root.img`:

```sh
./unixnu build userdata -D ../UniXNU-sheng --os macos-27 --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw --dry-run
./unixnu build userdata -D ../UniXNU-sheng --os macos-27 --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
```

### 5. Run CI

In your fork: **Actions -> `package` -> Run workflow**, pick tag **`v1.0.1`** (do not use `main`, which is still a work in progress and not ready to flash), leave `unixnu_ref` and `nativemetal_ref` empty (pinned automatically by `configs/companion-pins.toml`; historical `v1.0.0` requires `unixnu_ref=24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`), and set `os=macos`, `page_size=16k`, `ram` (`8gb`/`12gb`/`16gb`/`all`), `init_data=true`, and `data_size_gib` if needed. Download `images-macos-16k-*` (and optionally back up `installation-seed-macos-16k`).

### 6. Flash (Match RAM SKU)

```sh
# First install: flash root image
fastboot flash userdata out/sheng/macos-27.3-26C5035r/sheng_macos/userdata/userdata-root.img
fastboot reboot bootloader

# Pick boot-8gb.img / boot-12gb.img / boot-16gb.img matching your RAM SKU
fastboot boot boot-8gb.img
# Or flash active slot (boot_a / boot_b)
fastboot flash boot_a boot-8gb.img
```

</details>

## Record and License

See [porting.toml](porting.toml) for subsystem records. Licensed under [BSD-2-Clause-Patent](LICENSE).
