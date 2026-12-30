# SPDX-License-Identifier: MIT
"""Check UI observation, display cadence and disconnect handling without USB."""
import asyncio
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sheng import sheng_cadence as pacing
from sheng import sheng_ui_session as session
from test_perf import line2

perf = session.perf
OPTS = "vsync=120 vsync-fixed=0 dpu-vblank=1 dpu-scanout=2 dpu-layers=2"
SCREEN = ("nmv2-sheng-screen-v1 n=7 pw=3048 ph=2032 fw=1524 fh=1016 cw=1524 ch=1016 "
          "sw=1524 sh=1016 ww=1524 wh=1016 ori=1 locked=0 scale100=200 native100=200 "
          "maxfps=120 low=0 thermal=0")
BLUR = ("nmv2-sheng-blur-v1 n=256 policy=0 rt=1 rt3=1 frag=1 fr3=0 cs=5 cap=4 "
        "rd=3 fb=2 g1=0 g3=1 sh=0 other=2 match=1")


class Scalars(unittest.TestCase):
    def test_exact_names_and_valid_types(self):
        source = [{"device": "private", "supports-apt": b"\1\0\0\0", "MainScreenHeight": 2032},
                  {"dot-pitch-float": struct.pack("<f", 294), "display-scale": 2,
                   "display-rotation": 0, "display-boot-rotation": bytes(4),
                   "identifier": b"private", "dot-pitch": "294"}]
        self.assertEqual(session.allowed(source, session.PANEL), {"supports-apt": 1})
        self.assertEqual(session.allowed(source, session.CHOSEN), {
            "dot-pitch-float": 294.0, "display-scale": 2, "dot-pitch": None,
            "display-rotation": 0, "display-boot-rotation": 0})
        self.assertEqual(session.allowed(source, session.GESTALT)["MainScreenHeight"], 2032)
        for v in (b"\1", -1, 16385, "1", float("inf"), float("nan"), (1,), 3):
            self.assertEqual(session.allowed({"supports-apt": v}, session.PANEL), {"supports-apt": None})
        ambiguous = [{"supports-apt": n} for n in (1, 0, 1)]
        self.assertIsNone(session.allowed(ambiguous, session.PANEL)["supports-apt"])
        value = {"supports-apt": 1}
        for _ in range(13):
            value = [value]
        self.assertIsNone(session.allowed(value, session.PANEL)["supports-apt"])

    def test_identity_needs_full_boot_policy(self):
        args = "build-tag=dual-u25 " + OPTS
        self.assertEqual(session.release({"boot-args": args.encode()+b"\0"}), "R25U")
        self.assertEqual(session.release({"boot-args": args.replace("u25", "b25")}), "R25B")
        for invalid in (None, 0, args + " vsync=120", args + "\0x", args[1:], "x"*4097, args+"界"):
            self.assertIsNone(session.release({"boot-args": invalid}))

    def test_files_are_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"out"
            with session.exclusive(p) as out:
                out.write("saved")
            self.assertEqual(p.stat().st_mode & 0o077, 0)
            with self.assertRaises(FileExistsError):
                session.exclusive(p)
            self.assertEqual(p.read_text(), "saved")

    def test_frame_intervals_are_not_stitched(self):
        result = pacing.cadence([8333, 8334, 16667, 8333, 25000, 33000, 41667, 100000])
        self.assertEqual(result["near_120hz_cycles"],
                         {"1": 3, "2": 1, "3": 1, "4": 1, "5": 1, "other": 1})
        self.assertEqual(result["consecutive_8ms"], 2)
        self.assertEqual(result["under_12ms"], 3)
        for v in (0, -1, 1.0, False):
            with self.assertRaises(ValueError):
                pacing.cadence([8333, v])

    def test_precision_at_window_boundary(self):
        result = pacing.cadence([7333, 7334, 9333, 9334])
        self.assertEqual(result["near_120hz_cycles"]["1"], 2)
        self.assertEqual(result["near_120hz_cycles"]["other"], 2)
        self.assertEqual(result["consecutive_8ms"], 2)


class Relay(unittest.IsolatedAsyncioTestCase):
    async def test_process_and_message_scoping(self):
        async def events():
            for pid, message in ((98, SCREEN), (99, "private"), (99, SCREEN+" text"),
                                 (99, BLUR), (99, SCREEN), (99, SCREEN+" private")):
                yield SimpleNamespace(pid=pid, message=message)
        for source, key in (("SpringBoard", "screen"), ("Preferences", "screen"), ("backboardd", "blur")):
            now = asyncio.get_running_loop().time()
            out = io.StringIO()
            summary = await session.filtered(events(), out, source, 99, now, now+1)
            self.assertEqual(summary["end"], "disconnected")
            self.assertEqual(len(out.getvalue().splitlines()), 1)
            _, kind, row = json.loads(out.getvalue())
            self.assertEqual(kind, key)
            self.assertNotIn("private", out.getvalue())
            self.assertTrue(all(type(v) is int for v in row.values()))
            if key == "screen":
                self.assertFalse(summary[key]["changes"][0]["orientation_matches_screen"])

    async def test_device_close_cancelled(self):
        # A transport whose own close waiter was cancelled must not discard the recording.
        phone = AsyncMock()
        phone.close.side_effect = asyncio.CancelledError()
        sample = perf.parse(line2(1))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"capture.jsonl"
            stop = Path(tmp)/"end"
            async def done(_): stop.touch()
            with patch.object(perf, "connect", return_value=phone), \
                    patch.object(perf, "read_usb", return_value=(sample, {})), \
                    patch.object(perf.asyncio, "sleep", side_effect=done):
                rows, meta = await perf.capture(30, p, 1, stop)
            self.assertEqual(meta["end"], "operator stop")
            self.assertEqual(rows, perf.load_rows(p))

    async def test_recorder_cancelled(self):
        started = asyncio.Event()
        async def closing():
            started.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(perf.close_usb(SimpleNamespace(close=closing)))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task


if __name__ == "__main__":
    unittest.main()
