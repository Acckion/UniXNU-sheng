#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read one process's saved counters. Descriptor use cannot prove a shader sampled a pixel."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_metal_stats as stats

GROUPS = ("rotpath", "rotpack", "rotsample", "rotflow")
FIELDS = {name: stats.SCHEMAS[name][1].split() for name in ("blur", *GROUPS)}
PARTITIONS = {
    "render_backings": ("target3", "tGpu tShadow tPlain"),
    "render_shapes": ("target3", "tLogical tPhysical tCrop"),
    "stage": ("src3", "vertex shared unknown write read"),
    "storage": ("read", "gpu shadow plain"),
    "initialization": ("gpu", "cold reversed covered copied"),
    "destination": ("read", "same alias surface offPort offLand offPart absent"),
    "sampler": ("read", "norm texel mixed none"),
    "family": ("read", "capture blur glass copy layer other"),
    "offscreen": ("toSide", "offPort offLand offPart"),
}


def next_check(values):
    """Suggest a follow-up only. No runtime correction is selected by this program."""
    if not values["src3"] and not values["target3"]:
        return "no-target-or-source-at-rotation-3"
    if any(values[k] for k in ("badVA", "badPitch", "badWH", "physVA")):
        return "check-packed-geometry-or-address"
    if values["cold"]:
        return "check-first-use-order"
    if not values["read"]:
        if values["shared"] or values["unknown"]:
            return "classify-ambiguous-stages"
        if values["cs3"] or values["blit"]:
            return "check-compute-or-blit"
        return "no-proven-direct-fragment-read"
    if values["sideNorm"]:
        return "inspect-intermediate-uv"
    if values["sameFetch"]:
        return "inspect-same-output-feedback"
    return "no-unique-coordinate-rule"


def summarize(rows, start, end):
    if type(start) is not int or type(end) is not int or not 0 < start < end < 2**32:
        raise ValueError("invalid submission range")
    groups = {k: [] for k in FIELDS}
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 3:
            raise ValueError("invalid row")
        ms, group, data = row
        if not isinstance(group, str):
            raise ValueError("invalid counter group")
        if group not in groups:
            continue
        if (type(ms) is not int or ms < 0 or not isinstance(data, dict)
                or set(data) != set(FIELDS[group])
                or any(type(x) is not int or not 0 <= x < 2**64 for x in data.values())
                or not 0 < data["n"] < 2**32):
            raise ValueError("invalid counter fields")
        if group == "blur" and (data["policy"] > 4 or not stats.blur_valid(data)):
            raise ValueError("invalid capture counters")
        if groups[group]:
            prior, before = groups[group][-1]
            if (ms < prior or data["n"] <= before["n"] or any(data[k] < before[k] for k in data)
                    or data.get("policy") != before.get("policy")):
                raise ValueError("clock, epoch or policy changed")
        groups[group].append((ms, data))
    present = [g for g in GROUPS if groups[g]]
    if present and len(present) != len(GROUPS):
        raise ValueError("partial rotation schema")
    out = dict(n=[start, end], samples={}, receiver_ms={}, delta={})
    for group in ("blur", *present):
        segment = [(t, d) for t, d in groups[group] if start <= d["n"] <= end]
        if not segment or segment[0][1]["n"] != start or segment[-1][1]["n"] != end:
            raise ValueError("missing " + group + " endpoint")
        (ta, a), (tb, b) = segment[0], segment[-1]
        out["samples"][group] = len(segment)
        out["receiver_ms"][group] = [ta, tb]
        out["delta"][group] = {k: b[k] - a[k] for k in b if k not in ("policy", "n")}
    out["policy"] = groups["blur"][0][1]["policy"]
    if not present:
        out["status"] = "legacy-no-rotation-observation"
        return out
    # Readers can see counters between increments. Treat partition mismatch
    # as a sampling boundary and withhold any geometry inference.
    values = {k: n for group in GROUPS for k, n in out["delta"][group].items()}
    skew = {key: values[total] - sum(values[j] for j in children.split())
            for key, (total, children) in PARTITIONS.items()}
    out["partition_skew"] = skew
    if any(skew.values()):
        out.update(status="boundary-skew", priority_signal="check-snapshot-boundaries")
    else:
        out.update(status="observed", priority_signal=next_check(values))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file", type=Path)
    ap.add_argument("start", type=int)
    ap.add_argument("end", type=int)
    args = ap.parse_args()
    try:
        with args.file.open(encoding="ascii") as stream:
            report = summarize((json.loads(line) for line in stream if line.strip()), args.start, args.end)
    except (OSError, ValueError, TypeError) as e:
        ap.error(str(e))
    print(json.dumps(report, indent=2))
