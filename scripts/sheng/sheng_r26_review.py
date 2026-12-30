#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Review saved R26 or R25T counters. No live transport or image capture."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_cadence as cadence
from sheng import sheng_metal_stats as metal
from sheng import sheng_perf as perf
from sheng import sheng_refresh as display
from sheng import sheng_rotation_paths as rotation
from sheng_addon import require

LABELS = ("R25T", "R26B", "R26C", "R26", "R26D", "R26E")
EDGE_STREAMS = {"fsedge": metal.edge_valid, "fsdrop": metal.drop_valid}
PORTRAIT_STREAMS = {"fsemit": metal.emitted_valid, "fsmix": metal.mix_valid,
                    "rotcost": metal.cost_valid}


def kernel_tag(label):
    # Only the graphics plugin changes in R26D and R26E.
    return display.RELEASES["R26" if label in ("R26D", "R26E") else label].encode("ascii")


def portrait_detail(rows, start, end, delta, geometry, *, edge=False):
    """Align channels to fsuv. A command buffer may contain multiple draws."""
    detail = {}
    streams = {**PORTRAIT_STREAMS, **EDGE_STREAMS} if edge else PORTRAIT_STREAMS
    for group, valid in streams.items():
        matched = []
        prior = None
        keys = set(metal.SCHEMAS[group][1].split())
        for ms, family, data in rows:
            if family != group:
                continue
            require(type(ms) is int and ms >= 0 and type(data) is dict and set(data) == keys and
                    all(type(x) is int and 0 <= x < 2**64 for x in data.values()) and
                    0 < data["n"] < 2**32 and valid(data), f"invalid {group} counters")
            if prior is not None:
                earlier_ms, before = prior
                require(ms >= earlier_ms and before["n"] < data["n"] and
                        all(before[k] <= data[k] for k in data if k not in metal.CURRENT), f"{group} epoch mismatch")
            if start <= data["n"] <= end:
                if matched:
                    require(valid({k: data[k]-matched[-1][2][k] for k in keys - metal.CURRENT}),
                            f"torn {group} counters")
                matched.append((ms, family, data))
            prior = ms, data
        require(len(matched) >= 2 and matched[0][2]["n"] == start and matched[-1][2]["n"] == end,
                f"missing {group} endpoints")
        info = metal.summarize(matched)[group]
        require(info["status"] == "observed", f"invalid {group} interval")
        detail[group] = info
    emit = detail["fsemit"]["delta"]
    if edge:
        transitions = detail["fsedge"]["delta"]
        require(detail["fsdrop"]["delta"]["miss"] == emit["fixed"] - emit["bFixed"] and
                transitions["emit"] <= emit["bFixed"] and transitions["draw"] <= emit["drawFixed"],
                "transition counters disagree with the fixed-family counts")
    mix = detail["fsmix"]["delta"]
    require(emit["read"] == delta["slot3"] and emit["bound"] <= delta["tagged"] and
            detail["fsemit"]["selected_draws"] == delta["active"] and
            mix["mixed"] <= min(emit["read"], geometry["mixed"]) and
            mix["tagged"] <= delta["tagged"], "different compositor endpoints")
    if delta["reads"] == delta["slot3"]:
        require(mix["mixed"] == geometry["mixed"], "different mixed sampler endpoints")
    return detail


def thermal(rows):
    """Use sampled junction readings only. Never infer skin temperature or energy."""
    out = {}
    for i, name in enumerate(("little", "gold", "prime", "gpu")):
        samples = [r["heat"][i] for r in rows]
        valid = [x for x in samples if 0 < x <= 125000]
        out[name] = {"samples": len(valid), "missing": len(samples)-len(valid),
                     "peak_mC": max(valid, default=None),
                     "mean_mC": round(sum(valid)/len(valid)) if valid else None,
                     "first_mC": samples[0] if 0 < samples[0] <= 125000 else None,
                     "last_mC": samples[-1] if 0 < samples[-1] <= 125000 else None}
    return out


