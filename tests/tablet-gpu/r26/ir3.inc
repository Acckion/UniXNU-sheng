// SPDX-License-Identifier: BSD-2-Clause-Patent
// Actual Mesa offline A740 compilation of one synthetic interpolated UV sample.
static ir3_info compile_fs(ir3_compiler *cc,bool enable,bool affine,bool rim=false) {
    auto b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,ir3_get_compiler_options(cc),"r26_interpolated");
    auto *nir=b.shader;
    nir->info.io_lowered=true;
    nir->num_inputs=nir->num_outputs=1;
    struct _nir_load_barycentric_pixel_indices baryidx{};
    baryidx.interp_mode=INTERP_MODE_SMOOTH;
    auto *bary=_nir_build_load_barycentric_pixel(&b,32,baryidx);
    struct _nir_load_interpolated_input_indices input{};
    input.dest_type=nir_type_float32;
    input.io_semantics.location=VARYING_SLOT_VAR0;input.io_semantics.num_slots=1;
    auto *uv=_nir_build_load_interpolated_input(&b,2,32,bary,nir_imm_int(&b,0),input);
    if (affine) uv=nir_fadd_imm(&b,nir_fmul_imm(&b,uv,0.6f),0.1f);
    auto handle=[&](int slot) {
        struct _nir_bindless_resource_ir3_indices hidx{};
        hidx.desc_set=1;
        return _nir_build_bindless_resource_ir3(&b,32,nir_imm_int(&b,slot),hidx);
    };
    auto make=[&](nir_def *off)->nir_tex_instr*{
    auto *t=nir_tex_instr_create(nir,off ? 4 : 3);
    t->op=nir_texop_tex;
    t->sampler_dim=GLSL_SAMPLER_DIM_2D;
    t->coord_components=2;
    t->dest_type=nir_type_float32;
    t->src[0]=nir_tex_src_for_ssa(nir_tex_src_texture_handle,handle(33));
    t->src[1]=nir_tex_src_for_ssa(nir_tex_src_sampler_handle,handle(161));
    t->src[2]=nir_tex_src_for_ssa(nir_tex_src_coord,uv);
    if(off)t->src[3]=nir_tex_src_for_ssa(nir_tex_src_offset,off);
    nir_def_init(&t->instr,&t->def,4,32);
    nir_builder_instr_insert(&b,&t->instr);
    return t;
    };
    nir_def *off=nullptr;
    if(rim) {
        auto *local=nir_local_variable_create(b.impl,glsl_ivec2_type(),"delta");
        nir_store_var(&b,local,nir_f2i32(&b,nir_fmul_imm(&b,uv,3.f)),3);
        off=nir_load_var(&b,local);
    }
    auto *t=make(off);
    auto *second=rim?make(nullptr):nullptr;
    auto *color=rim?nir_fadd(&b,&t->def,&second->def):&t->def;
    struct _nir_store_output_indices output{};
    output.src_type=nir_type_float32;output.write_mask=15;
    output.io_semantics.location=FRAG_RESULT_DATA0;output.io_semantics.num_slots=1;
    _nir_build_store_output(&b,color,nir_imm_int(&b,0),output);
    ShengFSUV gate{};gate.possible=enable;gate.slot=1;gate.samplers=2;
    gate.samples={t};
    if (rim){ gate.slot=3; gate.samplers=0; gate.sawInline=true; gate.samples.push_back(second); }
    auto tag=gate.apply(b,false,rim?1:0,rim?"simple_rim_lph":"normal");
    assert(tag==(enable?(rim?0x30000u:0x10002u):0u));
    if (rim)nir_lower_vars_to_ssa(nir);
    nir_shader_gather_info(nir,nir_shader_get_entrypoint(nir));
    struct ir3_shader_nir_options no{};
    ir3_finalize_nir(cc,&no,nir);
    struct ir3_shader_options so{};
    so.api_wavesize=IR3_SINGLE_ONLY;so.real_wavesize=IR3_SINGLE_ONLY;
    auto *shader=ir3_shader_from_nir(cc,nir,&so);assert(shader);
    struct ir3_shader_key k{};
    auto *v=ir3_shader_get_variant(shader,&k,false,false,nullptr,nullptr);
    assert(v&&v->bin&&v->info.size&&v->info.sizedwords);
    auto res=v->info;
    printf("A740 offline %s %s instrs=%u preamble=%u prefetch=%u cat5=%u cat6=%u maxreg=%d stp+ldp=%u private=%u bytes=%u\n",
        rim?"rim":affine?"affine":"plain",enable?"UV":"baseline",res.instrs_count,res.preamble_instrs_count,v->num_sampler_prefetch,res.instrs_per_cat[5],
        res.instrs_per_cat[6],res.max_reg,res.stp_count+res.ldp_count,v->pvtmem_size,res.size);
    assert(v->num_sampler_prefetch+res.instrs_per_cat[5]==(rim?2:1));
    ir3_shader_destroy(shader);
    return res;
}
static void test_ir3(){
    struct fd_dev_id id{};id.chip_id=NM_AIR_CHIP_ADRENO_740;
    auto info=*fd_dev_info_raw(&id);
    info.props.load_shader_consts_via_preamble=false;info.props.has_early_preamble=false;
    struct ir3_compiler_options opts{};
    opts.disable_cache=true;opts.push_ubo_with_preamble=true;
    opts.bindless_fb_read_descriptor=-1;opts.bindless_fb_read_slot=-1;
    opts.storage_16bit=info.props.storage_16bit;opts.uche_trap_base=0x0001fffffffff000ull;
    auto *cc=ir3_compiler_create(nullptr,&id,&info,&opts);assert(cc);
    for(bool affine: {false,true}) {
        auto base=compile_fs(cc,false,affine),uv=compile_fs(cc,true,affine);
        assert(uv.instrs_count && base.instrs_count && uv.stp_count==0 && uv.ldp_count==0);
    }
    auto unrotated=compile_fs(cc,false,false,true), corrected=compile_fs(cc,true,false,true);
    assert(unrotated.instrs_count && corrected.instrs_count && corrected.stp_count==0 && corrected.ldp_count==0);
    ir3_compiler_destroy(cc);
}
