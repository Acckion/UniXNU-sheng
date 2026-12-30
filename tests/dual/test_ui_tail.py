# SPDX-License-Identifier: MIT
"""A previous session can be incomplete even with a correct current header."""
import json
import unittest

from test_ui_policy import line, perf
from sheng import sheng_ui_tail as tail


class PreviousBoot(unittest.TestCase):
    def setUp(self):
        self.buf = bytearray((33 + 8*16)*4096)
        self.header = dict(slots_written=2, tag=b"rf01b-18")
        self.usb = [perf.parse(line(n)) for n in (1, 2, 3, 5)]
        for i in range(1, 6):
            self.put(i)

    def put(self, i, tag="dual-g25", extra=b"", **change):
        s = (f"#slot {i} t={2*i}s tag={tag}\n".encode() + line(i, **change) +
             b"[gpu clients] PrivateName 1/0/1 s1 0M r0 MercuryPosterExtens 2/0/1 s2 0M r0\n"
             b"[gpu tables] mode 2 live 18 peak 30\n"
             b"[gpu slow] fence=320 pid=28 src=1 lvl=0\n"
             b"[gpu slow] fence=321 pid=19 src=0 lvl=3\n"
             b"[fence wait] calls=12 timeouts=2 last timed-out fence=279 gpu wrote=271\n"
             + extra + b"\0")
        at = (33 + 16*i)*4096
        self.buf[at:at+len(s)] = s

    def run_report(self):
        return tail.report(bytes(self.buf), self.header, self.usb, "R25G")

    def test_anchors_and_numeric_extraction(self):
        info = self.run_report()
        self.assertEqual(info['continuous'], [1, 5])
        self.assertEqual(info['usb_verified'], 3)
        self.assertEqual(info['added'], [4])
        self.assertEqual(info['residual_samples'], 4)
        self.assertFalse(info['prior_commit_known'])
        self.assertFalse(info['later_activity_known'])
        last = info['final_intervals'][-1]
        self.assertEqual(last['gpu_tables'], 18)
        self.assertEqual(last['latest_slow_cp_fence'], 320)
        self.assertEqual(last['poster_clients'], {'opens': 2, 'refused': 0, 'closes': 1})
        self.assertEqual(last['inner_timeouts'], 2)
        self.assertEqual(last['last_inner_fence'], 279)
        self.assertNotIn('PrivateName', json.dumps(info))
        self.assertIsNone(last['wake_deadlines'])

    def test_multiple_counter_rows(self):
        self.put(5, extra=(b"[gpu tables] mode 2 live 19 peak 30\n"
                           b"[gpu clients] MercuryPosterExtens 7/1/0 s2 2M r0\n"))
        last = self.run_report()['final_intervals'][-1]
        self.assertIsNone(last['gpu_tables'])
        self.assertIsNone(last['poster_clients'])

    def test_unknown_or_wrapped_header(self):
        for header in (dict(tag=b'dual-g25'), dict(slots_written=509), dict(slots_written=0)):
            with self.subTest(k=header), self.assertRaises(ValueError):
                tail.report(bytes(self.buf), self.header | header, self.usb, 'R25G')

    def test_mixed_or_lossy(self):
        for options in (dict(start_us=555), dict(tag="dual-u25"), dict(lost=[1, 0, 0]),
                        dict(events=[0, 4])):
            with self.subTest(k=options), self.assertRaises(ValueError):
                self.put(4, **options)
                self.run_report()

    def test_usb_disagrees(self):
        self.put(3, touch=[2, 10])
        with self.assertRaises(ValueError):
            self.run_report()

    def test_no_adjacent_usb_anchors(self):
        self.usb.pop(2)
        with self.assertRaises(ValueError):
            self.run_report()

    def test_no_trailing_extrapolation(self):
        self.usb.append(perf.parse(line(6)))
        with self.assertRaises(ValueError):
            self.run_report()
