// SPDX-License-Identifier: BSD-2-Clause-Patent
// No Metal/IOSurface or device API calls. Synthetic sources and descriptors only.
#import <Foundation/Foundation.h>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <initializer_list>
#undef TARGET_OS_IPHONE
#define TARGET_OS_IPHONE 1
static char fakeArgs[4096];
static const char *program;
static int fromFixture(const char *name, void *out, size_t *size, void *, size_t) {
    assert(!strcmp(name, "kern.bootargs"));
    const size_t len = strlen(fakeArgs)+1;
    if (len > *size || !fakeArgs[0]) return -1;
    memcpy(out, fakeArgs, len);
    *size = len;
    return 0;
}
#define sysctlbyname fromFixture
#define getprogname() program
#include "runtime.inc"
#undef getprogname
#undef sysctlbyname

#define MTLTextureDescriptor ShengR26MockDescriptor
struct NmV2ResourceInfo { uint64_t token_id, gpu_va, size_bytes=65536u; };
#define NMV2_LOCK_RAW(guard) if (true)
enum {MTLStorageModeMemoryless=3};
enum {MTLPixelFormatRGBA16Float=115, MTLTextureType2D=2};
@interface MTLTextureDescriptor : NSObject
@property NSUInteger width,height,depth,arrayLength,textureType,pixelFormat,sampleCount,mipmapLevelCount;
@property NSUInteger storageMode;
@end
@implementation MTLTextureDescriptor @end
@interface NMV2Texture : NSObject {
@public
  NMV2Texture *_parentTexture;
  NSUInteger _rotation,_bytesPerRow,_iosurfacePlane;
  bool _hasIosurfaceBacking;
  uint8_t _gpuRotMode;
  NmV2ResourceInfo _gpuRotPhysView;
  std::atomic<uint8_t> _shengR3Init;
  MTLTextureDescriptor *_desc;
  const void *_iosurface,*_parentBuffer,*_iosurfaceShadowRoot,*_plane1ShadowRoot;
  NmV2ResourceInfo _fakeSnap;
  NmV2ResourceInfo _res;
  bool _backingPurged;
  const void *_iosurfaceRoot;
  uint32_t _fakeDW[16];
  BOOL _packed;
}
@property(copy) NSString *label;
-(BOOL)_packA740Descriptor:(uint32_t*)dw outRes:(NmV2ResourceInfo*)r outPlane1Res:(void*)p
       outPhysRange:(void*)pr outBackingGen:(void*)g;
@end
@implementation NMV2Texture
-(BOOL)_packA740Descriptor:(uint32_t*)dw outRes:(NmV2ResourceInfo*)r outPlane1Res:(void*)p
       outPhysRange:(void*)pr outBackingGen:(void*)g {
    assert(!p && !pr && !g);
    memcpy(dw,_fakeDW,sizeof(_fakeDW));*r=_fakeSnap;
    return _packed;
}
@end
#include "frame.inc"
@interface NMV2Function : NSObject { @public uint32_t _fsCoordXyRegid,_shengUVTag; }
@end
@implementation NMV2Function @end
@interface NMV2SamplerState : NSObject { @public BOOL _hasParams; struct {bool unnormalized_coords;} _params; }
@end
@implementation NMV2SamplerState @end
@interface NMV2RenderPipelineState : NSObject {
@public
 bool _fsUsesDescSet1, _fsUsesBufferVaTable, _fsHasBindingReflection, _fsUsesArgbufSlots;
 uint64_t _fsUsedTexSlotMaskLo, _fsUsedTexSlotMaskHi, _fsRwTexSlotMaskLo, _fsRwTexSlotMaskHi, _fsRwBufSlotMask;
 unsigned _fsFbFetchMask;
 uint8_t _shengR3Kind;
    uint8_t _shengUVFamily;
    uint32_t _fsInlineSamplerCount;
    struct { uint32_t dwords[4]; } _fsInlineSamplers[3];
 NMV2Function *_fragmentFunction;
 NMV2RenderPipelineState *_shengUVPeer;
 uint64_t _fsBindlessSig,_vsBindlessSig;
 unsigned _fsColorWriteMask,_fsUsedSampSlotMask;
}
@end
@implementation NMV2RenderPipelineState @end
struct Slots { __unsafe_unretained NMV2Texture *fragmentTextures[128];
               __unsafe_unretained NMV2SamplerState *fragmentSamplers[16];
               struct { double originX, originY, width, height; } viewports[1];
               struct { size_t x,y,width,height; } scissors[1]; };
