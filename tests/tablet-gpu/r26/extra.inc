// SPDX-License-Identifier: BSD-2-Clause-Patent
// These tests operate on lowered instructions, never platform libraries.
[[maybe_unused]] static nir_def *derefOffset(nir_builder &b,int x,int y) {
    auto *v=nir_local_variable_create(b.impl,glsl_ivec2_type(),"offset");
    nir_store_var(&b,v,nir_imm_ivec2(&b,x,y),3);
    return nir_load_var(&b,v);
}
static void test_sizes() {
    static const nir_shader_compiler_options opts{};
    for (unsigned trial=0;trial<10;trial++){
        auto b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"dims");
        auto *q=nir_tex_instr_create(b.shader,2);
        q->op=nir_texop_txs;q->sampler_dim=GLSL_SAMPLER_DIM_2D;q->dest_type=nir_type_uint32;
        q->src[0]=nir_tex_src_for_ssa(nir_tex_src_texture_handle,nir_imm_int(&b,33));
        q->src[1]=nir_tex_src_for_ssa(nir_tex_src_lod,nir_imm_int(&b,trial==1));
        nir_def_init(&q->instr,&q->def,2,32);nir_builder_instr_insert(&b,&q->instr);
        auto *width=nir_channel(&b,&q->def,0), *height=nir_channel(&b,&q->def,1);
        auto *off=nir_imm_ivec2(&b,1,2);
        auto *sample=make_tex(b,.25f,.75f);
        ShengFSUV g{}; g.possible=true;g.slot=3;g.sawInline=true;g.sizes={q};g.samples={sample};
        if(trial==2) g.slot=1;
        if(trial==3) g.samplers=1;
        if(trial==4) g.inlineOnly=false;
        if(trial==5) g.sawInline=false;
        if(trial==6) g.pixels={sample};
        if(trial==8) nir_tex_instr_add_src(sample,nir_tex_src_offset,off);
        if(trial==9) q->is_array=true;
        auto *original=sample->src[2].src.ssa;
        auto tag=g.apply(b,false,trial==7?2:1);
        constexpr unsigned mode=NM_SHENG_R26_QUERY_GRID;
        assert(tag==((trial==0 && mode)?0x30000u:0u));
        const auto w=nir_scalar_resolved(width,0), h=nir_scalar_resolved(height,0);
        bool swap=mode==1 && trial==0;
        assert(w.def==&q->def && h.def==&q->def);
        assert(w.comp==(swap?1:0) && h.comp==(swap?0:1));
        assert((original!=sample->src[2].src.ssa)==bool(tag));
        ralloc_free(b.shader);
    }
    printf("PASS query mode=%u width/height exact swizzles, 9 all-or-nothing negative groups\n", NM_SHENG_R26_QUERY_GRID);
}
static void test_texels() {
    static const nir_shader_compiler_options opts{};
    for(int y=-8;y<=8;y++)for(int x=-8;x<=8;x++) {
        auto b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"texels");
        auto *off=nir_vec2(&b,nir_imm_int(&b,x),nir_imm_int(&b,y));
        auto *sample=make_tex(b,.25f,.75f);
        nir_tex_instr_add_src(sample,nir_tex_src_offset,off);
        ShengFSUV g{}; g.possible=true;g.slot=3;g.sawInline=true;g.samples={sample};
        auto tag=g.apply(b,false,1);
        bool valid=abs(x)<=7 && abs(y)<=7;
        assert(tag==(valid?0x30000u:0u));
        auto *rot=sample->src[3].src.ssa;
        assert(nir_scalar_as_int(nir_scalar_resolved(rot,0))==(valid?-y:x));
        assert(nir_scalar_as_int(nir_scalar_resolved(rot,1))==(valid?x:y));
        ralloc_free(b.shader);
    }
    puts("PASS 289 integer-offset NIR vectors, including 64 out-of-range refusals");
}
#if SHENG_TEST_RIM
static void test_rim() {
    static const nir_shader_compiler_options opts{};
    for(int trial=0;trial<12;trial++) for (const char *name: {"simple_rim_lpf","simple_rim_lph"}) {
        auto b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"rim");
        auto *off=derefOffset(b,3,-2);
        auto *mixed=nir_vec2(&b,nir_channel(&b,off,1),nir_imm_int(&b,0));
        auto *t=make_tex(b,.25f,.75f),*other=make_tex(b,.3f,.8f);
        nir_tex_instr_add_src(t,nir_tex_src_offset,trial==5?mixed:off);
        ShengFSUV g{};g.possible=true;g.slot=3;g.sawInline=true;g.samples={t,other};
        if(trial==1)g.slot=4;
        if(trial==2)g.sawInline=false;
        if(trial==3)g.inlineOnly=false;
        if(trial==4)g.samplers=0x20;
        if(trial==6)g.samples={t};
        if(trial==7)nir_tex_instr_add_src(other,nir_tex_src_offset,off);
        if(trial==8)g.pixels={other};
        if(trial==9)g.samples={t,other,other};
        auto tag=g.apply(b,false,trial==10?2:1,trial==11?"simple_rim_lpf2":name);
        assert(tag==(trial==0?0x30000u:0u));
        if(!tag) {
            assert(t->src[3].src.ssa==(trial==5?mixed:off));
        } else {
            nir_lower_vars_to_ssa(b.shader);
            for(int i=0;i<8;i++) {
                nir_opt_copy_prop(b.shader);
                nir_opt_constant_folding(b.shader);
            }
            auto *rot=t->src[3].src.ssa;
            auto x=nir_scalar_resolved(rot,0), y=nir_scalar_resolved(rot,1);
            assert(nir_scalar_is_const(x) && nir_scalar_is_const(y));
            assert(nir_scalar_as_int(x)==2 && nir_scalar_as_int(y)==3);
        }
        ralloc_free(b.shader);
    }
    puts("PASS two rim names, dynamic load_deref (3,-2) to (2,3), 22 unchanged cases");
}
#endif
static void extra_tests() {
    test_sizes();test_texels();
#if SHENG_TEST_RIM
    test_rim();
#endif
}
