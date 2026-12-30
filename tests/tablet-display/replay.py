#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the real black swap body and standby state machine in the upstream PM test harness."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
root = here.parents[1]
board_dir = root / "package"
library = runpy.run_path(str(root / "scripts/sheng/sheng_tablet_drivers.py"))


def replay(component, tree, item):
    d = tree / "drivers/GopFramebuffer"
    d.mkdir(parents=True)
    (d / "Test").mkdir()
    for path in component.glob("*.h"):
        shutil.copyfile(path, d / path.name)
    for name in ("NativeGOPPresenter.cpp", "Test/check-pm-standby.py"):
        shutil.copyfile(component / name, d / name)
    if item == "upstream":
        shutil.copyfile(component / library["DISPLAY"], d / library["DISPLAY"])
    else:
        library["stage"](component, library["DISPLAY"], d)
    source = (d / library["DISPLAY"]).read_text()
    board = (board_dir / "ShengDisplayStandby.cpp").read_text()
    test=(d/'Test/check-pm-standby.py').read_text()
    def sub(a,b):
        nonlocal test
        if test.count(a)!=1:raise ValueError((a,test.count(a)))
        test=test.replace(a,b)
    # The original host test frees its callback while the off thread is
    # still spinning. Keep it alive until both consumers have finished.
    # Same change in the control and tablet harness. Keep ASan enabled.
    sub('        gOnStandbySpinWait = nullptr;\n        assert(!pmOffDone.load',
        '        assert(!pmOffDone.load')
    anchor = '        pmOffThread.join();\n        waitCallIdle(d.pmWakeCall);'
    sub(anchor, anchor + '\n        gOnStandbySpinWait = nullptr;')
    sub('struct IOMemoryMap : OSObject {','struct IOMemoryMap : OSObject {\n    uint64_t getPhysicalAddress() const { return 0x100000; }')
    sub('class NativeLegacyDisplay : public IOMobileFramebufferLegacy {',(here/'replay-state.inc').read_text()+'\nclass NativeLegacyDisplay : public IOMobileFramebufferLegacy {')
    sub('        int shownSlots[native_dpu::kMaxLayers]', '''        int pendingSlots[native_dpu::kMaxLayers] = {}, stagedSlots[native_dpu::kMaxLayers] = {};
        unsigned reservedSlotMask=0, pendingActiveCount=0;
        bool pendingHasCounter=false;
        int shownSlots[native_dpu::kMaxLayers]''')
    sub('    void resetMultiLayerOnCancel() {}',(here/'replay-members.inc').read_text()+'    void resetMultiLayerOnCancel() {}')
    sub('int main() {','int main() {\n'+(here/'replay-cases.inc').read_text())
    begin=source.index('                PE_Video blank={};',source.index('    bool kickOnceMultiLayer('))
    end=source.index('            }\n            if(!gpuBypass',begin)
    black=source[begin:end].replace('__asm__ volatile("dsb sy" ::: "memory");','std::atomic_thread_fence(std::memory_order_seq_cst);')
    logical='#define SHENG_IPADOS27_LOGICAL_BLANK 1' in source
    header=(board_dir/'ShengDisplayStandby.h').read_text()
    enums=header[header.index('enum sheng_disp_standby_mode {'):header.index('enum sheng_disp_standby_action {')]
    code=''
    if logical:
        begin=board.index('extern "C" bool sheng_display_note_logical_blank(')
        code='#define SHENG_IPADOS27_LOGICAL_BLANK 1\n'+board[begin:board.index('\n}',begin)+2].replace('sheng_display_note_logical_blank','test_logical')+'\nstatic bool(*logicalHook)()=test_logical;\n#define sheng_display_note_logical_blank (*logicalHook)\n'
    if "if(!directBoot || (backendActive && !displayMmioReady()))" in black:code="#define TEST_RECOVERY 1\n"+code
    sub("    (root / 'test.cpp').write_text(harness)",f"    (root / 'state.inc').write_text({enums!r})\n    (root / 'board.inc').write_text({code!r})\n    (root / 'black.inc').write_text({black!r})\n    (root / 'test.cpp').write_text(harness)")
    path=tree/(item+'-pm-replay.py');path.write_text(test)
    print('test',item,flush=True)
    subprocess.run([sys.executable,'-B',str(path),str(d/'NativeLegacyDisplay.cpp')],check=True,cwd=tree)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass the assembled UniXNU tree")
    component = Path(sys.argv[1]).resolve() / "drivers/GopFramebuffer"
    with tempfile.TemporaryDirectory(prefix="sheng-standby-") as tmp:
        for case in ("upstream", "tablet"):
            replay(component, Path(tmp) / case, case)
