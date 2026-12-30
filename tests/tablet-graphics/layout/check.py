#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Rebuild synthetic layout checks against a pristine or pre-patch sheng NativeMetal tree.
The optional upstream test mode preserves every assertion; a nonzero result propagates.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REL = Path("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm")
VARIANTS = ("base", "upstream", "private")
DIGESTS = {
    "7b08cd5acc758c9fe217583cff534ece9379ea5aacd2285fe90034f4c948e274": {
        "upstream": "dc6d2d08f1a7da10b75183f2d3d34c451593501ece99b078a7c2504a70af7bf3",
        "private": "7f99b7e2ada562aac9d9631b2d5914d15286f7c360dc9e997a308339d43dd833",
    },
    "c0600aba0c02224cdcc14a100c9a28e662effd6e4f088a34981f4e3008144802": {
        "upstream": "02552ae5f52a9be746ae8684a0501f0d12d853610509aa4936aa25bfec6f2ca4",
        "private": "65090eff346419b79f8395e2dd25ddb225aff90117904b59d28ea959e1c33642",
    },
}
PATCHES = {"private": "a95a2d373555c06287a849a4f67faa1d71586d98181b87c4cff32f772a173e31",
           "upstream": "360dca965cba3008d95f72fdf9159d990ba4ba260e907f75c62d892bc3365527"}
UPSTREAM = """test_tiled_subrect_texture_copy test_windowserver_linear_textures_all_geometries
test_bc1_to_bc7_textures_uploads_and_blits test_depth_stencil_buffer_texture_copies
test_iosurface_active_ro_then_rw_shadow_fallback test_a740_shared_rt_ubwc_gate_small_slab_and_wc_iosurface
test_a740_scheduled_present_and_ios_feature_sets test_tier2_null_desc_gpu_handle_and_heap_cs_only_tiled63
test_ubwc_rotation_eviction_ubw0_unpair_and_repromotion test_ubwc_companion_state_machine
test_ubwc_concurrency_and_backing_invariants test_live_ubwc_publisher_survives_idle_ttl_and_mempressure_and_fastpath""".split()


def expect(cond, why):
    if not cond:
        raise RuntimeError(why)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(root, out):
    base = root / REL
    h = digest(base)
    expect(h in DIGESTS, f"unexpected source {h}")
    for j in VARIANTS:
        d = out / j
        src = d / REL
        src.parent.mkdir(parents=True)
        shutil.copyfile(base, src)
        if j != "base":
            patch = (HERE.parents[2] / "patches/tablet-gpu/runtime/a740-private-sampling.patch"
                     if j == "private" else HERE.parent / "pr147-upstream.patch")
            expect(digest(patch) == PATCHES[j], f"unexpected patch {patch}")
            subprocess.run(["git", "apply", "--no-index", "--whitespace=error", patch], cwd=d, check=True)
            expect(digest(src) == DIGESTS[h][j], f"unexpected result {j}")
            subprocess.run(["git", "apply", "--no-index", "--reverse", "--check", patch], cwd=d, check=True)
        print(j, digest(src), flush=True)


def host_copy(src, policy):
    # The upstream pin defines the exact same host-only symbol twice. Collapse only
    # the byte-identical copy in our ephemeral macOS TU. Never change production sources.
    anchor = 'extern "C" uint32_t nm_v2_test_idle_iosurface_count(id devObj) {'
    a = src.index(anchor)
    body = src[a:src.index("\n}",a)+2]
    expect(src.count(body) == src.count(anchor) == 2, "expected identical host helper definitions")
    src = src.replace(body, "", 1)
    if policy in ("upstream", "private"):
        fn = "nm_v2_tiled63_mips_enabled" if policy == "private" else "nm_v2_shared_rt_ubwc_allowed"
        a = src.index("static inline BOOL " + fn + "(")
        b = src.index("\n}", a) + 2
        expect(src[a:b].count("#if defined(TARGET_OS_IOS) && TARGET_OS_IOS") == 1, "iOS policy guard changed")
        src = (src[:a]+'#pragma push_macro("TARGET_OS_IOS")\n#undef TARGET_OS_IOS\n#define TARGET_OS_IOS 1\n'
               + src[a:b] + '\n#pragma pop_macro("TARGET_OS_IOS")' + src[b:])
    return src


