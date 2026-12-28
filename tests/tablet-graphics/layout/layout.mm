// SPDX-License-Identifier: BSD-2-Clause-Patent
// Own synthetic objects only. MockXnuTransport cannot run GPU blits.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurface.h>
#include "native_metal/resource_contract.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include <algorithm>
extern "C" id<MTLDevice> nm_v2_create_host_test_device(void);
extern "C" void nm_v2_host_test_set_ws_proc_override(int);
extern "C" void nm_v2_host_test_set_ubwc_mode_override(int);
extern "C" uint32_t nm_v2_host_test_set_chip_id(id<MTLDevice>,uint32_t);
extern "C" uint16_t nm_v2_host_test_texture_layout(id<MTLTexture>);
extern "C" BOOL nm_v2_host_test_texture_pack_a740_desc(id<MTLTexture>,uint32_t[16]);

static const char *layout(id<MTLTexture> texture) {
    if (!texture) return "nil";
    switch (nm_v2_host_test_texture_layout(texture)) {
    case NM_LAYOUT_LINEAR: return "linear";
    case NM_LAYOUT_UBWC_4: return "ubwc";
    case NM_LAYOUT_TILED_6_3: return "tile";
    default: return "other";
    }
}

// Unaligned destination row pitches plus a nonzero origin test subrect CPU access.
// Padded bytes are ignored on input and must not be overwritten on output.
static const char *readWrite(id<MTLTexture> texture, unsigned bpp, bool block = false) {
    if (!texture) return "nil";
    if (texture.storageMode!=MTLStorageModeShared || bpp==0) return "-";
    if (nm_v2_host_test_texture_layout(texture)!=NM_LAYOUT_LINEAR) return "GPU_needed";
    const size_t width = block ? 32 : 9, height = block ? 16 : 7;
    const size_t x = (texture.width-width) / (block ? 4 : 1) * (block ? 4 : 1);
    const size_t y = (texture.height-height) / (block ? 4 : 1) * (block ? 4 : 1);
    const size_t bytes = width / (block ? 4 : 1) * bpp;
    const size_t pitch = bytes + (block ? 16 : bpp*3), rows = height / (block ? 4 : 1);
    std::vector<unsigned char> in(rows*pitch,0x57), out(rows*pitch+16,0x31);
    for (size_t j=0;j<rows;++j)
        for (size_t k=0;k<bytes;++k) in[j*pitch+k]=(unsigned char)((j*23+k*31+9)&255);
    auto rect=MTLRegionMake2D(x,y,width,height);
    [texture replaceRegion:rect mipmapLevel:0 withBytes:in.data() bytesPerRow:pitch];
    [texture getBytes:out.data() bytesPerRow:pitch fromRegion:rect mipmapLevel:0];
    for (size_t j=0;j<rows;++j) {
        if (memcmp(in.data()+j*pitch,out.data()+j*pitch,bytes)) return "mismatch";
        for (size_t k=bytes;k<pitch;++k) if(out[j*pitch+k]!=0x31) return "overrun";
    }
    for(size_t k=rows*pitch;k<out.size();++k) if(out[k]!=0x31) return "overrun";
    return "match";
}

static void report(const char *name,id<MTLTexture> t, size_t required, unsigned bpp, bool block=false) {
    uint32_t words[16]{};
    bool packed = t && nm_v2_host_test_texture_pack_a740_desc(t,words);
    printf("%s\t%s\t%lu\t%zu\t%d\t%s\n",name,layout(t),(unsigned long)t.allocatedSize,required,
           (int)packed,readWrite(t,bpp,block));
}

