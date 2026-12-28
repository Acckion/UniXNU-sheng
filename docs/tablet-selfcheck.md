# sheng boot self-check

This tool adapts the [fuxi self-check](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/fuxi-selfcheck.m)
and its [launch job](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/org.unixnu.fuxi-selfcheck.plist)
to sheng on iPadOS 27. The implementation retains the BSD-2-Clause-Patent
license. Include [the license text](../scripts/tablet-selfcheck/LICENSE.txt)
with distributions.

## Build and stage

Run the following from the device checkout on a Mac with Xcode and the
iPhoneOS SDK. The optional test uses the macOS SDK.

```sh
python3 -B scripts/tablet-selfcheck/build.py --test
```

The builder prints the staged paths and SHA-256 hashes. Pass `--out`
with a new or empty directory to select a staging location. It verifies
the plist, arm64e CPU subtype, iOS 27.0 deployment target, 16 KiB segment
alignment and expected API imports. The host replay supplies synthetic
files, IOKit matches, memory and CPU data. It exercises restricted access,
invalid pack headers, page-size mismatch and argument handling under
AddressSanitizer and UndefinedBehaviorSanitizer.

| Staged file | Addon destination |
| --- | --- |
| sheng-selfcheck | wifi-bin/sheng-selfcheck |
| org.unixnu.sheng-selfcheck.plist | daemons/org.unixnu.sheng-selfcheck.plist |

The 24A446 runtime adds the job to the OS launch cache and includes the
executable in the existing sheng system tool overlay. It appears at
`/usr/libexec/sheng-selfcheck`. Running the compiler alone starts no job.

## Runtime

The LaunchDaemon runs once as mobile with background priority. After
12 seconds it reports fixed labels and aggregate counts to the system
log under the prefix `sheng-selfcheck`. It performs no benchmark at
boot. The tool checks the following signals.

* The shader pack has a readable NMAIRPK1 header, plausible entry count
  and space for its index and minimum entry sizes. It reads at most
  16 bytes per known location. The normal loader validates entries.
* CPU and memory sysctls report capacities and the process has 16 KiB pages.
* The Adreno, UFS, display, backlight and audio services match board
  classes. The data filesystem reports a valid geometry.
* Separate property matches check the built-in digitizer and the
  Consumer Control service for power and volume keys.

A PASS indicates the named observation succeeded. SKIP includes missing
optional files, a service that has yet to register and access denied to
mobile. FAIL indicates inconsistent readable data or a failed copy
check. A registered service alone cannot establish successful input,
rendering, sound or storage throughput.

For a manual run in the existing test environment, the executable prints
to standard output. A separate optional mode measures a short CPU loop
and four 4 MiB memory copies, then asks Metal for a default device.

```sh
/usr/libexec/sheng-selfcheck
/usr/libexec/sheng-selfcheck --benchmark
```

Neither mode scans processes, accounts, network addresses or personal
files. There is no GPS, cellular or account check. There is no scratch
file, shader compilation request, disk benchmark or privilege change.
Confirm actual launch and log visibility on hardware before treating
this as a device result.

## Mounted OS service layout

The mobile job emits a single `layout-v1` line with disjoint bit masks for visible, missing, denied and other. Bits zero to seven cover the App Store executable, built-in Apple Media Services resource, AuthKit second-factor extension, and the five parent directories for applications, internal daemons, plug-ins, shared groups and temporary containers. A missing or inaccessible parent is a reason to investigate the normal system container manager. The job never enumerates private containers or creates, replaces or changes their ownership. See [Apple services](apple-services.md) for the host parser and the device checks.
