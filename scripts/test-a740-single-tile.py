#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2026, UniXNU contributors. All rights reserved.
"""Run stock PM4 suite first. Compare submitted words, IB2 bodies, IB2 offsets and stats on host.
Usage: python3 test-a740-single-tile.py /path/to/NativeMetal-19d7e70
The inputs are read-only. Each build uses an independent temporary tree.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

if sys.flags.optimize:
    raise RuntimeError("This comparison requires active assertions")
root=Path(sys.argv[1]).resolve()
cpp=root/'cpp/pm4-a740'
emitter=cpp/'src/emitter.cpp'
assert hashlib.sha256(emitter.read_bytes()).hexdigest()=='b717c5e830285ca5402eea7c73b237f575249a137da9bbdf7c10982d51c09349'
assert hashlib.sha256((cpp/'tests/pm4_a740_test.cpp').read_bytes()).hexdigest()=='ae4a38a88f73f632353c8dd3a7150d4d91b2ea49f5e60187db5ebf3d2b5c38ef'
env={k:v for k,v in os.environ.items() if not k.startswith(('NM_', 'NATIVE_METAL_'))}
flags=['-std=c++20','-Wall','-Wextra','-Werror','-Wno-missing-field-initializers',
       '-fsanitize=address,undefined','-fno-sanitize-recover=all','-fno-omit-frame-pointer']
cxx=['clang++',*flags,'-I',str(root/'schema/include'),'-I',str(cpp/'include'),
     '-I',str(cpp/'third_party/mesa-registers/generated'),'-I',str(cpp/'tests')]
suite=(cpp/'tests/pm4_a740_test.cpp').read_text()
helpers=suite[suite.index("    const uint64_t as_gen = 966;"):suite.index("    // 1. A740 3048x2032 (>4 tiles) 1x UBWC 1-draw")]
def fixture():
    observations=r"""
        FILE *wire=std::fopen("dump.bin", "ab");
        assert(wire);
        const uint32_t lens[]={res.word_count,res.ib2_word_count,res.ib2_patch_count};
        assert(std::fwrite(lens,sizeof(uint32_t),3,wire)==3u);
        if (res.word_count) assert(std::fwrite(res.words,4u,res.word_count,wire)==res.word_count);
        if (res.ib2_word_count) assert(std::fwrite(res.ib2_words,4u,res.ib2_word_count,wire)==res.ib2_word_count);
        if (res.ib2_patch_count) assert(std::fwrite(res.ib2_patches,sizeof(NmPm4Ib2Patch),res.ib2_patch_count,wire)==res.ib2_patch_count);
        assert(std::fclose(wire)==0);
        NmA740GmemTilePlan plan{};
        const auto planst=nm_a740_plan_gmem_tiles(&rp,&plan);
        const uint32_t total = planst==NM_EMIT_OK ? plan.total_tiles : 0u;
        const auto hash_words=[](const uint32_t *words, uint32_t n){
            uint64_t v=14695981039346656037ull;
            for(uint32_t j=0;j<n;++j){v ^= words[j]; v*=1099511628211ull;}
            return v;
        };
        uint64_t replays=0;
        for(uint32_t j=0;j<res.ib2_patch_count;++j) replays += res.ib2_patches[j].ib2_word_count;
        std::printf("%u %u %u %u %u %llu %016llx %016llx ",total, res.word_count,res.ib2_word_count,res.ib2_patch_count,res.segment_count,
                (unsigned long long)replays,(unsigned long long)hash_words(res.words,res.word_count), (unsigned long long)hash_words(res.ib2_words,res.ib2_word_count));
        nm_pm4_a740_result_free(&res);
"""
    observed=helpers.replace('        nm_pm4_a740_result_free(&res);',observations).replace('auto make_simple_pso = []','auto make_simple_pso = [&]').replace('NM_FMT_BGRA8_UNORM','testfmt')
    assert observed.count('hash_words=')==1
    observed=observed.replace("c.opcode = NM_CMD_DRAW_PRIMITIVES;\n            c.flags = NM_CMD_FLAG_IN_UNSPLITTABLE_PASS;", "c.opcode = NM_CMD_DRAW_PRIMITIVES;\n            c.flags = NM_CMD_FLAG_IN_UNSPLITTABLE_PASS | (variant==14u ? NM_CMD_FLAG_HAS_UAV_WRITE : 0u);")
    observed=observed.replace("NmPm4SegmentedResult res{};", "if(variant==15u) cfg.flags=NM_PM4_EMIT_FLAG_GMEM_IB2;\n        NmPm4SegmentedResult res{};")
    observed=observed.replace("rp.colors[0].store_action = NM_STORE_ACTION_STORE;", "rp.colors[0].store_action = variant==16u ? NM_STORE_ACTION_DONT_CARE : NM_STORE_ACTION_STORE;")
    assert all(observed.count(k)==1 for k in ("variant==14u","variant==15u","variant==16u"))
    fixture_cpp=r"""