static void ordinary(id<MTLDevice> dev) {
    auto texture = [&](const char *name, size_t w,size_t h,MTLPixelFormat pixel,MTLStorageMode storage,MTLTextureUsage usage,
                       int levels,int arrays,bool heap,bool ws,bool opt,unsigned bpp,bool block=false) {
        @autoreleasepool {
            nm_v2_host_test_set_ws_proc_override(ws?1:0);
            MTLTextureDescriptor *td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:pixel width:w height:h mipmapped:NO];
            td.storageMode=storage;
            td.usage=usage;
            td.mipmapLevelCount=levels;
            td.allowGPUOptimizedContents=opt;
            if(arrays>1){td.textureType=MTLTextureType2DArray;td.arrayLength=arrays;}
            MTLSizeAndAlign size=[dev heapTextureSizeAndAlignWithDescriptor:td];
            if(heap) {
                MTLHeapDescriptor *hd=[[MTLHeapDescriptor alloc] init];
                hd.storageMode=storage;
                hd.size=size.size;
                id<MTLHeap> obj=[dev newHeapWithDescriptor:hd];
                report(name,[obj newTextureWithDescriptor:td],size.size,bpp,block);
            } else {
                report(name,[dev newTextureWithDescriptor:td],0,bpp,block);
            }
        }
    };
    const auto BG=MTLPixelFormatBGRA8Unorm, RG=MTLPixelFormatRGBA8Unorm;
    const auto P=MTLStorageModePrivate,S=MTLStorageModeShared;
    const MTLTextureUsage R=MTLTextureUsageShaderRead, RT=R|MTLTextureUsageRenderTarget;
    for(int heap=0;heap<2;++heap) {
        printf("# %s\n",heap?"heap":"ordinary");
        texture("full-BGRA-RT-private",3048,2032,BG,P,RT,1,1,heap,0,1,0);
        texture("full-BGRA-RT-shared",3048,2032,BG,S,RT,1,1,heap,0,1,4);
        texture("full-BGRA-RT-shared-WS",3048,2032,BG,S,RT,1,1,heap,1,1,4);
        texture("portrait-BGRA-RT-shared",2032,3048,BG,S,RT,1,1,heap,0,1,4);
        texture("full-RGBA-SR-shared",3048,2032,RG,S,R,1,1,heap,0,1,4);
        texture("full-RGBA-SR-3mips-private",3048,2032,RG,P,R,3,1,heap,0,1,0);
        texture("full-RGBA-SR-3mips-shared",3048,2032,RG,S,R,3,1,heap,0,1,4);
        texture("full-RGBA-SR-3mips-WS",3048,2032,RG,P,R,3,1,heap,1,1,0);
        texture("full-RGBA-RT-3mips-private",3048,2032,RG,P,RT,3,1,heap,0,1,0);
        texture("power2-RGBA-SR-shared",512,512,RG,S,R,1,1,heap,0,1,4);
        texture("power2-BGRA-SR-shared",512,512,BG,S,R,1,1,heap,0,1,4);
        texture("power2-RGBA-SR-PFV",512,512,RG,S,R|MTLTextureUsagePixelFormatView,1,1,heap,0,1,4);
        texture("power2-RGBA-SR-WS",512,512,RG,S,R,1,1,heap,1,1,4);
        texture("power2-RGBA-SR-small",128,128,RG,S,R,1,1,heap,0,1,4);
        texture("power2-RGBA-SR-threshold",128,256,RG,S,R,1,1,heap,0,1,4);
        texture("power2-R8-SR-shared",512,512,MTLPixelFormatR8Unorm,S,R,1,1,heap,0,1,1);
        texture("small-BGRA-RT-private",64,64,BG,P,RT,1,1,heap,0,1,0);
        texture("small-BGRA-RT-shared",64,64,BG,S,RT,1,1,heap,0,1,4);
        texture("small-BGRA-SR-private",64,64,BG,P,R,1,1,heap,0,1,0);
        texture("small-BGRA-SR-4mips",64,64,BG,P,R,4,1,heap,0,1,0);
        texture("small-RGBA-SR-4mips-just-below",127,129,RG,P,R,4,1,heap,0,1,0);
        texture("small-RGBA-SR-4mips-threshold",128,128,RG,P,R,4,1,heap,0,1,0);
        texture("private-RGBA-SR-allowGPUfalse",512,512,RG,P,R,4,1,heap,0,0,0);
        texture("private-RGBA-SR-4layers",512,512,RG,P,R,1,4,heap,0,1,0);
        texture("shared-RGBA-SR-4layers",512,512,RG,S,R,1,4,heap,0,1,4);
        texture("private-RGBA-SR-6mips",512,512,RG,P,R,6,1,heap,0,1,0);
        texture("private-RGBA-RW-6mips",512,512,RG,P,R|MTLTextureUsageShaderWrite,6,1,heap,0,1,0);
        texture("private-RG8-PFV-6mips",512,512,MTLPixelFormatRG8Unorm,P,R|MTLTextureUsagePixelFormatView,6,1,heap,0,1,0);
        texture("private-ASTC-1mip",512,512,MTLPixelFormatASTC_4x4_LDR,P,R,1,1,heap,0,1,0);
        texture("private-ASTC-6mips",512,512,MTLPixelFormatASTC_4x4_LDR,P,R,6,1,heap,0,1,0);
        texture("shared-ASTC-1mip",512,512,MTLPixelFormatASTC_4x4_LDR,S,R,1,1,heap,0,1,16,true);
        texture("shared-BC7-SR-atlas",4080,240,MTLPixelFormatBC7_RGBAUnorm,S,R,1,1,heap,0,1,16,true);
        texture("shared-R8-1080-RT",1920,1080,MTLPixelFormatR8Unorm,S,RT,1,1,heap,0,1,1);
        texture("shared-RG8-540-RT",960,540,MTLPixelFormatRG8Unorm,S,RT,1,1,heap,0,1,2);
        texture("private-R8-SR-1080",1920,1080,MTLPixelFormatR8Unorm,P,R,1,1,heap,0,1,0);
    }
}

