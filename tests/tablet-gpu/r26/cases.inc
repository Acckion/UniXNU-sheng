// SPDX-License-Identifier: BSD-2-Clause-Patent
static void test_mixed_grid() {
    static const nir_shader_compiler_options opts{};
    nir_builder b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"grid");
    AirVal tex{},dyn{},embed{},coord{};
    tex.is_ptr=dyn.is_ptr=embed.is_ptr=true;
    tex.ptr.kind=PtrKind::Texture; tex.ptr.metal_index=3;tex.ptr.desc_slot=32;
    dyn.ptr.kind=PtrKind::Sampler;dyn.ptr.metal_index=2;dyn.ptr.desc_slot=160;
    embed.ptr.kind=PtrKind::InlineSampler;embed.ptr.metal_index=0;embed.ptr.desc_slot=177;
    std::vector<NmAirInlineSamplerInfo> inlined(2);
    for (unsigned i=0;i<2;++i) { inlined[i].desc_set=1;inlined[i].desc_slot=176+i; }
    const std::string name="air.sample_texture_2d.v4f32";
    auto fresh=[] {ShengFSUV gate{};gate.possible=true;return gate;};
    auto g=fresh();bool pixel=true;
    g.observe(name,{tex,embed,coord},inlined,&pixel);
    assert(g.possible && !pixel && g.samplers==0u); // temporary index 0 is NOT its physical slot
    auto dup=inlined;dup.push_back(inlined.back());
    g.observe(name,{tex,embed,coord},dup,&pixel);
    assert(!g.possible && g.reason=='i');
    inlined[1].unnormalized_coords=2;
    g=fresh(); g.observe(name,{tex,embed,coord},inlined,&pixel);
    assert(!g.possible && g.reason=='i');
    inlined[1].unnormalized_coords=1;
    AirVal sel{}; sel.is_ptr=true;sel.ptr.kind=PtrKind::Selected;sel.ptr.sel_cond=nir_imm_bool(&b,true);
    sel.ptr.sel_true=std::make_shared<PointerRef>(dyn.ptr);
    sel.ptr.sel_false=std::make_shared<PointerRef>(embed.ptr);
    g=fresh();g.observe(name,{tex,sel,coord},inlined,&pixel);
    assert(g.possible && g.samplers==0u && !pixel);
    g.observe(name,{tex,dyn,coord},inlined,&pixel);assert(g.possible&&!pixel&&g.samplers==4);
    g.observe(name,{tex,embed,coord},inlined,&pixel);
    assert(pixel==bool(NM_SHENG_R26_PIXEL_GRID) && g.possible==bool(NM_SHENG_R26_PIXEL_GRID));
    sel.ptr.sel_false->is_null_tex=true;
    g=fresh();g.observe(name,{tex,sel,coord},inlined,&pixel);assert(!g.possible&&g.reason=='t');
    sel.ptr.sel_false->is_null_tex=false;sel.ptr.sel_cond=nullptr;
    g=fresh();g.observe(name,{tex,sel,coord},inlined,&pixel);assert(!g.possible);
    g=fresh();g.observe("air.get_width_texture_2d",{tex},inlined,&pixel);assert(g.possible==bool(NM_SHENG_R26_QUERY_GRID));
    g=fresh();g.observe("air.read_texture_2d.v4f16",{tex},inlined,&pixel);assert(!g.possible&&g.reason=='r');
    g=fresh();g.observe("air.gather_texture_2d.v4f16",{tex},inlined,&pixel);assert(!g.possible&&g.reason=='u');
    ralloc_free(b.shader);

    constexpr unsigned grid=NM_SHENG_R26_PIXEL_GRID;
    for (int side : {1,2}) for (float u : {0.5f/3048.f,0.25f,0.5f,0.75f,1.f-0.5f/3048.f})
      for (float v : {0.5f/2032.f,0.25f,0.5f,0.75f,1.f-0.5f/2032.f}) {
        // Both portrait orientations have mode 3. Input grids can differ.
        assert(side==1||side==2);
        nir_builder z=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,&opts,"mixed");
        float x=u*(grid==2?2032.f:3048.f),y=v*(grid==2?3048.f:2032.f);
        auto *a=make_tex(z,u,v), *p=make_tex(z,x,y), *c=make_tex(z,u,v);
        auto gate=fresh();
        gate.observe(name,{tex,dyn,coord},inlined,&pixel);
        gate.observe(name,{tex,embed,coord},inlined,&pixel);
        gate.samples={a,p,c}; if(pixel) gate.pixels={p};
        const unsigned tag=gate.apply(z,false);
        assert(tag==(grid?0x30004u:0u));
        for(int j=0;j<6 && nir_opt_constant_folding(z.shader);++j){}
        auto assertUV=[](nir_tex_instr *t,float ux,float vy) {
            auto *xy=nir_src_as_const_value(t->src[2].src);
            assert(xy && fabsf(xy[0].f32-ux)<0.0005f && fabsf(xy[1].f32-vy)<0.0005f);
        };
        assertUV(a,grid?1-v:u,grid?u:v);assertUV(c,grid?1-v:u,grid?u:v);
        assertUV(p,grid?2032.f*(1-v):x,grid?3048.f*u:y);
        ralloc_free(z.shader);
    }
    printf("PASS grid=%u 50 mixed instruction NIR folds incl edge centers, reuse, invalid/selected operands and rejection codes\n",grid);
}
