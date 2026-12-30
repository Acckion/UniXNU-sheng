#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare aligned compositor counter deltas from one private Metal JSONL capture.

A snapshot sequence counts submissions, not frames. Never combine files or
identify a physical device from these counters. Read only previously collected
records. Baseline mode is explicitly selected for captures without R24 fields.
"""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_metal_stats as stats

COMMON = ("size", "rt", "passes")
EXTRA = ("state", "encode")


def require(valid, message):
    if not valid:
        raise ValueError(message)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate field")
    return data


def read(path):
    with path.open(encoding="ascii") as stream:
        for line in stream:
            require(len(line) <= 4096, "oversize record")
            try:
                yield json.loads(line, object_pairs_hook=unique)
            except (ValueError, RecursionError):
                raise ValueError("invalid numeric JSONL") from None


def numeric(row):
    require(isinstance(row, (list, tuple)) and len(row) == 3, "invalid record")
    ms, kind, fields = row
    require(type(ms) is int and 0 <= ms < 2**63 and isinstance(kind, str)
            and kind in stats.SCHEMAS and isinstance(fields, dict), "invalid record")
    prefix, layout = stats.SCHEMAS[kind]
    names = layout.split()
    keys = [stats.REJECTIONS if name == "ios_rej" else (name,) for name in names]
    require(set(fields) == {k for group in keys for k in group} and
            all(type(x) is int and 0 <= x < 2**64 for x in fields.values()), "invalid counters")
    # Reuse the live allowlist and the cumulative counter checks. Do not print
    # rejected rows, names or values.
    text = " ".join(f"{name}=" + "/".join(str(fields[k]) for k in group)
                    for name, group in zip(names, keys))
    require(stats.decode(f"{prefix} {text}") == (kind, fields), "invalid counter snapshot")
    return ms, kind, fields


def next_sample(n):
    if n == 16:
        return 64
    return n + 256 if n >= 256 else 256


def check_joint(d):
    size, rt = d["size"], d["rt"]
    require(size["elide"] <= rt["single"] <= size["sys"], "invalid eligible passes")
    # The general driver counter includes work before the first compositor
    # snapshot. Only changes in this counter align with the sheng groups.
    if "passes" in d:
        require(size["sys"] == d["passes"]["sysmem"], "different SYSMEM intervals")
    lower = max(1048577 * size["over"], size["pixels"] - 65536 * size["small"]
                - 262144 * size["medium"] - 1048576 * size["large"])
    require(size["over"] or not lower, "area outside reported bins")
    if "state" in d:
        st, enc = d["state"], d["encode"]
        require(st["single"] == rt["single"] and st["direct"] <= size["elide"] and
                st["hit"] - st["direct"] <= rt["single"] - size["elide"],
                "inconsistent state counts")
        maximum = min(size["over"], rt["fp16"])
        minimum = max(0, rt["fp16"] + size["over"] - size["sys"])
        require(minimum <= st["big"] <= maximum, "inconsistent large FP16 count")
        for group, pop, keys in [(rt, "single", ("clear", "load", "ubwc")),
                                 (size, "sys", ("fb", "one"))]:
            require(all(0 <= group[k] - st[k] <= group[pop] - st["big"] for k in keys),
                    "inconsistent large pass subset")
        require(rt["clear"] + rt["load"] - st["clear"] - st["load"] <= rt["single"] - st["big"],
                "inconsistent attachment action partition")
        require(int(size["sys"] > 0) <= enc["batches"] <= size["sys"],
                "inconsistent timed batch count")
    if "compose" in d:
        comp = d["compose"]
        require(comp["saved"] <= size["elide"] and comp["saved"] <= size["over"],
                "inconsistent compositor viewport counts")
        if "passes" in d:
            require(comp["kept"] <= d["passes"]["gmem"], "inconsistent tiled counts")
    return lower


def measure(rows):
    summary = stats.summarize(rows)
    groups = {name for _, name, _ in rows}
    require(all(summary[k]["status"] == "observed" for k in groups),
            "reset, incomplete or dropped counters")
    d = {k: summary[k]["delta"] for k in groups}
    lower = check_joint(d)
    size, rt = d["size"], d["rt"]
    result = {
        "submits": size["n"], "sysmem_passes": size["sys"],
        "single": rt["single"], "fp16": rt["fp16"], "elided": size["elide"],
        "over_1mp": size["over"], "target_pixels": size["pixels"],
        "over_1mp_min_pixels": lower,
        "over_1mp_min_share_pct": (10000 * lower // size["pixels"]) / 100 if size["pixels"] else None,
    }
    if "state" in groups:
        st, enc = d["state"], d["encode"]
        result["replay"] = dict(direct=st["direct"], split=st["hit"]-st["direct"],
                                hit_pct=summary["state"]["replay_pct"],
                                reused_dwords=summary["state"]["replayed_dwords"])
        result["large_fp16"] = {k: st[k] for k in ("big", "clear", "load", "ubwc", "fb", "one")}
        result["encoding"] = {k: enc[k] for k in ("batches", "ns", "us250", "ms1", "ms3")}
        result["encoding"]["mean_us"] = summary["encode"]["mean_encode_us"]
    if "compose" in groups:
        # size.elide includes compose.saved. Keep the subset separate.
        comp = summary["compose"]
        result["composition"] = dict(comp["delta"], active=comp["active"],
             extra_viewport_bytes_avoided=comp["viewport_bytes_avoided"],
             scissor_bytes_avoided=comp["scissor_bytes_avoided"])
    return result


def report(records, first, last, *, baseline=False, compose=False):
    """Require two or more consecutive, fully aligned snapshots in one session."""
    require(all(type(n) is int and 0 < n < 2**32 and (n in (16, 64) or n % 256 == 0)
                for n in (first, last)) and first < last, "invalid submission endpoints")
    require(not (baseline and compose), "choose one packet schema")
    names = COMMON if baseline else COMMON + EXTRA + (("compose",) if compose else ())
    buckets, seen = {}, {}
    previous = -1
    for raw in records:
        ms, kind, fields = numeric(raw)
        require(ms >= previous, "receiver time moved backwards")
        previous = ms
        if kind not in names:
            continue
        n = fields["submits" if kind == "passes" else "n"]
        require(n in (16, 64) or n % 256 == 0, "unexpected snapshot cadence")
        require(n > seen.get(kind, 0), "duplicate snapshot or process restart")
        seen[kind] = n
        if first <= n <= last:
            buckets.setdefault(n, {})[kind] = ms, kind, fields
    if any(k not in seen for k in names):
        return {"status": "unavailable", "missing": [k for k in names if k not in seen]}
    ticks = sorted(buckets)
    require(ticks and ticks[0] == first and ticks[-1] == last and
            all(b == next_sample(a) for a, b in zip(ticks, ticks[1:])), "incomplete cadence")
    for n in ticks:
        require(set(buckets[n]) == set(names), "unpaired snapshot")
        check_joint({k: row[2] for k, row in buckets[n].items() if k != "passes"})
    groups = [list(buckets[n].values()) for n in ticks]
    steps = []
    for i in range(1, len(groups)):
        steps.append({"range": ticks[i-1:i+1], **measure(groups[i-1] + groups[i])})
    total = measure([r for group in groups for r in group])
    # Per-step maxima yield a tighter valid area bound than aggregate bins.
    lower = sum(step["over_1mp_min_pixels"] for step in steps)
    pixels = total["target_pixels"]
    total.update(over_1mp_min_pixels=lower,
                 over_1mp_min_share_pct=(10000 * lower // pixels) / 100 if pixels else None)
    return {"status": "observed", "baseline": baseline, "range": [first, last],
            "steps": steps, "total": total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("first", type=int, help="first submission counter, inclusive snapshot")
    parser.add_argument("last", type=int, help="last submission counter, inclusive snapshot")
    parser.add_argument("--baseline", action="store_true", help="only use fields shared with R23P")
    parser.add_argument("--compose", action="store_true", help="require R25 counters in one activation state")
    a = parser.parse_args()
    try:
        out = report(read(a.capture), a.first, a.last, baseline=a.baseline, compose=a.compose)
    except (OSError, ValueError):
        parser.error("unable to certify a continuous, matched numeric window")
    print(json.dumps(out, sort_keys=True, indent=2))
    if out["status"] != "observed":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
