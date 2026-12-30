# R23 input policy profiles

R23P (dual-p23) records governor decisions without changing votes. Compare it
to [the graphics-only R23 build](r23-viewport.md) before changing a policy.
Keep the same signed plugin, 10 GiB window, 120 Hz display, thermal limits
and radio configuration. The policy only builds for iPadOS 24A446. A
single marker inside the kernel must match the board tag and the selected
profile in ShengUiPolicy.h. Profiles are separate builds. The profile ID
is never read from a boot argument.

## Why measure first

[The fuxi governor](https://github.com/Kerfand/UniXNU-fuxi/commit/911327155c262359f58d28c087629714cbea505e)
informed two hypotheses about the 600 per mille ramp and early bandwidth
request. This implementation keeps sheng's existing frequency tables,
ceilings and cooling policy. It does not import the phone's power modes.
In the default sheng policy an active full HID boost already requests
the normal maximum on Gold and Prime. Sustained framing already requests
memory tier 2 before limits. A request is distinct from actual delivered
clock speed. Count eligible windows before spending time on either trial.

| ID | Trial | Change from R23P |
| --- | --- | --- |
| 0 | R23P | Only observe both conditions |
| 1 | R23S | Request normal Gold maximum when the busiest Gold core is at 600–699 per mille, both framing signals are present, full input boost has expired, GPU busy is 1–499 per mille and both requested and current Gold levels are below the ceiling |
| 2 | R23D | On a new input event with boost, idle bus and no pending transaction, ask for tier 1 before framing begins. Ordinary work regains control on its next vote |

Neither trial adds an interrupt, worker, sampling timer, register address,
turbo setting or capture of screen contents. Both require automatic power
mode, a lit panel, a fresh thermal sample, positive temperatures, CPU below
84 °C, memory below 80 °C, no pressure, and no outstanding thermal or rail
intervention. A timer and mode change cannot override these checks.
The short vote targets a 32 ms down-hold at low demand with 250 ms between
requests. Existing governor cadence, lock ownership and hardware completion
can add time. A failed extra request disables further speculative requests
for the boot. A late completion still gets the short hold. Ordinary votes
and their holds stay intact.

## Counter contract

The one governor writer publishes 19 unsigned words through a bounded
snapshot. A failed read returns the profile with valid=0 and zero payload.
The host validates vectors, differences, boot stamps, modes and loss.
Use scripts/sheng/sheng_perf.py for captures. Use scripts/sheng/sheng_scene_phases.py
with the capture paths and --slots FIRST LAST for a complete touch run.
Governor counts cover the preceding snapshot through the end of the last
slot. Missing edge snapshots produce a null bracket. No count is assigned
to an individual frame. The histogram splits enter-contact, contact,
enter-release, release up to 200 ms and later release by receiving latch.

* windows, framing, boosted, headroom and gpu_busy count governor samples.
  gpu_busy counts framing samples with GPU busy at least 500 per mille.
* gold_possible, gold_requested and gold_raised separate eligibility,
  requested increase and an increase over the original target after caps.
* contacts counts pending input flags consumed at a poll. Multiple events
  can coalesce. bcm_ready, tier1 and tier2 describe bus governor samples.
* memory_possible, memory_requested and memory_sent separate eligible
  samples, attempts and synchronous command completion. Observed opportunities
  do not simulate the active profile's cooldown. limited counts clipped
  bus targets. failures includes ordinary bus command failures.

## Validation

Run the dual test suite from the board checkout and compile
tests/tablet-gpu/ui_policy.cpp with the package include path.
The host suite exercises input transitions, snapshot consistency, thermal
and pressure guards, failure handling, lost intervals, mixed releases,
counter resets and policy recovery. Use the independent R23 control and
the new prelinked and native files with the release verifier.
Hardware qualification requires an intact display, valid counters, and
comparable temperature and background load. Reject a trial with missing
observations or no opportunity to engage. Compare scrolling with the same
transparency setting and separate cold-boot work from settled use.