def build(root, out, env, unixnu, upstream):
    def run(*args):
        subprocess.run(args, cwd=out, env=env, check=True)

    def sdk(name):
        return subprocess.check_output(["xcrun","--sdk",name,"--show-sdk-path"], text=True).strip()

    mac = sdk("macosx")
    pm4, objc = root / "cpp/pm4-a740", root / REL.parent
    cargo = shutil.which("cargo") or "/opt/homebrew/opt/rustup/bin/cargo"
    env["PATH"] = str(Path(cargo).parent) + os.pathsep + env["PATH"]
    env.update(CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(out/"rust"), CARGO_INCREMENTAL="0",
               CARGO_PROFILE_DEV_DEBUG="0")
    run(cargo, "build","--locked","--offline","--manifest-path", root/"Cargo.toml",
        "-p","native-metal-v2-ffi","--features","host-mock")
    common = ["xcrun","clang++","-isysroot",mac,"-std=c++20","-Wall","-Wextra","-Werror",
              "-Wno-missing-field-initializers","-DNM_V2_HOST_TEST=1","-DNM_V2_NO_AIR_COMPILER=1",
              f"-I{root}/schema/include",f"-I{pm4}/include",f"-I{pm4}/third_party/mesa-registers/generated",
              f"-I{objc}",f"-fmodules-cache-path={out}/modules"]
    objects = []
    for name in ("ib_writer","emitter","sysmem_3d","gmem_a740","ubwc_a740","descriptors_a740"):
        objects.append(out/f"{name}.o")
        run(*common,"-c",pm4/f"src/{name}.cpp","-o", objects[-1])
    link = ["-isysroot",mac,f"-F{mac}/System/Library/PrivateFrameworks",*objects,
            out/"rust/debug/libnative_metal_v2_ffi.a","-framework","Foundation","-framework","Metal",
            "-framework","IOSurface","-framework","IOKit","-framework","OSLog","-Wl,-weak_framework,IOGPU"]
    arc = ["-fobjc-arc","-Wno-deprecated-declarations"]
    run(*common,*arc,"-c", HERE/"layout.mm","-o","layout.o")
    if upstream:
        test = objc/"tests/nmv2_objc_runtime_test.mm"
        expect(digest(test) == "471b9b84c4adbbc901c1ae31973e769168b290a15a913564fa740c642d10c2bb",
               "unexpected upstream test source")
        run(*common,*arc,"-c", test,"-o","upstream-tests.o")
    for variant in (*VARIANTS,"mac-private"):
        src = out/variant.removeprefix("mac-")/REL
        # The arm64e object uses the exact production TU with no mock or preprocessor adjustment.
        if unixnu and variant in ("private","upstream"):
            run("xcrun","clang++","-target","arm64e-apple-ios27.0","-isysroot",sdk("iphoneos"),
                "-std=c++20","-O2",*arc,f"-fmodules-cache-path={out}/modules-ios",
                f"-I{unixnu}/drivers/Adreno740",f"-I{unixnu}/drivers/GopFramebuffer",
                f"-I{root}/schema/include",f"-I{objc}",f"-I{root}/cpp/air-to-nir/include",
                "-c",src,"-o",f"{variant}-ios.o")
            run("xcrun","vtool","-show-build",f"{variant}-ios.o")
        (out/f"{variant}.mm").write_text(host_copy(src.read_text(),variant))
        run(*common,*arc,"-Wno-error=unused-function","-c", f"{variant}.mm","-o",f"{variant}.o")
        for suite in (["layout","upstream-tests"] if upstream else ["layout"]):
            run("xcrun","clang++",f"{variant}.o",f"{suite}.o",*link,"-o",f"{suite}-{variant}")


def parse(text, count):
    rows = {}
    for line in text.splitlines():
        if line.startswith("# "):
            section = line[2:]
            continue
        name, layout, size, requested, desc_ok, cpu = line.split("\t")
        expect(layout in {"linear","ubwc","tile"} and int(size)>0 and desc_ok=="1",line)
        expect(int(requested) in {0,int(size)}, "heap sizing mismatch: "+line)
        expect(cpu in ("-","match","GPU_needed"), "CPU pixel comparison failed: "+line)
        key = section+"/"+name
        expect(key not in rows, "duplicate row "+key)
        rows[key] = (layout,cpu)
    expect(len(rows)==count,f"expected {count} rows, got {len(rows)}")
    return rows


