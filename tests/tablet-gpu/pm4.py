# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare the two pinned PM4 emitters with upstream fixtures, entirely on the host."""
from pathlib import Path
import os
import subprocess

FLAGS = ["-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers",
         "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]


def run(cmd, cwd, env):
    result = subprocess.run(cmd, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError(f"{cmd[0]} failed ({result.returncode})\n{result.stdout[-700:]}\n{result.stderr[-1600:]}")
    return result.stdout


def pm4(base, comparison, work):
    """Compile the unmodified suite plus a second entry point reusing its two lambdas."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NM_", "NATIVE_METAL_"))}
    env.update(TMPDIR=str(work), UBSAN_OPTIONS="halt_on_error=1")
    cpp = base / "cpp/pm4-a740"
    src = cpp / "src"
    suite = cpp / "tests/pm4_a740_test.cpp"
    text = suite.read_text()
    start = text.index("    auto count_events = ", text.index("void test_pr71_fastsync_a740_vsc_gate_and_etc2_astc()"))
    helpers = text[start:text.index("    auto count_pkt7 = ", start)]
    start = text.index("        auto run_p21_case = ", start)
    helpers += text[start:text.index("        NmPm4PassEmitStats st{};", start)]
    # Leave the assertions and original entry point intact for the complete test.
    fixture = work / "ab.cpp"
    fixture.write_text('#define main upstream_main\n#include "pm4_a740_test.cpp"\n#undef main\n'
                       'int main(int argc, char **argv) {\n'
                       '    if (argc > 1) return upstream_main(argc, argv);\n'
                       + helpers + Path(__file__).with_name("vsc_cases.inc").read_text() + '\n}\n')
    cxx = ["clang++", *FLAGS, "-I", str(base / "schema/include"), "-I", str(cpp / "include"),
           "-I", str(cpp / "third_party/mesa-registers/generated"), "-I", str(suite.parent)]
    objects = [src / (n + ".cpp") for n in ("ib_writer", "sysmem_3d", "gmem_a740", "ubwc_a740", "descriptors_a740")]
    objects.append(fixture)
    run(cxx + ["-c"] + [str(path) for path in objects], work, env)
    results = {}
    for label, tree in [("baseline", base), ("pr138", comparison)]:
        folder = work / label
        folder.mkdir()
        binary = folder / "pm4-test"
        run(cxx + [str(tree / "cpp/pm4-a740/src/emitter.cpp")] +
            [str(work / (p.stem + ".o")) for p in objects] + ["-o", str(binary)], work, env)
        lines = run([str(binary), *[str(folder / f"{i}.rd") for i in range(10)]], folder, env)
        if "PASS: pm4_a740_test" not in lines:
            raise ValueError("missing pm4_a740_test success marker")
        result = {"suite_ok": True, "routes": {}}
        for mode, overrides in [
            ("default", {}),
            ("vsc_only", {"NATIVE_METAL_DISABLE_HW_VSC": "0"}),
            ("isolate_promotion", {"NATIVE_METAL_DISABLE_HW_VSC": "0", "NATIVE_METAL_VSC_GMEM_TILED_1X": "0"}),
            ("vsc_ui", {"NATIVE_METAL_DISABLE_HW_VSC": "0", "NATIVE_METAL_PREFER_SYSMEM_1X": "1"}),
            ("vsc_no_promotion", {"NATIVE_METAL_DISABLE_HW_VSC": "0", "NATIVE_METAL_A740_VSC_PROMOTE": "0"}),
        ]:
            rows = run([str(binary)], folder, {**env, **overrides}).splitlines()
            routes = {}
            for row in rows:
                width, draws, kind, gmem, events = map(int, row.split())
                tag = str(width) + ("clear", "load", "linear")[kind] + str(draws)
                routes[tag] = {"gmem": gmem, "vsc_starts": events}
            if len(routes) != 60:
                raise ValueError(f"expected 60 PM4 fixtures for {label} {mode}")
            result["routes"][mode] = routes
        results[label] = result
    routes = results["baseline"]["routes"]
    expected = {f"{w}clear{d}" for w in (1024, 1280) for d in (12, 16, 32)}
    for mode, reference in routes.items():
        candidate = results["pr138"]["routes"][mode]
        changed = {tag for tag in reference if reference[tag] != candidate[tag]}
        if changed != (expected if mode == "isolate_promotion" else set()):
            raise ValueError(f"unexpected route differences in {mode}: {sorted(changed)}")
        for tag in changed:
            if reference[tag] != {"gmem": 0, "vsc_starts": 0} or candidate[tag] != {"gmem": 1, "vsc_starts": 1}:
                raise ValueError(f"promotion direction changed for {tag}")
    return results
