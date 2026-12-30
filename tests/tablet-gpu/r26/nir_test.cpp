// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host Mesa, no device or system shader inputs.
#include "air_to_nir_internal.hpp"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>
using namespace nm::air;
#include "scratch/models.inc"
#include "nir.inc"

static nir_tex_instr *make_tex(nir_builder &b, float u, float v) {
    auto *t=nir_tex_instr_create(b.shader,3);
    t->op=nir_texop_tex;
    t->sampler_dim=GLSL_SAMPLER_DIM_2D;
    t->coord_components=2;
    t->dest_type=nir_type_float32;
    t->src[0]=nir_tex_src_for_ssa(nir_tex_src_texture_handle,nir_imm_int(&b,33));
    t->src[1]=nir_tex_src_for_ssa(nir_tex_src_sampler_handle,nir_imm_int(&b,161));
    t->src[2]=nir_tex_src_for_ssa(nir_tex_src_coord,nir_vec2(&b,nir_imm_float(&b,u),nir_imm_float(&b,v)));
    nir_def_init(&t->instr,&t->def,4,32);
    nir_builder_instr_insert(&b,&t->instr);
    return t;
}
static void test_observe() {
    LoweringOptions o;
    assert(!ShengFSUV::accepts(AirStage::Fragment,o));
    o.sheng_fs_uv=true; o.fs_desc_set_1=true;
    assert(ShengFSUV::accepts(AirStage::Fragment,o));
    assert(!ShengFSUV::accepts(AirStage::Vertex,o));
    assert(!ShengFSUV::accepts(AirStage::Compute,o));
    o.binning_pass=true;
    assert(!ShengFSUV::accepts(AirStage::Fragment,o));
    o.binning_pass=false;o.raster_sample_count=4;
    assert(!ShengFSUV::accepts(AirStage::Fragment,o));
    o.raster_sample_count=1;o.bindless=false;
    assert(!ShengFSUV::accepts(AirStage::Fragment,o));
    o.bindless=true;o.fs_desc_set_1=false;
    assert(!ShengFSUV::accepts(AirStage::Fragment,o));
    std::vector<AirVal> args(3);
    args[0].is_ptr=args[1].is_ptr=true;
    auto &t=args[0].ptr;
    auto &s=args[1].ptr;
    t.kind=PtrKind::Texture;t.metal_index=3;
    s.kind=PtrKind::Sampler;s.metal_index=14;
    std::vector<NmAirInlineSamplerInfo> inlined(1);
    std::string name="air.sample_texture_2d.v4f16";
    ShengFSUV g{};g.possible=true;
    g.observe(name,args,inlined);
    assert(g.possible && g.slot==3 && g.samplers==0x4000);
    s.metal_index=1;
    g.observe(name,args,inlined);
    assert(g.possible && g.samplers==0x4002);
    t.metal_index=4;
    g.observe(name,args,inlined);
    assert(!g.possible);
    auto ok=[&] {
        ShengFSUV test{};test.possible=true;test.observe(name,args,inlined);
        return test.possible;
    };
    assert(ok());
    t.metal_index=0;assert(!ok());t.metal_index=128;assert(!ok());t.metal_index=127;assert(ok());
    t.kind=PtrKind::Selected;assert(!ok());t.kind=PtrKind::Texture;
    t.is_null_tex=true;assert(!ok());t.is_null_tex=false;
    t.array_length=2;assert(!ok());t.array_length=1;
    t.tex_depth=true;assert(!ok());t.tex_depth=false;
    t.tex_array=true;assert(!ok());t.tex_array=false;
    t.tex_dim=3;assert(!ok());t.tex_dim=2;
    s.kind=PtrKind::Selected;assert(!ok());
    s.kind=PtrKind::Sampler;s.metal_index=16;assert(!ok());
    s.kind=PtrKind::InlineSampler;s.metal_index=0;s.desc_slot=175;
    assert(!ok());
    inlined[0].desc_slot=175;inlined[0].desc_set=1;
    assert(ok());
    inlined[0].unnormalized_coords=true;assert(!ok());
    inlined[0].unnormalized_coords=false;inlined[0].desc_set=0;assert(!ok());
    inlined[0].desc_set=1;
    name="air.read_texture_2d.v4f16";assert(!ok());
    name="air.sample_texture_cube.v4f16";assert(!ok());
    name="air.sample_texture_2d.v4f16";args.resize(2);assert(!ok());
}
static void test_select(float u,float v,bool active, int reject) {
    static const nir_shader_compiler_options opts{};
    nir_builder b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"test");
    auto *t=make_tex(b,u,v), *second=make_tex(b,0.125f,0.25f);
    ShengFSUV gate{};gate.possible=active;gate.slot=3;gate.samplers=3;
    gate.samples={t,second};
    if(reject==2) second->op=nir_texop_txd;
    if(reject==3) second->src[1].src_type=nir_tex_src_offset;
    if(reject==4) second->is_shadow=true;
    if(reject==5) second->is_array=true;
    if(reject==6) second->coord_components=3;
    if(reject==7) second->op=nir_texop_txf;
    if(reject==8) second->sampler_dim=GLSL_SAMPLER_DIM_CUBE;
    if(reject==9) gate.possible=false;
    unsigned tag=gate.apply(b,reject==1);
    assert(tag==((reject||!active)?0u:0x30003u));
    if(reject) {
        assert(nir_def_as_alu(t->src[2].src.ssa)->op==nir_op_vec2);
        ralloc_free(b.shader);
        return;
    }
    for(int i=0;i<6 && nir_opt_constant_folding(b.shader);++i){}
    float expectedX=active ? 1.f-v : u, expectedY=active?u:v;
    auto *xy=nir_src_as_const_value(t->src[2].src);
    auto *xy2=nir_src_as_const_value(second->src[2].src);
    assert(xy && xy2 && xy[0].f32==expectedX && xy[1].f32==expectedY);
    assert(xy2[0].f32==(active?0.75f:0.125f) && xy2[1].f32==(active?0.125f:0.25f));
    ralloc_free(b.shader);
}

