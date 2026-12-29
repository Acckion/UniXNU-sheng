#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""R23P to R24. Reconstruct valid PM4 batches and compare all output arrays."""
import argparse
import filecmp
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile

from viewport import source
from pm4 import FLAGS, run

PIN = ("c7eb8d3d2b63ee1abdf2787f440426d5bf2fbd1c44bf97ce2ee7be553e79ebd2",
       "9cb3658e3a37533386e222ea5439d4674037ca7d73b8049741d727c6a9077654")
HERE = Path(__file__).resolve().parent
STEMS = ["ib_writer", "sysmem_3d", "gmem_a740", "ubwc_a740", "descriptors_a740", "emitter"]


def fixture(cpp, candidate):
    s = source(cpp, True).split("#ifdef CANDIDATE")[0]

    def edit(a, b):
        nonlocal s
        if s.count(a) != 1:
            raise ValueError(a)
        s = s.replace(a, b)

    edit("unsigned mode = 0,", """bool tables=false, cold=false;
    const bool bench = std::getenv("SHENG_BENCH")!=nullptr;
    FILE *packets=bench?nullptr:std::fopen("streams.bin","wb");
    assert(bench||packets);
    uint32_t copies=1;
    unsigned mode = 0,""")
    edit("0x000000019E000000ULL","0x00000001A1000000ULL")
    edit("0x000000019E010000ULL","0x00000001A1010000ULL")
    edit("uint64_t bo_sz = static_cast<uint64_t>(stride) * H;",
         """// Use a valid aligned pitch even for a 3048-pixel linear target.
            stride = (stride + 255u) & ~255u;
            uint64_t bo_sz = static_cast<uint64_t>(stride) * H;""")
    edit("assert(nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res) == NM_EMIT_OK);",
         """const auto rc = nm_pm4_a740_emit_batch(blob.data(), blob.size(), as_gen, &cfg, &res);
            if(rc!=NM_EMIT_OK){
                std::fprintf(stderr, "emission error %u at %ux%u fmt=%u layout=%u load=%u draws=%u "
                             "mode=%u route=%u a750=%u copies=%u tables=%u",unsigned(rc),W,H,
                             fmt,layout,load_act,draws,mode,route,a750,copies,tables);
                std::abort();
            }""")
    edit("auto blob = build_batch(", """if (copies>1) {
                auto original=cmds;
                cmds.clear();
                for(unsigned j=0;j<copies;j++) {
                    for (auto copy:original) {
                        // The 45-pass stress case uses 29 explicit and 16 default viewports.
                        if (copies==45 && (j*19u)%45u>=29u &&
                            copy.opcode==NM_CMD_SET_VIEWPORT_SCISSOR) continue;
                        copy.pass_id=j+1;
                        if(copy.opcode==NM_CMD_BEGIN_PASS || copy.opcode==NM_CMD_END_PASS)
                            copy.inline_args[0]=j+1;
                        cmds.push_back(copy);
                    }
                }
            }
            auto blob = build_batch(""")
    edit("cfg.flags = NM_PM4_EMIT_FLAG_GMEM_IB2 | NM_PM4_EMIT_FLAG_NO_RELOC_TABLES;",
         """cfg.flags = NM_PM4_EMIT_FLAG_GMEM_IB2;
            if (!tables) cfg.flags |= NM_PM4_EMIT_FLAG_NO_RELOC_TABLES;""")
    edit("nm_pm4_a740_result_free(&res);", r"""if(!bench){
                auto save=[&](const auto *p,uint32_t n) {
                    assert(std::fwrite(&n,sizeof(n),1,packets)==1);
                    if(n) assert(p && std::fwrite(p,sizeof(*p),n,packets)==n);
                };
                save(res.words,res.word_count);
                save(res.ib2_words,res.ib2_word_count);
                save(res.ib2_patches,res.ib2_patch_count);
                save(res.segments,res.segment_count);
                save(res.relocs,res.reloc_count);
                save(res.bo_refs,res.bo_ref_count);
                save(res.fences,res.fence_count);
            } else {
                // Use the driver's in-process borrowed call, with the same input each time.
                using Clock=std::chrono::steady_clock;
                constexpr unsigned warm=64, count=400;
                uint64_t total=0;
                auto emit=[&]() {
                    NmPm4SegmentedResult tmp{};
                    assert(nm_pm4_a740_emit_batch_inprocess_borrowed(blob.data(),blob.size(),as_gen,&cfg,&tmp)==NM_EMIT_OK);
                    total+=tmp.word_count;
                    nm_pm4_a740_release_borrowed();
                };
                for(unsigned i=0;i<warm;i++) emit();
                const auto start=Clock::now();
                for(unsigned i=0;i<count;i++) emit();
                const auto ns=std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
                assert(total==uint64_t(count+warm)*res.word_count && out_st.sysmem_emitted==45u);
                std::printf("%u %.4f\n",res.word_count,ns*1e-3/count);
            }
            nm_pm4_a740_result_free(&res);""")
    return ('#include <chrono>\n'+('#define STATE_REPLAY 1\n' if candidate else '') +
            s + HERE.joinpath("state_suite.inc").read_text() + '\n}\n')


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(tree, candidate, out, env, san):
    cpp = tree / "cpp/pm4-a740"
    assert digest(cpp / "src/emitter.cpp") == PIN[candidate]
    includes = [tree / "schema/include", cpp / "include",
                cpp / "third_party/mesa-registers/generated", cpp / "tests"]
    cxx = ["clang++", *[v for v in FLAGS if v.startswith(("-std=", "-W"))]]
    for path in includes:
        cxx.extend(["-I", str(path)])
    if san == "opt":
        flags = ["-O3", "-fno-exceptions", "-fno-rtti", "-fno-unwind-tables",
                 "-fno-asynchronous-unwind-tables", "-fno-stack-protector"]
    else:
        flags = ["-O1", "-fsanitize=" + san, "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
    # Keep assertions on in both harnesses even when the production objects
    # are at release settings.
    release = ["-DNDEBUG"] if san == "opt" else []
    objects = []
    for name in STEMS:
        obj = str(out / (name + ".o"))
        run(cxx + flags + release + ["-c", str(cpp / "src" / (name + ".cpp")), "-o", obj], out, env)
        objects.append(obj)
    if candidate:
        exe = str(out / "state")
        run(cxx + flags + [str(HERE / "reset_state.cpp"), *objects, "-o", exe], out, env)
        if san != "opt":
            print(run([exe], out, env), file=sys.stderr)
    source_path = out / "case.cpp"
    source_path.write_text(fixture(cpp, candidate))
    exe = str(out / "replay")
    run(cxx + flags + [str(source_path), *objects, "-o", exe], out, env)
    return exe


def exercise(pair, out, env):
    results = {}
    fields = ("batches", "sys", "gmem", "a750", "hit", "split", "big")
    for name, exe in zip(("base", "candidate"), pair):
        d = out / name
        output = run([exe, *[str(d / f"{i}.rd") for i in range(10)]], d, env)
        if "PASS: pm4_a740_test" not in output:
            raise ValueError("upstream suite failed")
        for off in ((False, True) if name == "candidate" else (False,)):
            tag = "disabled" if off else name
            opts = dict(env, NATIVE_METAL_DISABLE_SHENG_STATE="1") if off else env
            line = run([exe], d, opts).strip()
            data = d / "streams.bin"
            filecmp.clear_cache()
            if tag != "base" and not filecmp.cmp(out / "base/streams.bin", data, shallow=False):
                raise ValueError(f"{tag} PM4 arrays differ from R23P")
            vals = list(map(int, line.split()))
            results[tag] = dict(zip(fields, vals, strict=True), sha256=digest(data), bytes=data.stat().st_size)
    ref, y = results["base"], results["candidate"]
    assert results["disabled"] == ref and y["hit"] == ref["sys"] and 0 < y["split"] < y["hit"]
    assert ref == dict(y, hit=0, split=0) and ref["gmem"] and ref["big"] and ref["a750"]
    assert ref["batches"] == 6957
    return {"upstream_suites": 2, "cold_start": 1, "builds": results, "device_tested": False,
            "byte_comparison": True}


def summary(rows):
    delta = [r["control_us"] - r["candidate_us"] for r in rows]
    pct = [100 * d / r["control_us"] for d, r in zip(delta, rows)]
    return dict(control_us=statistics.median(r["control_us"] for r in rows),
                candidate_us=statistics.median(r["candidate_us"] for r in rows),
                median_paired_delta_us=statistics.median(delta),
                median_paired_pct=statistics.median(pct),
                faster_pairs=sum(v > 0 for v in delta), pairs=len(rows), samples=rows)


def benchmark(pair, out, env):
    report = {"kind": "host-only 45-pass microbenchmark, no GPU execution"}
    # Each row rotates between all six execution orders. The disabled case
    # holds logging, compiler and binary layout constant within this build.
    orders = ((0,1,2), (2,1,0), (1,2,0), (0,2,1), (2,0,1), (1,0,2))
    for case, label in (("small", "borrowed_45"), ("panel", "panel_45")):
        measurements = []
        words = set()
        opts = dict(env, SHENG_BENCH=case)
        disabled = dict(opts, NATIVE_METAL_DISABLE_SHENG_STATE="1")
        for repeat in range(26):
            timings = [None] * 3
            for idx in orders[repeat % len(orders)]:
                args = [pair[0] if idx == 0 else pair[1]]
                line = run(args, out, disabled if idx == 2 else opts).split()
                words.add(int(line[0]))
                timings[idx] = float(line[1])
            if repeat >= 2:
                measurements.append(dict(zip(("control_us", "candidate_us", "disabled_us"), timings)))
        if len(words) != 1:
            raise ValueError("batch lengths differ")
        report[label] = summary(measurements)
        report[label]["batch_words"] = words.pop()
        report[label + "_vs_disabled"] = summary([
            dict(control_us=r["disabled_us"], candidate_us=r["candidate_us"])
            for r in measurements])
    raw = run([str(out/"candidate/state"), "--bench"], out, env)
    for mode, name in enumerate(("vector_per_reset", "ring_per_reset")):
        cases = [dict(control_us=float(a)/1000, candidate_us=float(b)/1000)
                 for flag, i, a, b in (line.split() for line in raw.splitlines()) if int(flag) == mode]
        assert len(cases) == 24
        report[name] = summary(cases)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("r23p", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--mode", choices=("address,undefined", "thread", "opt"), default="address,undefined")
    a = p.parse_args()
    if not __debug__:
        raise ValueError("host checks need assertions")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NM_", "SHENG_BENCH", "NATIVE_METAL_"))}
    with tempfile.TemporaryDirectory() as t:
        folder = Path(t).resolve()
        env.update(TMPDIR=t, UBSAN_OPTIONS="halt_on_error=1", TSAN_OPTIONS="halt_on_error=1")
        bins = []
        for name, path in [("base", a.r23p), ("candidate", a.candidate)]:
            (folder / name).mkdir()
            bins.append(build(path.resolve(), name == "candidate", folder / name, env, a.mode))
        result = exercise(bins, folder, env)
        if a.mode == "opt":
            result["timing"] = benchmark(bins, folder, env)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
