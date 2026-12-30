# Apple services on sheng

This guide covers the dual-boot **iPadOS 27.0.1 (24A446)** profile for Xiaomi Pad 6S Pro 12.4. The profile uses the OS account and installation services. **Apple Account sign-in, App Store browsing and installation, iCloud sync and APNs delivery each await a device result on this build.**

## What this image selects

- The [24A446 override](../board.toml#L363-L366) sets `apple_auth_compat=false` and `appsync=false`. The shared board defaults differ. Check the resolved target. The [runtime builder](../scripts/tablet_runtime.py#L80-L90) rejects either option being enabled and accepts no external trust cache. It requires an existing Data seed and packages the [B1 display adapter](tablet-input.md#manual-brightness) separately. Verify the seed matches this OS build. This target has no dependency on the former compatibility volume or its libraries.
- [Boot policy](../package/BootWatchdogPolicy.c#L95-L103) uses `lite=0` and `disable-watchdogd=1` from the [board arguments](../board.toml#L91). The board excludes `com.apple.CommCenter`, `com.apple.cameracaptured`, `com.apple.ReportMemoryException` and `com.apple.watchdogd`. The optional `svc` levels only apply [inside lean mode](../package/BootWatchdogPolicy.c#L215-L227). With that list inactive, jobs such as `amsengagementd`, `adid` and `identityservicesd` follow the OS launch rules. They can remain idle until requested.
- [BoardClock](../package/BoardClock.cpp#L140-L161) uses `board-clock=8` for a temporary UTC estimate. The [in-memory clock](../package/ShengUtcAnchor.h) accepts an initial `epoch` within three days **after the platform floor**, advances it with elapsed time and accepts later system corrections. The [floor](https://github.com/UniXNU/ArmDTPlatform/blob/8491e9868afb0571385a875a9c1a4cb3f0dadd18/ArmDTPlatform.cpp#L119-L129) derives from the kernel build time minus one day. Those bounds cannot detect an old image booted weeks later. If the hint is missing or invalid, the platform can fall back to its floor. Any in-memory correction expires on restart. Mode 8 leaves the shared hardware clock untouched.

## Which Xiaomi 13 findings transfer

| Source | Applicable check on sheng |
| --- | --- |
| Kerfand fuxi [job policy](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/BootWatchdogPolicy.c#L29-L81) and [clock sample](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/BoardClock.cpp#L233-L245) | Both boards separate optional job restrictions from hardware exclusions. Keep the tablet's own exclusions. The fuxi counter measures elapsed time. Check calendar UTC independently. |
| [Standalone fuxi seed helper](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/scripts/prepare-fuxi-data-seed.py#L156-L170) | It creates five parents below `/private/var/mobile/Containers` before handling setup. Check just the existence and ownership of `Data/Application`, `Data/InternalDaemon`, `Data/PluginKitPlugin`, `Shared/AppGroup` and `Temp` if container creation fails. Leave app directories to the OS. |
| [fuxi runtime builder](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/scripts/build-fuxi-runtime.py#L683-L694) and [common seed generator](https://github.com/UniXNU/UniXNU/blob/e839161d2405ef2fcb4bea26ba72e6203aabc1bf/scripts/make-data-seed.py#L56-L88) | The builder calls the common generator when a new seed is needed. That implementation does not explicitly create all five parents. Check the actual volume before proposing a change. Skipping initial setup alone establishes nothing about container readiness. |
| [fuxi JetPackCache report](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/porting.toml#L211-L217) | The report concerns a blank page on **reopen** following an initial success. Compare first launch and reopen. For a first-launch connection error, check time, network and service activation first. Preserve the existing cache. |

### What the public reports establish

Kerfand's [earlier README](https://github.com/Kerfand/UniXNU-fuxi/blob/60e891c2bfe7d5ff06490bdca7dd083435b7a50a/README.md#L33) reports login, App Store installation and push. Its [later profile](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/board.toml#L247-L263) selects [AppleAuthStore 6721554](https://github.com/UniXNU/AppleAuthStore/blob/6721554e9f47249c95f2895f1f7b8e636168aee5/README.md). The [builder](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/scripts/build-fuxi-runtime.py#L729-L744) conditionally packages it and [merges launch jobs](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/scripts/build-fuxi-runtime.py#L776-L819). The [porting record](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/porting.toml#L217) still lists device verification as pending. Selection and packaging leave runtime activation and service results open.

A [separate Mrioosts Xiaomi 13 report](https://github.com/UniXNU/UniXNU/blob/fed8ee0afac76b60b02ef549c244bc39ec4dc63c/docs/zh/devices/fuxi-mrioosts.md#L894-L924) records Apple ID and iCloud sign-in on `fb51eee` and one App Store download and installation on `3adb9fd`. The [underlying record](https://github.com/Mrioosts/UniXNU-fuxi/blob/6e245120f90bed401f227e66363beb33864ff981/porting.toml#L173) leaves iCloud sync and APNs delivery pending. These reports do not demonstrate a repeatable path from fresh sign-in through a new acquisition, installation and relaunch after reboot on one stock-service build.

### Service coverage

AppleAuthStore describes compatibility across the following areas. On sheng the matching user features go through **existing OS services**. The names below are candidates for checking activation in 24A446. They do not imply one-to-one implementation equivalence or a requirement that every process run continuously.

| Feature | Native sheng observation points | Evidence still needed |
| --- | --- | --- |
| Apple ID and iCloud sign-in | Settings, `accountsd`, `akd`, `appleaccountd`, `adid` | Verification completed when requested and session retained after reboot |
| App Store access and app acquisition | `AppStore`, `appstorecomponentsd`, `amsengagementd`, `appstored`, then `installd` for installation | Catalogue, Media & Purchases, acquisition, download, install and launch separately |
| iCloud services | `cloudd` and the selected app, `bird` for iCloud Drive | A change each way in the same data category |
| APNs registration and delivery | `apsd` and a receiving app | A known remote event received in the background, while locked and after restart |

## Existing account state

`data-persist=2` keeps the same Data volume. Replacing the boot image or changing a new seed leaves existing local preferences, app registrations and cached account status in place. A previously displayed account can still need reauthentication. Check Settings and Media & Purchases separately. Record whether each session was already present. An inherited session cannot validate fresh sign-in.

Keep a verified backup of important data and the matching prior build before a transition. A boot rollback cannot undo a data migration. No transfer from older add-on storage into the OS account store has been verified. Keep account storage on its original device and leave its files under OS management. Avoid deleting containers, importing account databases or signing out to force a fresh test. If prompted, use the normal Settings flow privately. Before any deliberate sign-out, [check for unsynced changes](https://support.apple.com/en-us/104958) on another trusted device. Stop if there is a risk of losing local work.

## Acceptance order

1. **Check the package.** Inspect [`tablet-runtime.json`](../scripts/tablet_runtime.py#L192-L196) for `build=24A446`, `account_services=stock`, `installer=stock` and a staged display adapter. Compare `xpc/launchd.plist` with the original OS table after the [core merge](https://github.com/UniXNU/UniXNU/blob/e839161d2405ef2fcb4bea26ba72e6203aabc1bf/scripts/build-boot-runtime.py#L215-L266). Check job uniqueness, executable paths and declared Mach services. Distinguish a missing job, a disabled job, an idle job and a repeated exit.
2. **Check the device prerequisites.** In [BootLog](../package/BootLog.c#L914-L925), stage 5 for `[staged apps union]` means the mounted application view passed its probes. Stage 5 for `[cryptex os]` means the WebKit extension was visible. Check UTC against a reliable reference at boot, after joining Wi-Fi, after wake and after restart. Confirm the time zone and allow `timed` to correct the clock. Check [service status](https://www.apple.com/support/systemstatus/) and [connectivity](https://support.apple.com/en-us/108093) before interpreting account errors.
3. **Browse first.** Keep the current sign-in state, region and language. Open Today, search for an available app, open its product page and reopen the store. Record the first failing page, missing text or artwork, and whether the failure repeats. If only reopening fails, check container readiness and cache-related error categories.
4. **Check Apple Account.** Use [Settings](https://support.apple.com/en-us/111001) and complete any requested verification privately. Check Media & Purchases independently. Restart normally and confirm both states again. Stop on an unexpected account or recovery prompt.
5. **Test an authorized free acquisition separately.** Follow the [App Store flow](https://support.apple.com/guide/ipad/get-apps-ipad9b4cea76/ipados). Distinguish a new Get action from a redownload. Record authorization, download completion, installation, first launch and launch after reboot separately. Stop on any unexpected charge.
6. **Check iCloud Notes.** Enable [iCloud Notes](https://support.apple.com/guide/icloud/set-up-notes-mm8685520792/icloud) on two controlled devices. Create a disposable note in the iCloud folder on sheng. After it appears on the other device, edit it there. Verify that edit returns to sheng. Record each delay. This test covers Notes only.
7. **Check remote notifications.** Confirm permissions, Focus, scheduled delivery and [APNs connectivity](https://support.apple.com/en-us/102266). Trigger a known remote event for a supported app in each state in the table. Verify that the alert arrives before opening the app. Log each trial separately. Local alerts and refreshes on app launch cannot establish remote delivery.

Keep reports to build, test state, elapsed time, service name, numeric error category and pass, fail or untested. Exclude personal data, identifiers, account details, notification content and raw diagnostic archives.

## R1 artifact checks

The release checker decodes the Android menu, extracts its compact EFI filesystem, compares its eight files and rechecks the system volume against the actual runtime archive. Its reference is the tablet's own 24A446 J820AP system. The following are host results from that check.

| Surface | R1 checks | Boundary |
| --- | --- | --- |
| Network and time | Eight jobs. `nehelper` owns `com.apple.networkd_privileged`, with `networkserviceproxy`, DNS, Trust and time services present. Station MTU and reconnect paths have host coverage. | Program presence does not prove DNS, TLS, clock synchronization or a usable route after wake. |
| Apple Account | Seven jobs including accountsd, akd, adid, appleaccountd, securityd and mobileactivationd. AuthKit, AuthKitUI and AKSecondFactorAlert are present. The build preserves the previous device tree identity, Data seed and root policy. | The key store is software backed. The existing no-passcode profile remains in place. Account state, device eligibility, keychain persistence, two-factor completion and ADI provisioning remain unknown. |
| App Store | AppStore executable plus ten jobs including appstored, itunesstored, appstorecomponentsd, jetpackassetd, amsaccountsd, amsengagementd and installation services. The built-in AMS resource measures 1,895,682 bytes. | The sealed resource is not the downloaded JetPack cache. A cache denial, service failure or invalid network response can present similar symptoms. No sandbox grant or third-party authorization is supplied. |
| iCloud | Eleven jobs including cloudd, bird, file providers, photo, contacts and calendar services. CloudKit and nine system application entry points across the four feature groups were checked. | Test a temporary note, small document, picture, contact and calendar event in both directions. Reboot and confirm they remain. Keychain sync, backup and restoration, Find My and Family Sharing each need separate eligibility and data checks. |
| Push | apsd, usernotificationsd and identityservicesd are present. The OS retains its push client and service declarations. | A real app needs its own permission, registration and working transport. Observe remote events in foreground, background, lock screen, after a Wi-Fi reconnect and after reboot. A local notification cannot establish APNs delivery. Check iMessage and FaceTime separately. |
| Other prerequisites | Five jobs for backup, family, Find My and messaging, and six for UI, permissions, launch and scheduling. | These declarations only establish that the identified OS jobs remain present. |

The final cache has **717 jobs**. All 715 original records remain. Only the Bluetooth job and the icon renderer environment differ in the permitted fields. The two new jobs are the Wi-Fi supplicant and mobile self-check. The checker examines 50 selected native jobs, 26 named XPC endpoints, 13 frameworks, nine apps, the system two-factor UI and the asset resource. It rejects a second provider claiming a stock endpoint. No check reports account credentials.

[The phone's pinned AppleAuthStore](https://github.com/UniXNU/AppleAuthStore/tree/6721554e9f47249c95f2895f1f7b8e636168aee5) is a different runtime. The phone assistant includes credential handling and a device-signing relay. R1 retains Apple's normal account, application and push authorization. It does not use another device's credentials, override attestation or grant additional sandbox access. The previous unknown error after password entry and `ADIProvisioningEnd -43004` remain unresolved. A phase name or failure code on its own cannot distinguish a server-side rejection from a local persistence error. Do not treat an untested experimental boot as a trusted system for sensitive accounts.

## Private troubleshooting

Use a short, locally reviewed newline-delimited JSON log export. The [reducer](../scripts/checks/check-service-sample.py) accepts standard input only and has no device commands. Keep exported logs private.

```sh
python3 -B scripts/checks/check-service-sample.py --out "$OUT/counts.json" < "$INPUT_NDJSON"
python3 -B tests/dual/test_service_sample.py
```

It counts fixed process names and known event categories. Only sheng-selfcheck can supply its eight path status bits. It emits no input strings, tokens, URLs, paths or timestamps. Missing events, redaction and subsystems with no log lines stay inconclusive. A visible container parent means only that the observer saw that parent. The observer does not inspect private app contents, attempt to access a protected resource or change permissions.

After browsing, test sign-in privately, confirm any two-factor prompt and verify state across a reboot. Then install an authorized free app and check a later normal update when available. Complete the iCloud and APNs checks separately. Test one change at a time so a network outage does not get recorded as an authentication failure.