#include "ir3.inc"
#include "cases.inc"
#include "extra.inc"
static void test_fixed_contract() {
    NmAirBinding tex{}, sampler{};
    tex.kind=NM_AIR_BIND_TEXTURE; tex.metal_index=3; tex.desc_set=1;
    tex.desc_slot=1; tex.tex_dim=2; tex.access=NM_AIR_ACCESS_READ;
    sampler.kind=NM_AIR_BIND_SAMPLER; sampler.desc_set=1; sampler.desc_slot=0;
    assert(ShengFSUV::fixedShape({tex,sampler}));
    assert(!ShengFSUV::fixedShape({tex}));
    assert(!ShengFSUV::fixedShape({tex,tex,sampler}));
    assert(!ShengFSUV::fixedShape({sampler,tex,sampler}));
    for (int f=0;f<10;++f) {
        auto a=tex,b=sampler;
        switch(f) {
          case 0:a.metal_index=0;break;
          case 1:a.tex_dim=3;break;
          case 2:a.tex_array=1;break;
          case 3:a.desc_slot=2;break;
          case 4:a.access=0;break;
          case 5:a.desc_set=0;break;
          case 6:b.metal_index=1;break;
          case 7:b.desc_set=0;break;
          case 8:b.desc_slot=2;break;
          case 9:a.kind=NM_AIR_BIND_SAMPLER;break;
        }
        assert(!ShengFSUV::fixedShape({a,b}));
    }
    puts("PASS fixed sampler and texture reflection, 13 rejection cases");
}
static void test_panel_centers() {
    // The actual compiled transform is separable. Evaluate both axes with NIR
    // at every physical pixel center, including the last row and column.
    static const nir_shader_compiler_options opts{};
    constexpr int w=3048,h=2032;
    for(int start=0;start<w;start+=24) {
        auto b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"panel");
        ShengFSUV g{}; g.possible=true;g.slot=3;g.samplers=1;
        for(int i=start;i<start+24 && i<w;++i)
            g.samples.push_back(make_tex(b,(i+0.5f)/w,(i%h+0.5f)/h));
        assert(g.apply(b,false)==0x30001u);
        for(int i=0;i<6 && nir_opt_constant_folding(b.shader);++i){}
        int i=start;
        for(auto *s:g.samples) {
            auto *xy=nir_src_as_const_value(s->src[2].src);
            assert(xy && std::abs(xy[0].f32*h-(h-0.5f-i%h))<0.001f);
            assert(std::abs(xy[1].f32*w-(i+0.5f))<0.001f);
            ++i;
        }
        ralloc_free(b.shader);
    }
    puts("PASS A740 logical coordinate centers, 3048 columns and 2032 rows");
}
int main(){
    glsl_type_singleton_init_or_ref();
    test_fixed_contract();
    test_panel_centers();
    test_ir3();
    test_observe();test_mixed_grid();extra_tests();
    for(int i=1;i<=9;i++)test_select(0.3f,0.4f,true,i);
    for(float u: {-0.125f,0.f,0.5f/3048.f,0.39f,0.5f,1.f-0.5f/3048.f,1.f,1.125f})
      for(float v: {-0.125f,0.f,0.5f/2032.f,0.37f,0.5f,1.f-0.5f/2032.f,1.f,1.125f})
        for(bool flag: {false,true}) test_select(u,v,flag,0);
    glsl_type_singleton_decref();
    puts("PASS AIR reflection checks, 9 all-or-nothing rejection cases, 128 actual Mesa NIR folds");
}