def continuity(a, b):
    """Event indices span all swap events, not just the recorded display latches."""
    require(b["seq"] == a["seq"]+1 and a["us"] < b["us"] and a["start_us"] == b["start_us"]
            and a["events"][1] == b["events"][0] and b["logger_s"] >= a["logger_s"],
            "discontinuous time or swap event sequence")
    require(b["dpu"][1] - a["dpu"][1] == len(b["frames"]), "latch count mismatch")
    for key, fields in (("wdt", (0, 1, 2)), ("gpu", (2, 3, 4)), ("phases", range(len(a["phases"]))),
                        ("phase_us", range(len(a["phase_us"])))):
        require(all(a[key][i] <= b[key][i] for i in fields), "counter reset or wrap")


def window(rows, first, last, label):
    """Use two real snapshots. A missing frame or a boot change invalidates an interval."""
    z = [r for r in rows if first <= r["seq"] <= last]
    require(label in LABELS and 0 <= first < last and len(z) == last - first + 1,
            "need a contiguous counter window")
    require(z[0]["seq"] == first, "wrong anchor")
    tag = kernel_tag(label)
    require(all(perf.policy.matches_release(r, tag) and r["start_us"] == z[0]["start_us"] for r in z),
            "unexpected adaptive mode, record layout or boot clock")
    require(not any(r["panic_us"] or any(r["lost"]) for r in z), "panic or missed frames")
    require(all(r["speed"][0] <= 1000 for r in z), "invalid GPU busy reading")
    for a, b in zip(z, z[1:]):
        continuity(a, b)
    stats = perf.hardware_summary(z)
    a, b = z[0], z[-1]
    times = perf.timing_window(a, b)
    ready = times["counts"]
    stamps = [ts for r in z[1:] for ts, _ in r["frames"]]
    count = b["dpu"][1]-a["dpu"][1]
    require(len(stamps) == count and all(u < v for u, v in zip(stamps, stamps[1:]))
            and (not stamps or not a["frames"] or a["frames"][-1][0] < stamps[0]),
            "latch count or chronology mismatch")
    governor = stats["governor"]
    require(label in governor["compatible_releases"] and governor.get("slots") == [first, last],
            "no governor anchor for this version")
    ws_cp = ready["ws_cp"]
    ws_us = perf.R20_NAMES["phase_us"].split().index("ws_cp")
    cp_total = b["phase_us"][ws_us] - a["phase_us"][ws_us]
    return dict(slots=[first, last], seconds=times["sample_seconds"], latches=count,
                compositor_submissions=ready["ws_submits"],
                submissions_per_latch=round(ready["ws_submits"]/count, 4) if count else None,
                stamped_compositor_jobs=ws_cp,
                stamped_gpu_sum_per_latch_us=round(cp_total/count, 3) if ws_cp and count else None,
                cp_coverage_scope="all-timed-jobs",
                mean_stamped_cp_us=times["mean_us"]["ws_cp"], cp_coverage_pct=times["cp_coverage_pct"],
                cpu_busy_pct=times["cpu_busy_pct"], samples_mC=thermal(z),
                waits_ge_8ms=stats["window_deltas"]["waits_ge_8ms"],
                failed_gpu_votes=stats["window_deltas"]["failed_gpu_votes"],
                cpu_throttle_windows=stats["window_deltas"]["throttle_windows"],
                available_low_MiB=min(r["pressure"][0] for r in z)/64,
                governor=governor, gpu_busy_permille=[r["speed"][0] for r in z],
                peak_vm_pressure=max(r["pressure"][2] for r in z),
                gpu_hangs=b["gpu"][3]-a["gpu"][3], gpu_faults=b["gpu"][4]-a["gpu"][4],
                watchdog_failed=b["wdt"][2]-a["wdt"][2], end_watchdog_stopped=bool(b["wdt"][7]))


