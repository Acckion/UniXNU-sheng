#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline tests for feature gates, archive inputs and pre-refactor receipt binding."""
from itertools import product
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest

DEVICE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DEVICE / "scripts"))
from sheng_graphics import LEGACY, SELECTOR, Profile, check_package, kernel_interaction, select
from sheng_graphics.recipe import (RECIPE, RUNTIME_METAL, fingerprint, inputs, receipt,
                                   stages, verify_receipt)


class Selection(unittest.TestCase):
    def test_all_flag_combinations(self):
        for flags in product("01", repeat=len(LEGACY)):
            env = dict(zip(LEGACY, flags))
            if list(flags) != sorted(flags, reverse=True):
                with self.assertRaises(ValueError):
                    select(env)
                continue
            profile = Profile(flags.count("1"))
            self.assertEqual(profile, select(env))
            self.assertEqual(profile, select(dict(env, **{SELECTOR: profile.label})))
            self.assertEqual(profile, select({SELECTOR: profile.label}))
            self.assertEqual(kernel_interaction(env), profile >= Profile.INTERACTION)
            self.assertEqual(kernel_interaction({SELECTOR: profile.label}), profile >= Profile.INTERACTION)

    def test_independent_kernel_build(self):
        self.assertTrue(kernel_interaction({"SHENG_R26": "1"}))
        self.assertFalse(kernel_interaction({}))
        for env in ({SELECTOR: "r27"}, {SELECTOR: "base", LEGACY[0]: "1"},
                    {SELECTOR: "transitions", LEGACY[-1]: "0"}, {LEGACY[1]: "true"}):
            with self.assertRaises(ValueError):
                select(env)

    def test_package_checks_each_probe(self):
        keys = ("ui_probe", "texture_probe", "interaction_probe", "portrait_probe", "edge_probe")
        for profile in Profile:
            env = {SELECTOR: profile.label}
            probes = {name: profile >= n for n, name in enumerate(keys, 1)}
            check_package(env, probes)
            for name in keys:
                with self.assertRaises(ValueError):
                    check_package(env, {**probes, name: not probes[name]})
        with self.assertRaises(ValueError):
            check_package({"SHENG_R26E": "1"}, {"edge_probe": True})


class Recipe(unittest.TestCase):
    def test_each_selected_patch_is_reviewed_and_ordered(self):
        doc = stages(DEVICE)
        bindings = tomllib.loads((DEVICE / RECIPE / "equivalence.toml").read_text())
        for profile in Profile:
            items = list(inputs(DEVICE, doc, profile))
            record = receipt(items)
            self.assertEqual(fingerprint(record), bindings[profile.label]["current"])
            self.assertEqual(profile, verify_receipt(DEVICE, record, RUNTIME_METAL))
            for bad in ({"original": "wrong"}, {"extra": True}, {"patches": {}},
                        {"patches": dict(reversed(list(record["patches"].items())))},
                        {"patches": {**record["patches"], items[-1][0].name: "f" * 64}}):
                with self.assertRaises(ValueError):
                    verify_receipt(DEVICE, {**record, **bad}, RUNTIME_METAL)
        self.assertEqual({p for p, _ in items if p.parent.name == "runtime"},
                         set((DEVICE / RECIPE / "runtime").glob("*.patch")))

    def test_missing_or_modified_input(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / RECIPE / "runtime"
            target.mkdir(parents=True)
            doc = stages(DEVICE)
            path = target / doc["stage"][0]["input"][0]["file"]
            with self.assertRaises(FileNotFoundError):
                list(inputs(root, doc, Profile.BASE))
            path.write_text("corrupt")
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                list(inputs(root, doc, Profile.BASE))


if __name__ == "__main__":
    unittest.main()
