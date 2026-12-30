#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe display capability and numeric R25 and R26 events over USB."""
import argparse
import asyncio
import json
import math
import os
from pathlib import Path
import struct
import time
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_metal_stats as metal
from sheng import sheng_perf as perf
from sheng import sheng_refresh as refresh

PANEL = ("supports-apt",)
MOUNT = ("display-rotation", "display-scale", "surface-type")
CHOSEN = ("display-rotation", "display-boot-rotation", "display-scale", "dot-pitch", "dot-pitch-float")
GESTALT = ("SupportsPerseus", "MainScreenScale", "MainScreenWidth", "MainScreenHeight")
SOURCES = {"backboardd": ("blur", "compose", "rotpath", "rotpack", "rotsample", "rotflow", "fsuv",
                          "fsmix", "rotcost", "fsemit", "fsedge", "fsdrop"),
           "SpringBoard": ("screen",), "Preferences": ("screen",)}


def allowed(data, keys):
    """Read exact named scalars. No console output of source structures."""
    values = {}
    todo = [(0, data)]
    while todo:
        depth, item = todo.pop()
        if depth > 12:
            continue
        if type(item) is dict:
            for key, value in item.items():
                if key in keys:
                    if type(value) is bytes and len(value) == 4:
                        value, = struct.unpack("<f" if key == "dot-pitch-float" else "<I", value)
                    if (type(value) in (int, float, bool) and 0 <= value <= 16384 and
                            math.isfinite(value) and (key not in ("SupportsPerseus", "supports-apt")
                                                      or value in (0, 1))):
                        if key in values and values[key] != value:
                            values[key] = None
                        else:
                            values[key] = value
                elif type(value) in (dict, list):
                    todo.append((depth+1, value))
        elif type(item) is list:
            todo.extend((depth+1, x) for x in item)
    return {k: values.get(k) for k in keys}


def release(chosen):
    if not isinstance(chosen, dict):
        return None
    args = chosen.get("boot-args")
    if type(args) is bytes and len(args) <= 4096:
        args = args.rstrip(b"\0").decode("ascii", "replace")
    if type(args) is not str or len(args) > 4096 or not args.isascii() or "\0" in args:
        return None
    try:
        tag = refresh.profile(args.split())
    except ValueError:
        return None
    return next((name for name, t in refresh.RELEASES.items() if tag == t), None)


async def capabilities(phone):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    result = {"source_status": {}}
    for name, keys in (("disp0", PANEL), ("display0", MOUNT), ("chosen", CHOSEN), ("gestalt", GESTALT)):
        status = "read"
        try:
            async with asyncio.timeout(6):
                async with DiagnosticsService(phone) as service:
                    data = (await service.mobilegestalt(list(keys)) if name == "gestalt"
                            else await service.ioregistry(name=name))
        except Exception as error:
            data = None
            status = ("deprecated" if type(error).__name__ == "DeprecationError"
                      else "unavailable")
        if name == "chosen":
            result["release_if_reported"] = release(data)
        result[name] = allowed(data, keys)
        if status == "read" and all(v is None for v in result[name].values()):
            status = "no-matching-fields"
        result["source_status"][name] = status
    return result


def exclusive(path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii")


async def filtered(events, stream, name, pid, start, end):
    """Each relay is PID-filtered. Only predeclared numeric messages survive."""
    records = []
    timeout = asyncio.timeout_at(end)
    status = "disconnected"
    try:
        async with timeout:
            async for event in events:
                if event.pid != pid:
                    continue
                row = metal.decode(event.message)
                if row is None or row[0] not in SOURCES[name]:
                    continue
                entry = (round(1000 * (time.monotonic() - start)), *row)
                print(json.dumps(entry, separators=(",", ":")), file=stream, flush=True)
                records.append(entry)
    except TimeoutError:
        if not timeout.expired():
            raise
        status = "duration"
    summary = metal.summarize(records)
    return dict(end=status, **{k: summary[k] for k in SOURCES[name]})


async def relay(phone, name, pid, folder, start, end):
    from pymobiledevice3.services.os_trace import OsTraceService
    with exclusive(folder / (name + ".jsonl")) as stream:
        try:
            async with asyncio.timeout(12) as connection:
                async with OsTraceService(phone) as service:
                    connection.reschedule(end+4)
                    return await filtered(service.syslog(pid=pid), stream, name, pid, start, end)
        except TimeoutError:
            return {"end": "service-unavailable"}
        except OSError:
            return {"end": "disconnected"}


async def capture(folder, seconds, probe_only):
    """Use sheng_perf's single-device, paired, version-matched connection."""
    from pymobiledevice3.services.os_trace import OsTraceService
    async with asyncio.timeout(15):
        phone = await perf.connect()
    try:
        result = await capabilities(phone)
        with exclusive(folder / "display.json") as stream:
            print(json.dumps(result, sort_keys=True), file=stream)
        if probe_only:
            return result
        if result["release_if_reported"] not in ("R25U", "R25B", "R25G", "R25T", "R26", "R26B", "R26C", None):
            raise ValueError("UI plugin missing")
        async with asyncio.timeout(12):
            async with OsTraceService(phone) as catalog:
                listing = (await catalog.get_pid_list())["Payload"]
        pids = {}
        for name in SOURCES:
            try:
                pids[name] = metal.pid_for(listing, name)
            except ValueError:
                result[name] = {"end": "process-unavailable"}
        del listing
        if "backboardd" not in pids:
            raise ValueError("missing compositor")
        loop = asyncio.get_running_loop()
        start = time.monotonic()
        end = loop.time() + seconds
        results = await asyncio.gather(*(relay(phone, n, pid, folder, start, end)
                                        for n, pid in pids.items()), return_exceptions=True)
        for name, value in zip(pids, results):
            result[name] = value if isinstance(value, dict) else {"end": "unavailable"}
        with exclusive(folder / "summary.json") as stream:
            print(json.dumps(result, indent=2, sort_keys=True), file=stream)
        return result
    finally:
        await perf.close_usb(phone)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, help="a new private output directory")
    p.add_argument("--seconds", type=int, default=90)
    p.add_argument("--probe-only", action="store_true", help="display scalars only, no event streams")
    a = p.parse_args()
    if not 1 <= a.seconds <= 300:
        p.error("choose 1 to 300 seconds")
    try:
        a.folder.mkdir(mode=0o700)
        data = asyncio.run(capture(a.folder, a.seconds, a.probe_only))
    except Exception:
        p.error("unable to start or finish the local diagnostic session")
    print(json.dumps(data, indent=2, sort_keys=True))
    if not a.probe_only and data["backboardd"].get("blur", {}).get("status") != "observed":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