def motion(rows, first, last, label):
    """An interaction can occupy only part of the first and last logging slots."""
    whole = cadence.analyze(rows, first, last)
    require(last-first >= 2, "gesture too short for counter attribution")
    # Hardware counters belong between snapshots, never to a single touch.
    original = [run for run in perf.touch_runs(rows) if run[0][2] == first and run[-1][2] == last]
    require(len(original) == 1, "ambiguous gesture")
    in_gesture = {t for t, _, _ in original[0]}
    require(all(t in in_gesture for r in rows if first < r["seq"] < last for t, _ in r["frames"]),
            "other animation in this interval")
    inner = window(rows, first, last-1, label)
    require(inner["latches"] > 0, "no interior latches")
    return dict(scene=whole, interior=inner, physical_refresh_measured=False,
                label_requested=label, tag_verified_by_performance_alone=False)


def uv(rows, start, end, label, *, portrait=None):
    """Compare endpoints in the same compositor epoch. n counts probes, not frames."""
    require(label in LABELS and 0 < start < end, "unsupported sampling profile")
    raw = rotation.summarize(rows, start, end)
    require(raw["status"] == "observed", "unmatched or torn geometry counters")
    values = {k: n for group in rotation.GROUPS for k, n in raw["delta"][group].items()}
    result = {"scope": [start, end], "label_requested": label, "mode3_reads": values["read"],
              "mode3_targets": values["target3"], "visual_confirmation": "required"}
    fs = []
    for ms, family, obj in rows:
        if family != "fsuv":
            continue
        keys = metal.SCHEMAS["fsuv"][1].split()
        require(type(ms) is int and ms >= 0 and type(obj) is dict and set(obj) == set(keys)
                and all(type(x) is int and 0 <= x < 2**64 for x in obj.values())
                and 0 < obj["n"] < 2**32 and metal.uv_valid(obj), "invalid UV record")
        if fs:
            prev, _, old = fs[-1]
            require(ms >= prev and obj["n"] > old["n"] and all(obj[k] >= old[k] for k in keys),
                    "UV restart, counter wrap or reordered log")
        fs.append((ms, family, obj))
    if label == "R25T":
        require(not fs, "unexpected R26 markers in control")
        return dict(result, status="historical-control")
    if not fs:
        return dict(result, status="no-uv-telemetry")
    z = [r for r in fs if start <= r[2]["n"] <= end]
    require(len(z) >= 2 and z[0][2]["n"] == start and z[-1][2]["n"] == end, "UV endpoints differ")
    for (_, _, a), (_, _, b) in zip(z, z[1:]):
        require(metal.uv_valid({k: b[k]-a[k] for k in a}), "inconsistent intermediate UV counters")
    info = metal.summarize(z)["fsuv"]
    require(info["status"] == "observed", "incomplete UV counters")
    delta = info["delta"]
    require(delta["reads"] == values["read"], "compositor and geometry samples have different bounds")
    balanced = label in ("R26", "R26D", "R26E")
    require((delta["active"] == delta["ready"] if balanced else z[-1][2]["active"] == 0),
            "unexpected shader selection")
    if label in ("R26D", "R26E"):
        result["portrait_detail"] = portrait_detail(rows, start, end, delta, values, edge=label == "R26E")
    if portrait is False and (values["read"] or delta["ready"]):
        state = "unexpected-rotation-in-landscape"
    elif not values["read"]:
        state = "no-rotated-input"
    elif not delta["tagged"] and not delta["ready"]:
        state = "paired-program-not-observed"
    elif not delta["shape"]:
        state = "texture-or-target-rejected"
    elif not delta["ready"]:
        state = "sampler-or-descriptor-rejected"
    else:
        state = "switched" if balanced else "eligible-control"
    return dict(result, status=state, matched_draws=delta["ready"], selected_draws=delta["active"],
                counters=delta)