#define main upstream_main
#include "pm4_a740_test.cpp"
#undef main
int main(int argc, char **argv) {
    if(argc>1) return upstream_main(argc,argv);
    uint32_t variant=0, testfmt=NM_FMT_BGRA8_UNORM;
"""+observed+r"""
    const unsigned sizes[][2] = {{96,96},{256,256},{384,384},{512,512},{576,704},{640,480},{720,720},{768,576},{800,600},{832,832},{864,864},{896,896},{1024,640},{1024,704},{1024,720},{1024,768},{1280,720},{1280,960},{1600,900},{1920,1080},{2048,1536},{2048,2048},{3048,2032},{2032,3048}};
    for(const auto &sz:sizes){
        uint32_t w=sz[0], h=sz[1];
        for(uint32_t draws: {0u,1u,2u,4u,6u,8u,11u,12u,16u,24u,32u,64u,128u,7u,129u}){
            for(uint32_t kind=0;kind<17;++kind){
                variant=kind;
                testfmt=kind==13 ? NM_FMT_RGBA16_FLOAT : (kind==10 ? NM_FMT_RGBA8_UNORM : NM_FMT_BGRA8_UNORM);
                const uint32_t chip=kind==11 ? NM_ADRENO750_CHIP_ID : NM_ADRENO740_CHIP_ID;
                const uint32_t samples=kind==12 ? 4u : 1u;
                const uint32_t layout=kind==1 ? NM_LAYOUT_TILED_6_3 : kind==2 ? NM_LAYOUT_LINEAR : NM_LAYOUT_UBWC_4;
                const auto load=(kind==3||kind==9) ? NM_LOAD_ACTION_LOAD : kind==4 ? NM_LOAD_ACTION_DONT_CARE : NM_LOAD_ACTION_CLEAR;
                const bool scissor=kind==8||kind==9;
                const bool backed=(kind==5), memoryless=(kind==6), fb=(kind==7);
                if(samples>1 && w*h>1920u*1080u) continue;
                std::printf("%u %u %u %u ",w,h,draws,kind);

                auto st=run_case(w,h,samples,layout,backed,memoryless,fb,draws,scissor,0u,0u,w/4,h/4,chip,load);
                std::printf("%llu %llu %llu\n",(unsigned long long)st.gmem_emitted,(unsigned long long)st.sysmem_emitted,(unsigned long long)st.a740_high_tile_demoted);
            }
        }
    }
}
"""
    (work/'fixture.cpp').write_text(fixture_cpp)


def build(label):
    d=work/label
    d.mkdir()
    path=d/'cpp/pm4-a740/src/emitter.cpp'
    path.parent.mkdir(parents=True)
    shutil.copyfile(emitter,path)
    if label=='single':
        patch=Path(__file__).resolve().parents[1]/'patches/tablet-gpu/runtime/optional-a740-single-tile.patch'
        subprocess.run(['git','apply','--no-index',str(patch)],cwd=d,env=env,check=True)
    if label=='broad':
        # Isolate the two changed lines of Kerfand/NativeMetal d747d5b. No unrelated edits.
        text=path.read_text()
        p=text.index('bool a740_gmem_clear_ubwc_enabled() {')
        q=text.index('bool a740_3d_sysmem_1x_enabled()',p)
        partial=text[p:q]
        line=r"return env && env[0] != '\0' && env[0] != '0';"
        replacement=r"if (env && env[0] != '\0') return env[0] != '0';"+"\n        return true;"
        assert partial.count(line)==1
        path.write_text(text[:p]+partial.replace(line,replacement)+text[q:])
    subprocess.run([*cxx,str(path),*objects,'-o',str(d/'pm4')],cwd=d,env=env,check=True)
    # The broad comparison is deliberately not a supported build. Its separate
    # unmodified R6 suite invocation aborts on the full-screen assertion.
    if label!='broad':
        run=subprocess.run([str(d/'pm4'),*[str(d/f'{i}.rd') for i in range(10)]],cwd=d,env=env,capture_output=True)
        if run.returncode or b'PASS: pm4_a740_test' not in run.stdout:
            raise RuntimeError((run.stdout+run.stderr).decode()[-1800:])

def capture(label,extra):
    d=work/label
    dump=d/'dump.bin'
    dump.write_bytes(b'')
    output=subprocess.run([str(d/'pm4')],cwd=d,env={**env,**extra},stdout=subprocess.PIPE,check=True)
    rows={}
    with dump.open('rb') as data:
        for row in output.stdout.splitlines():
            fields=row.split()
            assert len(fields)==15
            key=tuple(map(int,fields[:4]))
            assert key not in rows
            n,m,p=struct.unpack('=III',data.read(12))
            assert (n,m,p)==tuple(map(int,fields[5:8]))
            length=(n+m+p*4)*4
            raw=data.read(length)
            assert len(raw)==length
            rows[key]=(fields,raw)
        assert not data.read(1)
    dump.write_bytes(b'')
    assert len(rows)==6060
    return rows

def compare():
    ios={'NATIVE_METAL_PREFER_SYSMEM_1X':'1'}
    toggle='NATIVE_METAL_ENABLE_A740_GMEM_CLEAR_UBWC'
    base=capture('base',ios)
    guarded=capture('single',ios)
    assert capture('single',{**ios,toggle:'0'})==base
    assert capture('single',{**ios,toggle:'1'})==guarded
    assert capture('single',{})==capture('base',{})
    broad=capture('broad',ios)
    assert base.keys()==broad.keys()==guarded.keys()
    intended=set()
    for key,(fields,wire) in base.items():
        w,h,draws,kind=key
        if (kind in (0,10) and 8<=draws<=128 and w*h>=512*512 and int(fields[4])==1):
            intended.add(key)
    actual={k for k in base if base[k]!=guarded[k]}
    rawdiff={k for k in base if base[k]!=broad[k]}
    assert actual==intended and len(actual)==160, (len(intended),len(actual),list(intended^actual)[:4])
    for key in actual:
        assert guarded[key]==broad[key]
        x=base[key][0]
        y=guarded[key][0]
        assert x[12:14]==[b'0',b'1'] and y[12:14]==[b'1',b'0']
        assert int(y[5])-int(x[5])==31 and int(y[6])==int(y[7])==0
    full={k for k in base if k[:2] in ((3048,2032),(2032,3048))}
    assert full and not (actual & full)
    first={k for k in base if k[2] not in (7,129) and k[3]<13}
    assert len(first)==4004 and len(first & rawdiff)==1406 and actual<=first
    examples={}
    for key in [(512,512,8,0),(1024,704,8,0),(1024,720,8,0),(3048,2032,1,0),(3048,2032,8,0)]:
        examples['x'.join(map(str,key[:3]))]={label:list(map(int,rows[key][0][4:10])) for label,rows in [('baseline',base),('broad',broad),('single',guarded)]}
    print(json.dumps(dict(suite_ok=['base','single'],cases=len(base),broad_changes=len(rawdiff),
                     single_changes=len(actual),unchanged=len(base)-len(actual),full_untouched=len(full),
                     default_host_changes=0,rollback_changes=0,force_on_extra_changes=0,
                     eligible_sizes=sorted({key[:2] for key in actual}),
                     columns=['tiles','words','ib2_words','ib2_references','segments','referenced_ib2_words'],
                     examples=examples),indent=2))

with tempfile.TemporaryDirectory(prefix='nm-a740-compare-') as tmp:
    work=Path(tmp)
    env.update(TMPDIR=tmp,UBSAN_OPTIONS='halt_on_error=1')
    fixture()
    objects=[]
    for source in [*[cpp/'src'/(x+'.cpp') for x in ['ib_writer','sysmem_3d','gmem_a740','ubwc_a740','descriptors_a740']],work/'fixture.cpp']:
        obj=str(work/(source.stem+'.o'))
        subprocess.run([*cxx,'-c',str(source),'-o',obj],cwd=work,env=env,check=True)
        objects.append(obj)
    for label in ('base','single','broad'):
        build(label)
    compare()
