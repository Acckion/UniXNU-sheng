# Xiaomi 13 to Xiaomi Pad 6S Pro 12.4

The original all-device index below remains tied to its original revision.
[RF02L](rf02l-store.md) separately compares the later 46ca35c phone tree
with the 24A446 tablet release. Both phone revisions pin AppleAuthStore 6721554.

This branch targets sheng on J820AP 24A446 with 16 GiB of memory and an existing separate darwin partition.

The [file index](fuxi-files.tsv) records the pinned upstream Git objects and a local reference for each. A matching file does not prove that the device uses that code. See [Apple services](apple-services.md) for the separate account, catalogue, synchronization and push acceptance gates.

## Scope and source history

This is the ipados27-dual branch of the [sheng fork](https://github.com/Acckion/UniXNU-sheng/tree/ipados27-dual). It combines the shared SM8550 work from [Kerfand/UniXNU-fuxi](https://github.com/Kerfand/UniXNU-fuxi/tree/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c) with the tablet at [698dc1a](https://github.com/UniXNU/UniXNU-sheng/tree/698dc1a5cccd17b966b98baf5c7697938208160d). The last three changes between [5449614 and 6f0cb0d](https://github.com/Kerfand/UniXNU-fuxi/compare/5449614749f2d9ea230fdf8d51f4c715a8a56bfe...6f0cb0da31890bd6b0b8b56804c2adaed4c3002c) cover the graphics notes, license and port record. Driver pins stayed the same.

[check-fuxi-port.py](../scripts/check-fuxi-port.py) validates the reference tree ID, all **291 paths**, 21 gitlinks, 30 XNU patches and the selected tablet components. It compares the exact patch order, gitlinks, blob identities and clean reverse application of previously integrated changes. File counts include tests and metadata.

| Index tag | Meaning |
| --- | --- |
| same, same-pin | Identical bytes or an identical selected component revision. Some were already present. |
| included, later-pin | The change passes reverse application or a reviewed newer revision is used. |
| adapted, tablet | A board-specific translation or a local source in the same area. The local reference identifies the implementation to inspect. |
| partial | A subset of the reference behavior. |
| stock-services | Apple's operating system handles the corresponding service. The reference override is absent. |
| excluded | Omitted changes, including phone authorization helpers, alternate foreground privileges and sandbox exceptions. |
| phone-only, unavailable | No matching tablet hardware, ABI or working implementation in this target. |
| test-source, metadata, phone-evidence | Comparison material only. Phone results never count toward tablet acceptance. |

## Driver decisions

| Xiaomi 13 component | Tablet implementation | Host evidence and remaining work |
| --- | --- | --- |
| ArmCpu, AppleKeyStoreState, NativeIOA2Audio | Same core revisions | The OS resolves all three. Soft lock and software keys have different guarantees from Apple hardware. Test sound and state after reboot. |
| Ath12kWifi, QcaBluetooth, ShengHidInput, ShengUfs | Same device revisions | [Station and AWDL](tablet-network.md), board input, shared supplies and the independent UFS window have separate tests. |
| QcomDwc3, QcomIris | Updated to 7a21e1b4 and 3944d594 | USB host guard and role tests passed. See the video fixture note below. Test USB pairing and real video on the tablet. |
| Adreno740, GopFramebuffer | 9bf91609 and 526b52c1 | Later than fuxi. CPU-table replay already applies. The tablet keeps its dual-panel timing and pixel format. |
| NativeMetal | Core at 6e484f52, isolated runtime at 19d7e705 | [GPU policy](tablet-gpu.md) and [texture and compiler checks](tablet-graphics.md). No measured FPS, temperature or battery gain on R1. |
| FuxiFtsTouch, QcomDsiDcsDisplay | ShengNovatekTouch and the sheng dual DSI path | K2 short taps and B1 fade restore retained. The tablet has a keyboard cover and two backlight channels. Do not use the phone canvas, touch map or OLED voltage commands. |
| QcomCs35l41Audio | Tablet AudioReach path, audio=4 | Board-specific speaker and microphone routing. Host tests cover DMA timing and control. Verify speaker output, microphone permission and Bluetooth audio separately. |
| QcomQshSensors | Same 6fd63289 source pin, portable clients only | [RF01 motion](rf01-motion.md) uses the tablet DSP transport. Six-pose rotation, level and compass still require device acceptance. |
| FuxiCamera, QcomPmicFlash, QcomPmicHaptics | No verified 24A446 sheng service | Phone sensors, actuator, power rails and V57AP overlay are unsuitable. A camera probe and the tablet UVC source do not provide a working camera on this profile. |
| QcomSdx70Baseband | Wi-Fi tablet | No cellular modem, telephony, GNSS modem service or eSIM activation. |
| AppleAuthStore | [RF02L native subset](rf02l-store.md) | The owner program links the new library. Stock account services remain responsible for authentication. The metadata client is a separate build. |

## Kernel, clocks and memory

The [ordered series](../patches/ipados27-dual/series) contains identical AMP, Edge matrix, CCIDX, Prime, overhead removal and memory exclusion changes. Prime reservation now requires GPU busy of at least 250 per thousand. CPU idle, PSCI idle, pager release, entitlement reporting and fatal handling of decryption failures are already in the assembled tree. For Jetsam, keep the 256 MiB lower bound and omit the extra trace. The 24 MHz kernel clock derives from the 19.2 MHz counter. User time follows XNU's clock trap. The release carries no replacement signed time page. Audio timing is checked at both frequencies.

AS1 through R17 used a 4.75 GiB window. [R18A](r18-monitoring.md) adopts the [fuxi handoff fields](https://github.com/Kerfand/UniXNU-fuxi/blob/911327155c262359f58d28c087629714cbea505e/board.toml#L272-L279) with the sheng 16 GiB firmware map and a fixed 10 GiB XNU window. Both tables hold 64 entries. XNU can exclude holes. Neither XNU nor the GPU probe claims the outside entries on this build. Keep the audio, display and FastRPC DMA owners intact.

The board retains the charger hardware, thermal and voltage limits. The notification filter skips small repetitive adapter-voltage changes. A 30-sample replay retained 30 status refreshes and reduced notifications to two. Real charge current and temperature still require measurement. The phone's 67 W adapter class and role requests are not tablet charging settings.

## Platform service and audio

R7 uses the [fuxi probe](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0d/package/SoftwareAesProbe.cpp)
with the sheng entry point. Its blob matches the earlier 5449614 reference.
The bundled [NativeAES source](https://github.com/UniXNU/SoftwareAES/blob/85f57eb/NativeAES.cpp)
and [license](../package/SoftwareAES/LICENSE) are from UniXNU/SoftwareAES 85f57eb.
The device uses the J820AP method table and the existing system implementation for software keys only.
No phone class addresses, hardware selectors or credentials are provided.
Registration cleared a busy registry service in the R7 sample. USB and audio still require separate checks.
See [R7 observations](r1-build.md#r7-platform-service).
R18A reports an unsupported Image4 proposal as an error after the permission check. It retains the J820AP software-only implementation. The service cannot issue hardware-backed material on this tablet.

R8 adopts the [fuxi audio profile selection](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0d/os-profiles/ios-27.0.1-24A446-v57ap/profile.toml#L74-L79).
The phone selects 8023. The matching 24A446 J820AP device tree selects
2029. The tablet image contains more than one VAD graph, so testing
whether a graph exists alone would not identify the board. Use the
stock tablet identifier in the generated product audio node. Retain the
sheng DSP, routing and amplifier protection. The [R8 release check](r1-build.md#r8-audio-and-wake)
verifies the packed tree before the physical volume and playback tests.

## R9I observations

R9 follows the [fuxi USB load order](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0d/package/UsbProbe.cpp#L46-L56)
for AppleUSBDeviceMux. The sheng role worker retries an early device power
request while the host is attached. It leaves descriptors to the system,
retains the sheng host and peripheral paths, and never initiates pairing.
The mux load succeeded on this tablet. The last request still returned
`kIOPMNotYetInitialized`. None of the four watched properties were found
on the controller. No host-side enumeration occurred.

The AID2029 speaker graph in 24A446 uses eight channels at 48 kHz. The
tablet path downmixes the four HF and LF pairs to stereo and limits the
first playback test to one eighth digital peak. The DSP and amplifier
protection remain in place. A buffer lookup and a control request occurred
but speaker starts and writes stayed at zero. These are IOAudio2 callbacks.
The legacy service column labels do not measure user-client opens on this
path. Inspect the [power trace](tablet-input.md#r9-power-activity) separately.

## Sensors, wake and display

RF01 builds the shared sensor clients into the HID path and uses the existing tablet QRTR, sensor registry and DSP. The separate phone transport stays off. The [test matrix](rf01-motion.md#device-acceptance) distinguishes sensor discovery, iPadOS delivery and app readings. This integration keeps driver brightness control off.

The read-only light observer is off by default. A diagnostic profile can set `qsh-ro=1` with `als` absent or zero. It waits for the existing DSP to advertise service 400, then requests ambient_light through QRTR using APSS and NO_WAKEUP. It does not start the DSP, TFTP or FastRPC, register a phone HID service, inject events or write the backlight. A subscription request alone is inconclusive. Confirm state 6 and a rising sample count under changed light. Host tests check target guards, lookup, loss and reconnection. No released gesture or sensor behavior depends on this observer.

The [K2 power key](tablet-input.md) and paired B1 control must survive repeated 6-second sleep intervals. Check brightness before and after wake. Keep power-key handling distinct from the optional phone passcode and gesture controls. The physical-key replay covers holds, combinations and randomized press/release races. The foreground switcher and Stage Manager remain independent device checks.

## USB and media

The tablet uses its own 24A446 ABI, USB roles and paths. The Iris build selects the same firmware interface as the updated driver. The unmodified upstream video test still expects UBWC data for linear AV1 output. It conflicts with the current firmware packet and the session test. [check-tablet-io.py](../scripts/check-tablet-io.py) checks the pin, runs the tests from a disposable export and checks the corrected linear case there. Use `--original-fixture` to reproduce the known failure. No submodule test was edited. The adjusted run covers H.264, HEVC, VP9 and AV1 decode, H.264 and HEVC encode, error and concurrent session cases. Host packets cannot demonstrate actual hardware decode, encoding or app playback.

## Integrated artifacts and source boundaries

The [build procedure](r1-build.md) combines the tablet kernel, native graphics, verified local runtime, unchanged same-device root policy and Data seed, [the R3 loader](r3-handoff.md) and [two-entry selector](dual-menu.md). The fuxi single-system image writer, debug shell, credential assistant, APNs credential import and V57AP trust material are excluded. For diagnostics use the unprivileged [self-check](tablet-selfcheck.md) and local [service sample reducer](../scripts/check-service-sample.py). The build scripts never invoke a tablet partition writer.

The source index is pinned to the [BSD-2-Clause-Patent fuxi license](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/LICENSE), identical to [LICENSE](../LICENSE). Notes in individual files name the original 5449614 import point where applicable. The six copied station and AWDL header or test blobs retain the original source content. The NativeMetal helpers are taken from the phone builder, the station state and hardware integration are tablet code, and local runtime patches are listed in [tablet-gpu.md](tablet-gpu.md). The menu is a separate [GPL-3.0 tool](../tools/dual-menu/COPYING). Consult the notices in [the brightness adapter](../scripts/appsync/LICENSE), the affected XNU files and each submodule before redistribution. This checkout contains no new private operating system, account, donor or firmware image.

## Update after R1 packaging

The [next fuxi change](https://github.com/Kerfand/UniXNU-fuxi/compare/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c...1db980a45803c54760f8025ae3180f9816639a1a) adds four lines to README.md. It leaves all driver pins intact. The two referenced queue implementations are available in a [separate, guarded host trial](tablet-ufs-queue.md). The tablet R1 image still uses its original four-run read and single-run write path.