def validate(out, env, surfaces, upstream):
    env.update(HOME=str(out/"home"))
    (out/"home").mkdir(exist_ok=True)

    def sample(variant, label, extra=(), **options):
        file=out/(label+".tsv")
        runenv=dict(env, **options)
        with file.open("w") as output, (out/(label+".log")).open("w") as diag:
            subprocess.run([out/("layout-"+variant),*extra],cwd=out,env=runenv,stdout=output,
                           stderr=diag,check=True,timeout=90)
        return file.read_text()

    output={v:sample(v,v) for v in VARIANTS}
    rows={v:parse(output[v],70) for v in VARIANTS}
    expected={"full-RGBA-SR-3mips-private","small-RGBA-SR-4mips-threshold","private-RGBA-SR-4layers",
              "private-RGBA-SR-6mips","private-ASTC-1mip","private-ASTC-6mips","private-R8-SR-1080"}
    expected={p+"/"+item for p in ("heap","ordinary") for item in expected}
    changed={k for k,v in rows["base"].items() if rows["private"][k]!=v}
    expect(changed==expected, f"unexpected layout deltas: {changed^expected}")
    expect(all(rows["base"][k]==("linear","-") and rows["private"][k]==("tile","-") for k in expected),
           "wrong direction or storage in private delta")
    for v,count in zip(VARIANTS,(36,14,36)):
        expect(sum(t[1]=="match" for t in rows[v].values())==count,f"unexpected CPU path count {v}")
    expect(sum(t[1]=="GPU_needed" for t in rows["upstream"].values())==22, "unexpected upstream GPU staging count")
    expect(output["base"]==sample("private","disabled",NATIVE_METAL_DISABLE_TILED_MIPS="1"),"opt-out changed")
    expect(output["base"]==sample("mac-private","desktop"),"macOS A740 changed")
    expect(len({sample(v,v+"-a750",["a750"]) for v in VARIANTS})==1, "A750 changed")
    print("PASS 70 descriptors/variant, 14 private layout changes, 36 linear CPU matches, A750/macOS/off")
    if surfaces:
        outsurfs={sample(v,v+"-import",["surfaces"]) for v in VARIANTS}
        expect(len(outsurfs)==1,"imported surface path changed")
        expect(all(t==("linear","match") for t in parse(outsurfs.pop(),8).values()),"imported pixel mismatch")
        print("PASS 8 synthetic IOSurface imports per variant (DPU mode 0)")
    else:
        print("Synthetic IOSurfaces not requested. Use --surfaces on a host that permits IOSurfaceCreate.")
    if upstream:
        failures=[]
        for v in VARIANTS:
            for test in UPSTREAM:
                log=out/(v+"-"+test+".log")
                e=dict(env,NMV2_OBJC_TEST_FILTER=test)
                with log.open("w") as f:
                    p=subprocess.run([out/("upstream-tests-"+v)],env=e,cwd=out,stdout=f,stderr=subprocess.STDOUT,timeout=60)
                if p.returncode or "PASS:" not in log.read_text():
                    failures.append((v,test,p.returncode))
                    print("FAIL",v,test,p.returncode,log.read_text().splitlines()[-1])
        expect(not failures,f"{len(failures)} failed upstream comparisons across variants, see logs")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--native",type=Path,required=True,help="clean 19d7e705 tree or sheng pre-PR stage")
    parser.add_argument("--output",type=Path,required=True,help="new empty work path outside all source directories")
    parser.add_argument("--unixnu",type=Path,help="also compile iOS27 objects with the supplied UniXNU headers")
    parser.add_argument("--surfaces",action="store_true",help="request synthetic BGRA and 420v imports")
    parser.add_argument("--upstream-tests",action="store_true",help="also run 12 unmodified upstream assertions; see known failures")
    args=parser.parse_args()
    native, out = args.native.resolve(), args.output.resolve()
    expect(sys.platform=="darwin","requires macOS and Xcode")
    expect(not out.is_relative_to(native) and (not args.unixnu or not out.is_relative_to(args.unixnu.resolve())),
           "work directory cannot be inside a source tree")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    env={k:v for k,v in os.environ.items() if not k.startswith(("NM_","NATIVE_METAL_","NMV2_"))}
    env["TMPDIR"]=str(out)
    prepare(native,out)
    build(native,out,env,args.unixnu.resolve() if args.unixnu else None,args.upstream_tests)
    validate(out,env,args.surfaces,args.upstream_tests)


if __name__=="__main__":
    main()
