"""Run the exact B1 brightness dispatch code, with only the build query mocked."""
import os, subprocess as sp, tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
src = here.parents[1]/'scripts/appsync/BacklightMode.m'

def main():
    source = src.read_text()
    start = source.index('// Only for sheng on iPadOS')
    end = source.index('static BOOL (*originalInit)')
    if not (start < end and source.count('prepareDisplayRestore();') == 1):
        raise ValueError('not B1')
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)
        (out/'candidate.inc').write_text(source[start:end])
        flags = ['xcrun','clang','-fobjc-arc','-fblocks','-Wall','-Wextra','-Werror','-O1','-fno-omit-frame-pointer']
        env = dict(os.environ,TMPDIR=directory,CLANG_MODULE_CACHE_PATH=directory+'/modules')
        sdk = sp.check_output(['xcrun','--sdk','iphoneos','--show-sdk-path'],text=True).strip()
        sp.run([*flags,'-target','arm64e-apple-ios27.0','-isysroot',sdk,'-fsyntax-only',src],check=True,env=env)
        sp.run([*flags,'-I',out,'-fsanitize=address,undefined','-fno-sanitize-recover=all',
                '-framework','Foundation',here/'display_host.m','-o',out/'test'],check=True,env=env)
        sp.run([out/'test'],check=True,timeout=10,env=env)

if __name__ == '__main__':
    main()
