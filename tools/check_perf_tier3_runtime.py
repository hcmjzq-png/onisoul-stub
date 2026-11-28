"""Execute the production performance helper against controlled Unity stubs in shipped x86 Mono."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.build_item25_client import references_to, digest
from tools.build_widescreen_client import run
from tools.oni_il import AssemblyModel

def check(references: Path, csc: Path, mono: Path) -> dict:
    with TemporaryDirectory(prefix='oni-tier3-runtime-') as temporary:
        folder=Path(temporary);references_to(folder,references,{})
        fixture=folder/'PerfFixture.dll';probe=folder/'probe.exe'
        compile_log=run([csc,'/nologo','/noconfig','/nostdlib','/optimize+','/define:LEGACY_MONO','/target:library','/out:'+str(fixture),
            *('/reference:'+str(folder/name) for name in ('mscorlib.dll','System.dll')),
            Path(__file__).with_name('client_perf_tier3.cs'),Path(__file__).resolve().parents[1]/'tests/fixtures/perf_tier3_runtime.cs'])
        run([csc,'/nologo','/platform:x86','/out:'+str(probe),Path(__file__).with_name('verify_perf_tier3_mono.cs')])
        model=AssemblyModel(fixture)
        token=next(f'{model.method_token(rid):08x}' for rid,owner,row in model.iter_method_rows() if owner=='PerfRuntime' and str(row.Name)=='Main')
        output=run([probe,mono,folder,fixture,'run:'+token])
        if 'original_mono_runtime_fixture=passed' not in output:raise ValueError('fixture did not execute')
        return dict(compile=compile_log,output=output,mono=digest(mono.read_bytes()),boundary='production helper with controlled stubs; no Unity engine, client or services started')

def main():
    import json
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('references','csc','mono'):p.add_argument('--'+name,type=Path,required=True)
    args=p.parse_args();print(json.dumps(check(args.references,args.csc,args.mono),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