def motions(rows, label):
    """List sustained touch sequences without picking the fastest one.

    A candidate touching a capture edge may be clipped. Keep its slot numbers
    and withhold measurements. Bounded runs require both adjacent samples.
    """
    require(label in LABELS and rows and len({r["start_us"] for r in rows}) == 1, "wrong boot")
    require(all(a["seq"] < b["seq"] for a, b in zip(rows, rows[1:])), "reordered capture")
    require(all(perf.policy.matches_release(r, kernel_tag(label)) for r in rows),
            "wrong version or governor")
    indexed = {r["seq"]: r for r in rows}
    results = []
    for run in perf.touch_runs(rows):
        if len(run) < 2 or run[-1][0] - run[0][0] < 8_000_000:
            continue
        left, right = run[0][2], run[-1][2]
        item = {"slots": [left, right], "status": "invalid-interval"}
        results.append(item)
        try:
            measure = motion(rows, left, right, label)
            inner = measure["interior"]
            for a, b in ((left-1, left), (right, right+1)):
                require(a in indexed and b in indexed, "capture edge")
                require(all(not any(indexed[i]["lost"]) and not indexed[i]["panic_us"] for i in (a, b)),
                        "missing boundary")
                continuity(indexed[a], indexed[b])
        except (KeyError, ValueError, IndexError):
            continue
        item.update(status="bounded", delivered=measure["scene"]["recent_touch"],
                    contact=measure["scene"]["contact_bounded"],
                    inner_slots=inner["slots"], submissions_per_latch=inner["submissions_per_latch"],
                    cpu_busy_pct=inner["cpu_busy_pct"], waits_ge_8ms=inner["waits_ge_8ms"],
                    temperature=inner["samples_mC"])
    return dict(release_requested=label, minimum_us=8_000_000, runs=results,
                identifies_app=False, identifies_orientation=False, physical_refresh_measured=False)


def geometry_span(rows, label, portrait):
    """Take common submission endpoints from one fixed-orientation capture."""
    needed = ("blur", *rotation.GROUPS) + (() if label == "R25T" else ("fsuv",))
    if label in ("R26D", "R26E"):
        needed += tuple(PORTRAIT_STREAMS)
    if label == "R26E":
        needed += tuple(EDGE_STREAMS)
    groups = {name: set() for name in needed}
    for _, family, obj in rows:
        if family in groups:
            require(type(obj["n"]) is int, "invalid submission index")
            groups[family].add(obj["n"])
    common = set.intersection(*groups.values())
    require(len(common) >= 2, "no common geometry interval")
    out = uv(rows, min(common), max(common), label, portrait=portrait)
    out.update(common_endpoints=len(common),
               unpaired_endpoints={k: len(v-common) for k, v in groups.items()},
               assumes_single_orientation=True)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("release", choices=LABELS)
    p.add_argument("group", choices=("runs", "motion", "window", "portrait", "landscape"))
    p.add_argument("log", type=Path)
    p.add_argument("first", type=int, nargs="?")
    p.add_argument("last", type=int, nargs="?")
    args = p.parse_args()
    if (args.first is None) != (args.last is None):
        p.error("supply both endpoints or neither")
    if args.group in ("motion", "window") and args.first is None:
        p.error("motion and window require two endpoints")
    if args.group == "runs" and args.first is not None:
        p.error("runs uses the entire capture")
    try:
        if args.group == "runs":
            out = motions(perf.load_rows(args.log), args.release)
        elif args.group in ("motion", "window"):
            data = perf.load_rows(args.log)
            fn = motion if args.group == "motion" else window
            out = fn(data, args.first, args.last, args.release)
        else:
            with args.log.open() as f:
                observations = [json.loads(s) for s in f]
            portrait = args.group == "portrait"
            if args.first is None:
                out = geometry_span(observations, args.release, portrait)
            else:
                out = uv(observations, args.first, args.last, args.release, portrait=portrait)
    except (KeyError, IndexError, ValueError, TypeError, OSError):
        p.error("check version, source, time window, completeness and counter order")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
