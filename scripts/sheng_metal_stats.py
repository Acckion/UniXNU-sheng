#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read only numeric NativeMetal counters from a single selected process.

Use one file per test. The stream is separate from the ShengPerfV2 latch
timeline. Receiver arrival times do not identify individual frames.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time

PROCESSES = ("backboardd", "WindowServer", "SpringBoard", "Preferences", "com.apple.WebKit.GPU")
SCHEMAS = {
    "fp16": ("nmv2-sheng-fp16-v1", "n clear small ubwc planned match tried kept pixels lost"),
    "state": ("nmv2-sheng-state-v1", "n single hit direct big clear load ubwc fb one lost"),
    "encode": ("nmv2-sheng-encode-v1", "n batches ns us250 ms1 ms3 lost"),
    "size": ("nmv2-sheng-size-v1", "n sys small medium large over pixels one fb vp elide lost"),
    "rt": ("nmv2-sheng-rt-v1", "n single clear load store tiled ubwc fp16 lost"),
    "region": ("nmv2-sheng-region-v1", "n ext disjoint later full"),
    "air": ("nmv2-sheng-air-v1", "q hit miss store evict purge entries bytes"),
    "passes": ("nmv2-pass-emit", "submits gmem sysmem a740_demote msaa_gmem fb_gmem fb_sysmem "
               "pool_h pool_m stage_a ios_h ios_ah ios_m ios_e ios_rej nc_h nc_m th tm sa"),
}
CURRENT = {"entries", "bytes"}
REJECTIONS = ("no_ext", "volatile", "overlap", "budget")
UINT = re.compile("[0-9]{1,20}")


def decode(text):
    """Allow full known messages only. Never copy text, prefixes, paths or IDs."""
    if not isinstance(text, str) or len(text) > 900 or not text.startswith("nmv2-"):
        return None
    name, _, body = text.partition(" ")
    for group, (prefix, layout) in SCHEMAS.items():
        if name != prefix:
            continue
        fields, parts = layout.split(), body.split()
        if len(fields) != len(parts):
            return None
        data = {}
        for expected, part in zip(fields, parts):
            key, _, raw = part.partition("=")
            if key != expected:
                return None
            values = raw.split("/")
            names = REJECTIONS if key == "ios_rej" else (key,)
            if len(names) != len(values):
                return None
            for field, value in zip(names, values):
                if not UINT.fullmatch(value) or int(value) >= 2**64:
                    return None
                data[field] = int(value)
        if not 0 < data[fields[0]] < 2**32:
            return None
        if group == "air" and (data["entries"] > 512 or data["bytes"] > 4194304):
            return None
        if group in ("size", "rt", "fp16", "state", "encode") and not pass_counts_valid(group, data):
            return None
        return group, data
    return None


def pass_counts_valid(kind, d):
    if kind == "state":
        return (d["direct"] <= d["hit"] <= d["single"] and
                max(d["clear"] + d["load"], d["ubwc"], d["fb"], d["one"]) <= d["big"] <= d["single"])
    if kind == "encode":
        a, b, c = d["us250"], d["ms1"], d["ms3"]
        minimum = 250_000*(a-b) + 1_000_000*(b-c) + 3_000_000*c
        ceiling = (d["batches"]-a)*249_999 + (a-b)*999_999 + (b-c)*2_999_999
        return (d["batches"] >= a >= b >= c and minimum <= d["ns"] and
                (c > 0 or d["ns"] <= ceiling))
    if kind == "fp16":
        return (d["clear"] >= d["small"] >= d["ubwc"] >= d["planned"] >=
                d["match"] >= d["tried"] >= d["kept"] and
                4096 * d["kept"] <= d["pixels"] <= 65536 * d["kept"])
    if kind == "size":
        return (sum(d[k] for k in ("small", "medium", "large", "over")) == d["sys"] and
                max(d["one"], d["fb"], d["vp"]) <= d["sys"] and d["elide"] <= d["vp"] and
                d["pixels"] >= d["small"] + 65537*d["medium"] + 262145*d["large"] + 1048577*d["over"])
    return max(d["tiled"] + d["ubwc"], d["clear"] + d["load"], d["store"], d["fp16"]) <= d["single"]


def ratio(hit, miss):
    return round(100 * hit / (hit + miss), 2) if hit + miss else None


