#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay four-slot display plans with mock MMIO. Times cover canScanout alone."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASE = "e2e163bbc8a74283713b24c013016a81330f37eb"
BACKEND = "package/ShengDpu9Backend.cpp"
FIXTURE = "package/tests/sheng_dpu9_backend_host.cpp"
MASKS = (1, 3, 4, 9)
N = 40000
BODY = r"""
    constexpr unsigned slots = native_dpu::kMaxLayers;
    static_assert(slots == 4u);
    const bool replay = argc == 1;
    for (unsigned mask : {1u, 3u, 4u, 9u}) {
        native_dpu::LayerDesc table[slots]{};
        const unsigned first = __builtin_ctz(mask);
        unsigned active = 0;
        for (unsigned i = 0; i < slots; ++i)
            if (mask & (1u << i)) table[i] = layers[active++];
        auto validate = [&](unsigned i) {
            table[first].iova = (i & 1u) ? 0x14000000u : 0x10000000u;
            return ops->canScanout(ops->context, table, slots);
        };
        const auto h = sheng_dpu_perf[4], m = sheng_dpu_perf[5], b = sheng_dpu_perf[6];
        if (!replay) {
            for (unsigned i = 0; i < 2048; ++i) assert(validate(i));
            const auto start = std::chrono::steady_clock::now();
            unsigned n = 0;
            for (unsigned i = 0; i < LOOPS; ++i) n += validate(i);
            const auto dt = std::chrono::steady_clock::now() - start;
            assert(n == LOOPS);
            std::printf("%u %.4f\n", mask, std::chrono::duration<double, std::nano>(dt).count() / LOOPS);
            continue;
        }
        for (unsigned i = 0; i < 32; ++i) {
            assert(validate(i));
            uint64_t hint = 0, confirm = 0;
            assert(ops->present(ops->context, table, slots, false, &hint));
            assert(!ops->pollLatched(ops->context, &confirm));
            mock.mdp[sm8550_dpu9::ctlBase(0u) + sm8550_dpu9::kCtlFlush] = 0u;
            assert(ops->pollLatched(ops->context, &confirm));
            assert(confirm > hint && gDpu9.liveKeyCount == active);
            for (unsigned j = 0; j < gDpu9.lastPlan.count; ++j) {
                const auto &a = gDpu9.lastPlan.items[j];
                assert(a.layer < slots && (mask & (1u << a.layer)));
                const uint32_t reg = a.rect ? sm8550_dpu9::kSsppSrc1Addr : sm8550_dpu9::kSsppSrc0Addr;
                assert(mock.mdp.at(sm8550_dpu9::ssppBase(a.pipe) + reg) == table[a.layer].iova);
            }
            std::printf("frame %u %u %u %u\n", mask, i, gDpu9.liveKeyCount, mock.barriers);
            for (const auto &write : registerLog)
                std::printf("%u %u %u\n", write.bank, write.offset, write.value);
            registerLog.clear();
        }
        std::fprintf(stderr, "%u %u %u %u\n", mask,
            unsigned(sheng_dpu_perf[4] - h), unsigned(sheng_dpu_perf[5] - m),
            unsigned(sheng_dpu_perf[6] - b));
        table[first].iova = 0;
        assert(!ops->canScanout(ops->context, table, slots));
        uint64_t hint = 0;
        assert(!ops->present(ops->context, table, slots, true, &hint));
    }
}
"""


def fixture():
    data = (ROOT / FIXTURE).read_text().split("    assert(ops->canScanout(ops->context, layers, 2u));", 1)
    assert len(data) == 2 and "int main() {" in data[0]
    code = data[0].replace("int main() {", "int main(int argc, char **) {")
    code = code.replace("namespace {", """#include <chrono>
#include <vector>
namespace {
struct Write { unsigned bank, offset, value; };
std::vector<Write> registerLog;""", 1)
    for fn, bank in (("mWrMdss", "0u"), ("mWrMdp", "1u"), ("mWrDsi", "2u + i")):
        start = code.index("{", code.index(" " + fn + "(")) + 1
        code = code[:start] + " registerLog.push_back({" + bank + ", o, v}); " + code[start:]
    return code + BODY


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("gop", type=Path)
    ap.add_argument("sm8550", type=Path)
    ap.add_argument("--pairs", type=int, default=11, choices=range(3, 42))
    args = ap.parse_args()
    versions = {
        "r19": subprocess.check_output(["git", "show", f"{BASE}:{BACKEND}"], cwd=ROOT),
        "r20": (ROOT / BACKEND).read_bytes(),
    }
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        cpp = folder / "tests/run.cpp"
        cpp.parent.mkdir()
        cpp.write_text(fixture())
        metrics = {}
        trace = {}
        for name, payload in versions.items():
            (folder / "ShengDpu9Backend.cpp").write_bytes(payload)
            subprocess.run(["clang++", "-O2", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            f"-DLOOPS={N}", "-I", args.gop, "-I", args.sm8550,
                            cpp, "-o", folder / name], check=True)
            p = subprocess.run([folder / name], capture_output=True, check=True)
            trace[name] = p.stdout
            metrics[name] = {row[0]: row[1:] for row in (list(map(int, line.split()))
                             for line in p.stderr.splitlines())}
            assert tuple(metrics[name]) == MASKS
            assert all(x == ([0, 0, 64] if name == "r19" else [63, 1, 0])
                       for x in metrics[name].values())
        assert trace["r19"] == trace["r20"] and trace["r20"].count(b"frame ") == 128
        samples = {k: {m: [] for m in MASKS} for k in versions}
        for i in range(args.pairs):
            for name in (list(versions) if i % 2 == 0 else reversed(versions)):
                raw = subprocess.check_output([folder / name, "time"])
                for line in raw.splitlines():
                    mask, ns = line.split()
                    samples[name][int(mask)].append(float(ns))
        results = []
        for mask in MASKS:
            a, b = samples["r19"][mask], samples["r20"][mask]
            assert len(a) == len(b) == args.pairs and min(a+b) > 0
            results.append(dict(mask=mask, r19_ns=round(median(a), 2), r20_ns=round(median(b), 2),
                                change_pct=round(100 * (median(b) / median(a) - 1), 2),
                                faster_pairs=sum(y < x for x, y in zip(a, b))))
        print(json.dumps(dict(kind="host canScanout only, synthetic RGB", base=BASE, frames=128,
                              ordered_writes=len(trace["r20"].splitlines()) - 128,
                              trace_sha256=hashlib.sha256(trace["r20"]).hexdigest(),
                              pairs=args.pairs, loops=N, hits_misses_bypasses=metrics,
                              samples=results), indent=2))


if __name__ == "__main__":
    main()