@interface NMV2RenderCommandEncoder : NSObject {
@public
 NMV2RenderPipelineState *_pipeline;
 uint64_t _fsTexMaskLo,_fsTexMaskHi;
 uint16_t _fsSampMask;
 bool _shengR3Target;
 Slots *_slots;
 size_t _renderWidth,_renderHeight;
#if SHENG_TEST_EDGE
 bool _shengUVEdge;
 ShengFSDrop _shengUVLastDrop;
 unsigned _viewportCount, _scissorCount, _singleSampleResolveCount;
#endif
 __unsafe_unretained NMV2Texture *_colorAttachments[8], *_resolveAttachments[8];
}
@end
@implementation NMV2RenderCommandEncoder @end
#include "select.inc"

static void test(unsigned expected) {
    assert(shengUVMode()==expected);
    for (auto wrong : {"__nm_buf_va_table","__nm_r26_uv_","__nm_r26_uv_0","__nm_r26_uv_10002","__nm_r26_uv_001122","__nm_r26_uv_800001","__nm_r26_uv_010002x","__nm_r26_uv_0100x0"}) {
        assert(!shengUVTag(wrong,1,1));
    }
    auto n="__nm_r26_uv_010002";
    assert(shengUVTag(n,1,1)==0x10002u);
    assert(!shengUVTag(n,0,1) && !shengUVTag(n,1,2));
    assert(shengUVTag("__nm_r26_uv_7fffff",1,127)==0x7fffff);
    auto e=[NMV2RenderCommandEncoder new];
    auto f=[NMV2Function new];
    auto s=[NMV2Texture new];
    auto d=[NMV2Texture new];
    auto p=[NMV2RenderPipelineState new];
    auto sampler=[NMV2SamplerState new];
    auto extra=[NMV2SamplerState new];
    auto a=[MTLTextureDescriptor new]; auto b=[MTLTextureDescriptor new];
    for (MTLTextureDescriptor *q in @[a,b]) {
        q.depth=q.arrayLength=q.sampleCount=q.mipmapLevelCount=1;
        q.textureType=MTLTextureType2D;
    }
    a.width=2032;a.height=3048;a.pixelFormat=115;
    b.width=1016;b.height=1524;b.pixelFormat=115;
    s->_desc=a;d->_desc=b;s->_rotation=s->_gpuRotMode=3;s->_hasIosurfaceBacking=YES;
    s->_iosurface=&n;s->_gpuRotPhysView={1,0xf00100000ULL};
    s->_bytesPerRow=16256;s->_shengR3Init.store(1);
    s.label=@"com.apple.coreanimation.framebuffer-surface";
    s->_fakeSnap={2,0x12345678900ULL};s->_packed=YES;
    s->_fakeDW[1]=2032u|(3048u<<15);s->_fakeDW[2]=16256u<<7u;
    s->_fakeDW[4]=uint32_t(s->_fakeSnap.gpu_va);s->_fakeDW[5]=uint32_t(s->_fakeSnap.gpu_va>>32);
    Slots slots{};slots.fragmentTextures[1]=s;
    sampler->_hasParams=YES;extra->_hasParams=YES;extra->_params.unnormalized_coords=true;
    slots.fragmentSamplers[1]=sampler;slots.fragmentSamplers[2]=extra;
    f->_shengUVTag=0x10002;f->_fsCoordXyRegid=0xfc;
    p->_fsUsesDescSet1=p->_fsUsesBufferVaTable=p->_fsHasBindingReflection=true;
    p->_fsUsedTexSlotMaskLo=2;p->_fragmentFunction=[NMV2Function new];
    p->_fragmentFunction->_fsCoordXyRegid=0xfc;p->_fsColorWriteMask=1;p->_fsUsedSampSlotMask=6;
    auto q=[NMV2RenderPipelineState new];
    q->_fsUsedTexSlotMaskLo=2;q->_fragmentFunction=f;q->_fsColorWriteMask=1;q->_fsUsedSampSlotMask=6;
    q->_fsUsesDescSet1=q->_fsUsesBufferVaTable=q->_fsHasBindingReflection=true;
    assert(shengPairEligible(p) && shengPairCompatible(p,q));
    q->_fsBindlessSig++;assert(!shengPairCompatible(p,q));q->_fsBindlessSig--;
    q->_vsBindlessSig++;assert(!shengPairCompatible(p,q));q->_vsBindlessSig--;
    q->_fsUsedTexSlotMaskLo=4;assert(!shengPairCompatible(p,q));q->_fsUsedTexSlotMaskLo=2;
    q->_fsUsedSampSlotMask=4;assert(!shengPairCompatible(p,q));q->_fsUsedSampSlotMask=6;
    q->_fsColorWriteMask=3;assert(!shengPairCompatible(p,q));q->_fsColorWriteMask=1;
    q->_shengUVPeer=p;assert(!shengPairCompatible(p,q));q->_shengUVPeer=nil;
    p->_shengUVPeer=q;
    e->_pipeline=p;e->_slots=&slots;e->_colorAttachments[0]=d;
    e->_renderWidth=b.width;e->_renderHeight=b.height;
    auto run=[&](unsigned mode=2,unsigned samplers=6) {
        e->_fsTexMaskLo=p->_fsUsedTexSlotMaskLo;
        e->_fsTexMaskHi=p->_fsUsedTexSlotMaskHi;
        e->_fsSampMask=samplers;
        auto chosen=shengPairChoose(e,p,mode);
        assert(chosen==q || chosen==p);
        e->_pipeline=chosen;
        return chosen==q;
    };
    assert(run(shengUVMode()) == (expected == 2u));
    s->_rotation=0;
    assert(!run(shengUVMode()));
    s->_rotation=3;
    shengUV.ready.store(0);
    shengUV.active.store(0);
    constexpr bool magic=true;
    assert(!run(0) && !run(1) && shengUV.ready==1 && shengUV.active==0);
    assert(run()==magic && shengUV.ready==2 && shengUV.active==1);
    assert(!run(2,0) && !run(2,4));
    assert(!shengUVSelect(e,p,2,6,0,6));
    int rejects=0;
#define BAD(field,bad) do { auto save=(field);field=(bad);assert(!run());field=save;++rejects; } while(0)
    BAD(p->_shengUVPeer,nil);BAD(p->_fragmentFunction,nil);BAD(e->_slots,nullptr);
    BAD(p->_fsColorWriteMask,0);BAD(p->_fsUsesDescSet1,false);BAD(p->_fsHasBindingReflection,false);
    BAD(p->_fsUsesArgbufSlots,true);BAD(p->_fsFbFetchMask,1);BAD(p->_fsRwTexSlotMaskLo,2);
    BAD(p->_fsRwTexSlotMaskHi,4);BAD(p->_fsRwBufSlotMask,4);BAD(p->_shengR3Kind,3);
    BAD(f->_shengUVTag,0);BAD(f->_shengUVTag,2);BAD(f->_shengUVTag,0x800000);BAD(f->_shengUVTag,0x10006);
    BAD(p->_fragmentFunction->_fsCoordXyRegid,20);BAD(p->_fsUsedTexSlotMaskLo,6);BAD(p->_fsUsedTexSlotMaskHi,4);
    BAD(s->_rotation,1);BAD(s->_gpuRotMode,1);BAD(s->_hasIosurfaceBacking,false);BAD(s->_iosurface,nullptr);
    BAD(s->_gpuRotPhysView.token_id,0);BAD(s->_gpuRotPhysView.gpu_va,s->_fakeSnap.gpu_va);
    BAD(s->_gpuRotPhysView.token_id,s->_fakeSnap.token_id);BAD(s->_iosurfacePlane,1);
    BAD(s->_bytesPerRow,16128);BAD(s->_parentTexture,d);BAD(s->_plane1ShadowRoot,&n);BAD(s->_iosurfaceShadowRoot,&n);
    BAD(s.label,@"other");BAD(s->_packed,NO);BAD(s->_fakeDW[1],0);BAD(s->_fakeDW[2],0);BAD(s->_fakeDW[4],0);
    BAD(a.width,3048);BAD(a.height,2032);BAD(a.textureType,5);BAD(a.pixelFormat,80);BAD(a.mipmapLevelCount,2);
    BAD(b.sampleCount,4);BAD(b.arrayLength,2);BAD(b.width,507);BAD(b.width,4608);BAD(b.height,3049);
    BAD(d->_iosurface,&n);BAD(d->_hasIosurfaceBacking,true);BAD(d->_parentBuffer,&n);
    BAD(e->_shengR3Target,true);BAD(e->_colorAttachments[0],s);BAD(e->_colorAttachments[2],s);
    BAD(e->_resolveAttachments[0],s);BAD(e->_renderWidth,0);BAD(e->_renderHeight,3048);
    BAD(slots.fragmentSamplers[1],nil);BAD(sampler->_hasParams,NO);BAD(sampler->_params.unnormalized_coords,true);
#undef BAD
    for (unsigned init: {0u,2u,3u}) {s->_shengR3Init.store(init);assert(!run());}
    s->_shengR3Init.store(1);assert(run()==magic);
    b.width=2032;b.height=3048;assert(!run());b.width=1016;b.height=1524;
    // Inline-only shader ignores unrelated bound pixel-coordinate samplers.
    f->_shengUVTag=0x10000;assert(run(2,4)==magic);
    for(unsigned idx: {1u,2u,3u,31u,63u,64u,65u,127u}) {
        f->_shengUVTag=(idx<<16)|2u;
        p->_fsUsedTexSlotMaskLo=idx<64u?1ull<<idx:0;
        p->_fsUsedTexSlotMaskHi=idx>=64u?1ull<<(idx-64u):0;
        slots.fragmentTextures[idx]=s;
        assert(run()==magic);
    }
#if SHENG_TEST_PORTRAIT
    assert(!shengUVFamily(nil) && !shengUVFamily(@"glass_background_sdf_minimal_lpf"));
    assert(!shengUVFamily(@"simple_rim_lph2") && !shengUVFamily(@"fixed_frag_lph_cph_other"));
    assert(!shengUVFamily(@"glass_background_sdf_ce_lph_alt"));
    NSData *code = [NSData dataWithBytes:"x" length:1];
    assert(shengSameCode(code, [NSData dataWithBytes:"x" length:1]));
    assert(!shengSameCode(code, [NSData dataWithBytes:"y" length:1]));
    assert(!shengSameCode(code, nil) && !shengSameCode(nil, nil));
    assert(!shengSameCode([NSData data], [NSData data]));
    p->_shengUVPeer=nil;
    slots.fragmentSamplers[0]=sampler;
    for (unsigned group: {1u,2u,3u}) {
        p->_fsUsedTexSlotMaskLo=q->_fsUsedTexSlotMaskLo=8;
        p->_fsUsedTexSlotMaskHi=q->_fsUsedTexSlotMaskHi=0;
        p->_fsUsedSampSlotMask=q->_fsUsedSampSlotMask=(group==1u);
        p->_fsInlineSamplerCount=q->_fsInlineSamplerCount=group==1u?2u:1u;
        p->_shengR3Kind=q->_shengR3Kind=(group==3u?3u:0u);
        NSString *name=group==1u?@"fixed_frag_lph_cpf":group==2u?@"simple_rim_lpf":@"glass_background_sdf_ce_lph";
        p->_shengUVFamily=q->_shengUVFamily=shengUVFamily(name);
        assert(shengUVFamily(name)==group);
        f->_shengUVTag=0x30000u | (group==1u);
        assert(shengPairCompatible(p,q));
        q->_shengUVFamily=0;
        assert(!shengPairCompatible(p,q));
        q->_shengUVFamily=group;
        p->_shengUVPeer=q;
        assert(!run(0u,1u) && !run(1u,1u) && run(2u,1u));
#if SHENG_TEST_EDGE
        d->_res={3,0x20000000000ULL};
        auto target=[&](size_t width,size_t height) {
            e->_renderWidth=b.width=width;
            e->_renderHeight=b.height=height;
        };
        target(2048,3072);
        if (group!=1u) {
            assert(!run(2,1) && !e->_shengUVEdge);
        } else {
            // The target grows and shrinks without changing the source.
            for (bool transpose : {false,true}) {
                for (unsigned w=2016; w<=2052; ++w) {
                    for (unsigned h=3008; h<=3076; ++h) {
                        target(transpose?h:w,transpose?w:h);
                        const bool old = h<=3048 && w*h<2032u*3048u;
                        const bool widened = !old && w<=2048 && h<=3072 &&
                                             !(w==2032 && h==3048);
                        assert(run(2,1)==(old || widened));
                        assert(e->_shengUVEdge==widened);
                    }
                }
            }
            target(2048,3024);
            assert(run(2,1) && !e->_shengUVEdge);
            target(2048,3025);
            assert(run(2,1) && e->_shengUVEdge);
            target(2048,3072);
            assert(!run(0,1));
            assert(!run(1,1) && !e->_shengUVEdge);
            assert(!run(2,0) && !e->_shengUVEdge);
            assert(run(2,1) && e->_shengUVEdge);
            e->_renderWidth=2032; e->_renderHeight=3048;
            const auto clipped=shengEdge.clip.load();
            assert(run(2,1) && shengEdge.clip==clipped+1);
            target(2048,3072);
            e->_viewportCount=e->_scissorCount=1;
            slots.viewports[0]={0,0,2032,3048}; slots.scissors[0]={0,0,2032,3048};
            const auto viewed=shengEdge.viewport.load();
            assert(run(2,1) && shengEdge.viewport==viewed+1);
            slots.scissors[0].width=2031;
            assert(run(2,1) && shengEdge.viewport==viewed+1);
            e->_viewportCount=e->_scissorCount=0;
            auto refuse=[&](auto &v, auto bad) {
                auto saved=v; v=bad;
                assert(!run(2,1) && !e->_shengUVEdge);
                v=saved;
            };
            refuse(d->_res.token_id,1u); refuse(d->_res.token_id,2u);
            refuse(d->_res.gpu_va,s->_fakeSnap.gpu_va+8);
            refuse(d->_res.gpu_va,s->_gpuRotPhysView.gpu_va-128);
            refuse(d->_res.gpu_va,UINT64_MAX-8);
            refuse(d->_res.size_bytes,0u); refuse(d->_backingPurged,true);
            refuse(d->_iosurfaceRoot,&n); refuse(d->_rotation,3u);
            refuse(e->_renderWidth,2049); refuse(e->_renderHeight,3073);
            refuse(e->_singleSampleResolveCount,1u);
            refuse(d->_hasIosurfaceBacking,true); refuse(s->_rotation,0u);
            refuse(s->_gpuRotMode,1u); refuse(s->_packed,NO);
            refuse(sampler->_params.unnormalized_coords,true);
            b.storageMode=MTLStorageModeMemoryless; assert(!run(2,1)); b.storageMode=0;
            b.mipmapLevelCount=2; assert(!run(2,1)); b.mipmapLevelCount=1;
            f->_shengUVTag=0x30000; assert(!run(2,1)); f->_shengUVTag=0x30001;
            assert(shengEdge.draw==shengEdge.clip+shengEdge.viewport+shengEdge.panel+shengEdge.strip);
        }
        target(1016,1524);
#endif
        assert(run(2u,0u)==(group!=1u));
        s->_rotation=0;
        assert(!run(2u,1u));
        s->_rotation=3;
        p->_fsUsedTexSlotMaskLo=16;
        assert(!shengPairEligible(p));
        p->_fsUsedTexSlotMaskLo=8;
        p->_fsInlineSamplerCount=3;
        assert(!shengPairEligible(p));
        p->_fsInlineSamplerCount=1;
        if (group!=1u) {
            p->_fsInlineSamplers[0].dwords[1]=0x20;
            assert(!shengPairEligible(p));
            p->_fsInlineSamplers[0].dwords[1]=0;
        }
        p->_shengUVPeer=nil;
    }
    assert(shengEmit.drawFixed && shengEmit.drawRim && shengEmit.drawSdf);
    p->_shengUVFamily=q->_shengUVFamily=0;
    p->_shengR3Kind=q->_shengR3Kind=0;
    p->_fsInlineSamplerCount=q->_fsInlineSamplerCount=0;
    p->_fsUsedSampSlotMask=q->_fsUsedSampSlotMask=6;
    p->_shengUVPeer=q;
    f->_shengUVTag=0x30002u;
#endif
    // The exact same command encoder alternates eligible and unrelated draws.
    for (unsigned round=0;round<100;round++) {
        assert(run(2) && e->_pipeline==q);
        s->_rotation=0;
        assert(!run(2) && e->_pipeline==p);
        s->_rotation=3;
        assert(run(2) && e->_pipeline==q);
        assert(!run(1) && e->_pipeline==p);
    }
    printf("PASS Objective-C paired PSO selection, 100 round trips,  %d single-field rejections plus stale, omitted, extra & inline samplers, eight slot edges and probe identity\n",rejects);
    assert(extra->_hasParams && sampler->_hasParams && d->_desc==b && s->_desc==a);
}
int main(int argc, char **argv) {
    assert(argc == 3);
    program = argv[1];
    size_t n = fread(fakeArgs, 1, sizeof(fakeArgs)-1, stdin);
    assert(n < sizeof(fakeArgs)-1);
    @autoreleasepool { test(unsigned(atoi(argv[2]))); }
}