static void imported(id<MTLDevice> dev) {
    printf("# synthetic-surface\n");
    const auto R=MTLTextureUsageShaderRead;
    const auto RT=MTLTextureUsageRenderTarget|R;
    for(int ws=0; ws<2; ++ws) {
        nm_v2_host_test_set_ws_proc_override(ws);
        nm_v2_host_test_set_ubwc_mode_override(0);
        for(int portrait=0; portrait<2; ++portrait) @autoreleasepool {
            const size_t w=portrait?2032:3048, h=portrait?3048:2032, bpr=((w*4+63)/64)*64;
            NSDictionary *props=@{(id)kIOSurfaceWidth:@(w),(id)kIOSurfaceHeight:@(h),(id)kIOSurfaceBytesPerElement:@4,
                                  (id)kIOSurfaceBytesPerRow:@(bpr),(id)kIOSurfaceAllocSize:@(bpr*h),
                                  (id)kIOSurfacePixelFormat:@((unsigned)'BGRA')};
            IOSurfaceRef surface=IOSurfaceCreate((__bridge CFDictionaryRef)props);
            if(!surface) {fprintf(stderr,"Blank IOSurfaceCreate failed\n"); exit(3);}
            MTLTextureDescriptor *td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:w height:h mipmapped:NO];
            td.storageMode=MTLStorageModeShared;
            td.usage=RT;
            report(ws?(portrait?"WS-portrait":"WS-landscape"):(portrait?"app-portrait":"app-landscape"),
                   [dev newTextureWithDescriptor:td iosurface:surface plane:0],0,4);
            CFRelease(surface);
        }
    }
    nm_v2_host_test_set_ws_proc_override(0);
    for(int large=0; large<2; ++large) @autoreleasepool {
        const size_t w=large?3840:1920,h=large?2160:1080;
        NSArray *planes=@[
          @{(id)kIOSurfacePlaneWidth:@(w),(id)kIOSurfacePlaneHeight:@(h),(id)kIOSurfacePlaneBytesPerRow:@(w),
            (id)kIOSurfacePlaneBytesPerElement:@1,(id)kIOSurfacePlaneOffset:@0,(id)kIOSurfacePlaneSize:@(w*h)},
          @{(id)kIOSurfacePlaneWidth:@(w/2),(id)kIOSurfacePlaneHeight:@(h/2),(id)kIOSurfacePlaneBytesPerRow:@(w),
            (id)kIOSurfacePlaneBytesPerElement:@2,(id)kIOSurfacePlaneOffset:@(w*h),(id)kIOSurfacePlaneSize:@(w*h/2)}];
        NSDictionary *props=@{(id)kIOSurfaceWidth:@(w),(id)kIOSurfaceHeight:@(h),(id)kIOSurfacePixelFormat:@((unsigned)'420v'),
                             (id)kIOSurfacePlaneInfo:planes,(id)kIOSurfaceAllocSize:@(w*h*3/2)};
        IOSurfaceRef surface=IOSurfaceCreate((__bridge CFDictionaryRef)props);
        if(!surface) {fprintf(stderr,"Blank 420v IOSurfaceCreate failed\n"); exit(3);}
        MTLTextureDescriptor *y=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR8Unorm width:w height:h mipmapped:NO];
        MTLTextureDescriptor *uv=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG8Unorm width:w/2 height:h/2 mipmapped:NO];
        y.storageMode=uv.storageMode=MTLStorageModeShared;
        y.usage=uv.usage=R;
        id<MTLTexture> ty=[dev newTextureWithDescriptor:y iosurface:surface plane:0];
        id<MTLTexture> tuv=[dev newTextureWithDescriptor:uv iosurface:surface plane:1];
        report(large?"2160-Y":"1080-Y",ty,0,1);
        report(large?"2160-UV":"1080-UV",tuv,0,2);
        CFRelease(surface);
    }
}

int main(int argc, char **argv) {
    setvbuf(stdout,nullptr,_IOLBF,0);
    @autoreleasepool {
        id<MTLDevice> dev=nm_v2_create_host_test_device();
        assert(dev);
        nm_v2_host_test_set_chip_id(dev,argc>1&&!strcmp(argv[1],"a750")?NM_ADRENO750_CHIP_ID:NM_ADRENO740_CHIP_ID);
        if (argc>1&&!strcmp(argv[1],"surfaces")) imported(dev);
        else ordinary(dev);
    }
    return 0;
}