def summarize(records):
    out = {}
    for kind in SCHEMAS:
        rows = [(ms, stats) for ms, label, stats in records if label == kind]
        if len(rows) < 2:
            out[kind] = dict(samples=len(rows), status="insufficient")
            continue
        counter = SCHEMAS[kind][1].split()[0]
        if any(t1 < t0 or b[counter] <= a[counter] or
               any(b[k] < a[k] for k in a if k not in CURRENT)
               for (t0, a), (t1, b) in zip(rows, rows[1:])):
            out[kind] = dict(samples=len(rows), status="reset-or-out-of-order")
            continue
        (t0, a), (t1, b) = rows[0], rows[-1]
        delta = {k: b[k] - a[k] for k in a if k not in CURRENT}
        result = dict(samples=len(rows), status="observed", receiver_ms=[t0, t1], delta=delta)
        if kind in ("size", "rt", "fp16", "state", "encode"):
            if delta["lost"] or not pass_counts_valid(kind, delta):
                out[kind] = dict(samples=len(rows), status="incomplete", dropped=delta["lost"])
                continue
            if kind == "fp16":
                result.update(kept_per_submit=round(delta["kept"] / delta["n"], 3),
                              fallback=delta["tried"] - delta["kept"])
            if kind == "size":
                result.update(sysmem_per_submit=round(delta["sys"] / delta["n"], 3),
                              viewport_bytes_avoided=delta["elide"] * 30 * 4,
                              elided_pct=ratio(delta["elide"], delta["sys"] - delta["elide"]))
            if kind == "state":
                result.update(replay_pct=ratio(delta["hit"], delta["single"]-delta["hit"]),
                              replayed_dwords=delta["hit"]*39)
            if kind == "encode":
                n = delta["batches"]
                result["mean_encode_us"] = round(delta["ns"]/(1000*n), 3) if n else None
        if kind == "air":
            result.update(hit_pct=ratio(delta["hit"], delta["miss"]),
                          final_entries=b["entries"], final_bytes=b["bytes"],
                          sampled_peak_bytes=max(r["bytes"] for _, r in rows))
        if kind == "passes":
            result.update(transient_hit_pct=ratio(delta["th"], delta["tm"]),
                          pool_hit_pct=ratio(delta["pool_h"], delta["pool_m"]))
        out[kind] = result
    return out


def pid_for(payload, process):
    if process not in PROCESSES:
        raise ValueError("unsupported process")
    found = [int(k) for k, v in payload.items()
             if isinstance(v, dict) and v.get("ProcessName") == process and
             re.fullmatch("[0-9]{1,10}", str(k)) and 0 < int(k) < 2**31]
    if len(found) != 1:
        raise ValueError("expected one running instance of the selected process")
    return found[0]


async def collect(events, pid, duration, stream):
    if not 0 < pid < 2**31:
        raise ValueError("a positive process ID is required")
    records = []
    started = time.monotonic()
    deadline = asyncio.timeout(duration)
    try:
        async with deadline:
            async for entry in events:
                if entry.pid != pid:
                    continue
                result = decode(entry.message)
                if result is None:
                    continue
                row = (round(1000 * (time.monotonic() - started)), *result)
                print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
                records.append(row)
    except TimeoutError:
        if not deadline.expired():
            raise
    return summarize(records)


async def capture(args, stream):
    from pymobiledevice3.services.os_trace import OsTraceService
    from sheng_perf import connect

    async with asyncio.timeout(15):
        phone = await connect()
    try:
        async with asyncio.timeout(15):
            async with OsTraceService(phone) as catalog:
                pid = pid_for((await catalog.get_pid_list())["Payload"], args.process)
        async with OsTraceService(phone) as relay:
            return await collect(relay.syslog(pid=pid), pid, args.seconds, stream)
    finally:
        await phone.close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--process", choices=PROCESSES, default="backboardd")
    cli.add_argument("--seconds", type=int, required=True)
    cli.add_argument("--capture", type=Path, required=True, help="new private JSONL file")
    args = cli.parse_args()
    if not 1 <= args.seconds <= 600:
        cli.error("duration must be between 1 and 600 seconds")
    os.umask(0o077)
    with args.capture.open("x", encoding="ascii") as stream:
        result = asyncio.run(capture(args, stream))
    print(json.dumps(result, indent=2))
    if not any(group["status"] == "observed" for group in result.values()):
        raise SystemExit("insufficient numeric coverage")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Service exceptions may include private identifiers.
        print("Capture failed (" + type(exc).__name__ + ")", file=sys.stderr)
        raise SystemExit(1) from None
