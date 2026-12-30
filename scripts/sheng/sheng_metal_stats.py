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

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PROCESSES = ("backboardd", "WindowServer", "SpringBoard", "Preferences", "com.apple.WebKit.GPU")
SCHEMAS = {
    "fsdrop": ("nmv2-sheng-fsdrop-v1", "n miss noPair state mask source target attachments srcShape "
               "dstShape rect full padUnsafe padRender padView padOther area later probe stale"),
    "fsedge": ("nmv2-sheng-fsedge-v1", "n draw emit clip viewport panel strip landscape "
               "okWH lostWH drawWH clipWH"),
    "rotcost": ("nmv2-sheng-rotcost-v1", "n cb present offscreen followers segmented wait reverse "
                "loadFull loadPart forward phys conflict signal cpuBlit eventWait shadow"),
    "fsemit": ("nmv2-sheng-fsemit-v1", "n read fixed rim sdf other bound bFixed bRim bSdf bOther "
               "drawFixed drawRim drawSdf drawOther skipSlot identical"),
    "fsmix": ("nmv2-sheng-fsmix-v1", "n mixed tagged inlineOnly both multiple unknown hasPx ineligible "
              "failed missing mismatch query read op texture sampler offset gradient other"),
    "fsuv": ("nmv2-sheng-fsuv-v2", "n programs skipped reads tagged shape dynamic embedded noSampler badSampler badPack ready active slot1 slot2 slot3 later"),
    "rotpath": ("nmv2-sheng-rotpath-v1", "n target0 target1 target3 tGpu tShadow tPlain tLogical tPhysical tCrop fetch dirty barrier blit src0 src1 src3 anonymous cs0 cs1 cs3 csWrite csCap"),
    "rotpack": ("nmv2-sheng-rotpack-v1", "n vertex shared unknown write read view gpu shadow plain cold reversed covered copied physVA checked badVA badPitch badWH logical physical hwWH"),
    "rotsample": ("nmv2-sheng-rotsample-v1", "n same alias surface offPort offLand offPart absent slot0 one norm texel mixed none coord fb capture blur glass copy layer other"),
    "rotflow": ("nmv2-sheng-rotflow-v1", "n input fullP fullL halfP halfL downP downL targetIO inputIO inputFx inPost sameFetch toSide sideNorm sideCoord sideFx sideFb fp16 bgra"),
    "screen": ("nmv2-sheng-screen-v1", "n pw ph fw fh cw ch sw sh ww wh ori locked scale100 "
               "native100 maxfps low thermal"),
    "blur": ("nmv2-sheng-blur-v1", "n policy rt rt3 frag fr3 cs cap rd fb g1 g3 sh other match"),
    "compose": ("nmv2-sheng-compose-v1", "n on linear fetch raster planned bounded reads barriers "
                "offered kept tiles saved clipped scissors lost"),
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
EDGE_SIZES = ("okWH", "lostWH", "drawWH", "clipWH")
CURRENT = {"entries", "bytes", "on", "policy", *EDGE_SIZES}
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
        if group == "fsuv" and not uv_valid(data):
            return None
        if group == "fsmix" and not mix_valid(data):
            return None
        if group == "rotcost" and not cost_valid(data):
            return None
        if group == "fsemit" and not emitted_valid(data):
            return None
        if group == "fsdrop" and not drop_valid(data):
            return None
        if group == "fsedge" and not edge_valid(data):
            return None
        if group == "screen":
            if (sorted([data["pw"], data["ph"]]) != [2032, 3048] or
                    any(not 0 < data[k] <= 16384 for k in "fw fh cw ch sw sh ww wh".split()) or
                    not 0 < data["maxfps"] <= 240 or data["ori"] > 4 or data["thermal"] > 3 or
                    max(data["locked"], data["low"]) > 1 or
                    any(not 0 < data[k] <= 800 for k in ("scale100", "native100"))):
                return None
        if group == "blur" and (data["policy"] > 4 or not blur_valid(data)):
            return None
        if group in ("size", "rt", "fp16", "state", "encode", "compose") and not pass_counts_valid(group, data):
            return None
        return group, data
    return None


def drop_valid(d):
    return d["miss"] == sum(d[k] for k in SCHEMAS["fsdrop"][1].split()[2:])


def edge_valid(d):
    if d["draw"] != sum(d[k] for k in ("clip", "viewport", "panel", "strip")) or d["landscape"] > d["draw"]:
        return False
    for key in EDGE_SIZES:
        value = d.get(key, 0)
        if value:
            w, h = value >> 16, value & 65535
            if not (0 < w <= 16384 and 0 < h <= 16384):
                return False
            if key == "okWH" and (min(w, h) > 2048 or max(w, h) > 3072 or
                                  sorted((w, h)) == [2032, 3048] or
                                  (max(w, h) <= 3048 and w*h < 2032*3048)):
                return False
    return True


def emitted_valid(d):
    # Descriptor emissions and individual draw selections have different units.
    pairs = (("bFixed", "fixed"), ("bRim", "rim"), ("bSdf", "sdf"), ("bOther", "other"))
    return (sum(d[k] for _, k in pairs) == d["read"] and
            sum(d[b] for b, _ in pairs) == d["bound"] and
            all(d[b] <= d[k] for b, k in pairs))


def cost_valid(d):
    # A command may split more than once. One present may use multiple textures.
    return (d["present"] + d["offscreen"] == d["cb"] and
            max(d["segmented"], d["wait"]) <= d["cb"] and
            d["loadFull"] + d["loadPart"] <= d["reverse"])


def mix_valid(d):
    """One descriptor occurrence per family and outcome, independent of draw count."""
    return (sum(d[k] for k in ("inlineOnly", "both", "multiple", "unknown")) == d["mixed"] and
            d["hasPx"] <= d["inlineOnly"] + d["both"] and
            sum(d[k] for k in ("tagged", "ineligible", "failed", "missing", "mismatch",
                "query", "read", "op", "texture", "sampler", "offset", "gradient", "other")) == d["mixed"])


def uv_valid(d):
    # Reads count bindings, shape counts draws. One binding may feed many draws.
    # Atomic counters are individually sampled, so a torn sample is unusable.
    return (d["tagged"] <= d["reads"] and
            d["slot1"] + d["slot2"] + d["slot3"] + d["later"] <= d["reads"] and
            d["active"] <= d["ready"] <= d["shape"] and
            d["ready"] + d["noSampler"] + d["badSampler"] + d["badPack"] <= d["shape"] and
            d["dynamic"] + d["embedded"] <= d["shape"])


def blur_valid(d):
    return (d["rt3"] <= d["rt"] and d["fr3"] <= d["frag"] and
            d["match"] <= min(d["g3"], d["fb"]) and d["fb"] <= d["rd"] <= d["cap"] <= d["cs"] and
            d["rd"] == d["g1"] + d["g3"] + d["sh"] + d["other"])


def geometry(rows):
    if any(t < last or r["n"] <= prior["n"] for (last, prior), (t, r) in zip(rows, rows[1:])):
        return dict(samples=len(rows), status="reset-or-out-of-order")
    changes = []
    previous = None
    for ms, r in rows:
        fields = {k: v for k, v in r.items() if k != "n"}
        if fields == previous:
            continue
        previous = fields
        expected = None if not r["ori"] else r["ori"] in (3, 4)
        full = abs(r["ww"]-r["cw"]) <= 1 and abs(r["wh"]-r["ch"]) <= 1
        changes.append(dict(ms=ms, **fields, fixed_portrait=r["fw"] < r["fh"], full_window=full,
            orientation_matches_screen=(None if expected is None or r["ch"] == r["cw"] else
                                        expected == (r["cw"] > r["ch"]))))
    return dict(samples=len(rows), status="observed", changes=changes)


def pass_counts_valid(kind, d):
    if kind == "compose":
        # A fetch pipeline may be bound without issuing a draw. Only ordered
        # draws reaching the optional tiled path have a minimum read count.
        if "on" in d and (d["on"] > 1 or (d["on"] and d["n"] < 1024) or
                          (not d["on"] and any(d[k] for k in ("offered", "saved", "scissors")))):
            return False
        return (max(d["fetch"], d["raster"], d["planned"], d["bounded"]) <= d["linear"] and
                d["bounded"] <= d["clipped"] <= 16384**2*d["bounded"] and
                d["kept"] <= d["offered"] <= min(d["planned"], d["fetch"], d["bounded"]) and
                d["kept"] + d["saved"] <= min(d["fetch"], d["bounded"]) and
                2*d["kept"] <= d["tiles"] <= 3*d["kept"] and
                4*d["offered"] <= min(d["reads"], d["barriers"]))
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
        if kind == "screen" and rows:
            out[kind] = geometry(rows)
            continue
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
        if kind == "compose" and any(r["on"] != a["on"] for _, r in rows):
            out[kind] = dict(samples=len(rows), status="activation-boundary")
            continue
        delta = {k: b[k] - a[k] for k in a if k not in CURRENT}
        result = dict(samples=len(rows), status="observed", receiver_ms=[t0, t1], delta=delta)
        if kind in ("fsdrop", "fsedge"):
            valid = drop_valid if kind == "fsdrop" else edge_valid
            if not valid(delta) or not all(valid(row) for _, row in rows):
                out[kind] = dict(samples=len(rows), status="incomplete")
                continue
            if kind == "fsedge":
                # Last dimensions are snapshots. They can be older than this interval.
                result["last_sizes"] = {k: [b[k] >> 16, b[k] & 65535] for k in EDGE_SIZES if b[k]}
        if kind in ("rotcost", "fsemit"):
            valid = cost_valid if kind == "rotcost" else emitted_valid
            if not valid(delta) or not all(valid(row) for _, row in rows):
                out[kind] = dict(samples=len(rows), status="incomplete")
                continue
            if kind == "rotcost":
                result.update(commands=delta["cb"], seals=sum(
                    delta[k] for k in ("signal", "conflict", "cpuBlit", "eventWait", "shadow")))
            else:
                result.update(bound_descriptors=delta["bound"], selected_draws=sum(
                    delta[k] for k in ("drawFixed", "drawRim", "drawSdf", "drawOther")))
        if kind == "fsmix":
            if not mix_valid(delta) or any(not mix_valid(row) for _, row in rows):
                out[kind] = dict(samples=len(rows), status="incomplete")
                continue
            result.update(mixed_bindings=delta["mixed"], paired_bindings=delta["tagged"])
        if kind == "fsuv":
            if not uv_valid(delta):
                out[kind] = dict(samples=len(rows), status="incomplete")
                continue
            result.update(read_bindings=delta["reads"], eligible_draws=delta["ready"],
                          switched_draws=delta["active"])
        if kind == "blur":
            if any(r["policy"] != a["policy"] for _, r in rows) or not blur_valid(delta):
                out[kind] = dict(samples=len(rows), status="incomplete")
                continue
            result.update(policy=("default", "option-unavailable", "option-set", "already-set",
                                  "not-confirmed")[a["policy"]], matched_rotated_source=bool(delta["match"]))
        if kind in ("size", "rt", "fp16", "state", "encode", "compose"):
            if delta["lost"] or not pass_counts_valid(kind, delta):
                out[kind] = dict(samples=len(rows), status="incomplete", dropped=delta["lost"])
                continue
            if kind == "fp16":
                result.update(kept_per_submit=round(delta["kept"] / delta["n"], 3),
                              fallback=delta["tried"] - delta["kept"])
            if kind == "compose":
                result.update(active=bool(a["on"]), tile_trial_used=bool(delta["kept"]),
                              viewport_bytes_avoided=120*delta["saved"],
                              scissor_bytes_avoided=108*delta["scissors"])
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
    from sheng.sheng_perf import connect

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
