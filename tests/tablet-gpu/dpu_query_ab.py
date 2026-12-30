#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A/B the real user client and Metal mode reader against software peers. No device access."""
import argparse
import hashlib
from pathlib import Path
import runpy
import sys
import tempfile

BOARD = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOARD / 'scripts'))
from sheng import sheng_tablet_drivers as tablet  # noqa: E402

def checked(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Unreviewed source: ' + path.name)
    return data.decode()

def change(s, old, new):
    if s.count(old) != 1:
        raise ValueError('Expected one fixture anchor: ' + old[:64])
    return s.replace(old, new)

HOOKS = r"""
#include <atomic>
#include <cstdlib>
static bool ready = true, companion = false;
extern "C" {
volatile int32_t native_dpu9_ubwc_mode = 0;
bool native_adreno_dpu_ubwc_ready(void) { return ready; }
bool native_adreno_ubwc_companion_state_ready(void) { return companion; }
}
struct NmV2Device { uint32_t flags; };
using BOOL = bool;
constexpr BOOL YES = true, NO = false;
static uint64_t nowNsTest = 1;
static unsigned sysctlReads = 0;
static int fallback = -1;
static uint64_t nm_v2_uptime_ns() {return nowNsTest;}
static int32_t nm_v2_device_dpu_ubwc_scanout_mode(NmV2Device *d) {
    const uint32_t raw = (d->flags >> 10) & 3u;
    return raw <= 2 ? int32_t(raw) : 0;
}
static int read_test_sysctl(const char *, void *ptr, size_t *size, void *, size_t) {
    ++sysctlReads;
    if(fallback < 0 || *size != sizeof(int)) return -1;
    *static_cast<int *>(ptr) = fallback;
    return 0;
}
"""

# Insert into the full transaction after the reference QUERY reply.
CASES = r"""
        static_assert(sizeof(NativeAdrenoAbiParams) == 24);
        unsigned tested = 0, advertised = 0;
        for(int server : {0, 1}) {
            p.client.setRenderServer(server);
            for(int proto : {0, 1}) {
                companion = bool(proto);
                native_dpu9_ubwc_mode = 0;
                NativeAdrenoAbiParams reference{};
                CHECK(p.client.query(&reference) == kIOReturnSuccess);
                CHECK(bool(reference.flags & NativeAdrenoParamsUbwcCompanionState) == companion);
                CHECK((reference.flags & (3u << 10)) == 0);
                for(int hw : {0, 1}) {
                    ready = bool(hw);
                    // Reread the live mode after enabling and then disabling, with the same client.
                    for(int value : {-1, 0, 1, 2, 3, 6, 0}) {
                        native_dpu9_ubwc_mode = value;
                        NativeAdrenoAbiParams reply{};
                        CHECK(p.client.dispatch(NativeAdrenoMethodQuery,nullptr,0,&reply,
                                                sizeof(reply),&ringclock) == kIOReturnSuccess);
                        bool allow = trial && server && proto && hw && value == 2;
                        NativeAdrenoAbiParams expected = reference;
                        if(allow) expected.flags |= 2u << 10;
                        CHECK(std::memcmp(&reply,&expected,sizeof(reply)) == 0);
                        NmV2Device dev{reply.flags};
                        nowNsTest += 2000000001ULL;
                        fallback = -1;
                        sysctlReads = 0;
                        const int got = nm_v2_dpu_ubwc_scanout_mode(&dev);
                        CHECK(got == (allow ? 2 : 0));
                        CHECK(sysctlReads == (allow ? 0u : 2u));
                        ++tested;
                        advertised += got == 2;
                    }
                }
            }
        }
        CHECK(tested == 56 && advertised == (trial ? 1u : 0u));
        std::printf("QUERY %s cases=%u mode2=%u\n",trial ? "trial" : "control",tested,advertised);
        // A working fallback would already reveal mode 2. The A/B test alone cannot
        // establish which result occurred on a real iPadOS boot.
        NmV2Device devNone{0};
        fallback = 2;
        sysctlReads = 0;
        nowNsTest += 2000000001ULL;
        CHECK(nm_v2_dpu_ubwc_scanout_mode(&devNone) == 2 && sysctlReads == 1);
        fallback = -1;
        nowNsTest += 1999999999ULL;
        CHECK(nm_v2_dpu_ubwc_scanout_mode(&devNone) == 2 && sysctlReads == 1);
        nowNsTest += 1;
        CHECK(nm_v2_dpu_ubwc_scanout_mode(&devNone) == 0 && sysctlReads == 3);
        p.client.setRenderServer(false);
        companion = false;
        ready = true;
        native_dpu9_ubwc_mode = 0;
"""

def verify_pair(kit, out, client, compile_one, run):
    code = checked(kit / 'tests/test_userclient.cpp',
                   'e78ce77c874de4dac64ccfde1cf75f20c0e443a5866a3d7535ccc6547da70b27')
    base = metal / 'rust/backend-xnu-adreno/src'
    abi = checked(base / 'abi.rs', 'f6bea5b52c1b8c381b83f0dda9b1c0087310f768f5a042f1e7179302e36f86c1')
    backend = checked(base / 'lib.rs', '9eb7d7a0d80eb6c663db430e4f8d922646202d0208488ba4960740149e65478c')
    if not ('DPU_UBWC_MODE_SHIFT: u32 = 10;' in abi and 'DPU_UBWC_MODE_MASK: u32 = 3;' in abi and
            '(p.flags >> params_flags::DPU_UBWC_MODE_SHIFT) & params_flags::DPU_UBWC_MODE_MASK' in backend and
            'Ok(if mode <= 2 { mode } else { 0 })' in backend):
        raise ValueError('The host decoder differs from the pinned Metal ABI')
    objc = checked(metal / 'objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm',
                   '00124768fa6a3086fac09ce4b86813bd004cfb6afec4928c71695585c7726279')
    start = objc.index('static inline int nm_v2_dpu_ubwc_scanout_mode(NmV2Device *dev) {')
    reader = objc[start:objc.index('\n}', start)+2].replace('sysctlbyname(', 'read_test_sysctl(')
    code = change(code, 'extern "C" bool native_adreno_dpu_ubwc_ready(void) { return true; }',
                  HOOKS + reader)
    anchor = '        CHECK(params.input_bits==32 && params.output_bits==40);'
    code = change(code, anchor, anchor + CASES)
    patched = tablet.stage(kit, tablet.USERCLIENT, out / 'staged')
    if trial_source and patched.read_bytes() != trial_source.read_bytes():
        raise ValueError('Trial source differs from the arm64e build')
    for trial in (False, True):
        name = 'query_trial' if trial else 'query_control'
        source = out / (name + '.cpp')
        source.write_text('static constexpr bool trial = ' + str(trial).lower() + ';\n' + code)
        objects = list(client)
        if trial:
            objects[objects.index(out / 'NativeAdrenoUserClient.o')] = compile_one(patched)
        run(name, objects, source)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--metal', type=Path, required=True)
    parser.add_argument('--trial-source', type=Path)
    args = parser.parse_args()
    metal, trial_source = args.metal, args.trial_source
    check = runpy.run_path(str(BOARD / 'scripts/checks/check-tablet-spans.py'))['check']
    with tempfile.TemporaryDirectory(prefix='sheng-dpu-query-') as scratch:
        check(args.tree.resolve(), Path(scratch), verify_pair)
