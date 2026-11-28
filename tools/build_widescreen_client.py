"""Build an additive Item52 UnityWeb candidate outside the running installation."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.build_item25_client import unpack, compare, references_to, offline_output, digest
from tools.build_country_fix import pack_app, replace_entry
from tools.oni_il import AssemblyModel
from tools.verify_il_bodies import verify_assembly

def run(command: list[str]) -> str:
    result=subprocess.run(list(map(str,command)),capture_output=True,encoding='utf-8',errors='replace',timeout=180)
    if result.returncode: raise ValueError(result.stdout+result.stderr)
    return result.stdout.strip()

def build(app: Path, expected: str, cecil: Path, references: Path, csc: Path, mono: Path, output: Path) -> dict:
    output=offline_output(output); source=app.read_bytes()
    if digest(source)['sha256']!=expected.lower(): raise ValueError('source SHA256 differs from approved baseline')
    body,entries,_=unpack(source)
    with TemporaryDirectory(prefix='oni52-build-') as temporary:
        folder=Path(temporary);references_to(folder,references,entries)
        helper=folder/'OniWidescreen52.dll';patched=folder/'patched.dll'
        compile_log=run([csc,'/nologo','/noconfig','/nostdlib','/optimize+','/target:library','/out:'+str(helper),
            *('/reference:'+str(folder/name) for name in ('mscorlib.dll','UnityEngine.dll','Assembly-CSharp-firstpass.dll','Assembly-CSharp.dll')),
            Path(__file__).with_name('client_widescreen.cs')])
        preservation=run(['powershell','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',Path(__file__).with_name('patch_widescreen_client.ps1'),
            '-Original',folder/'Assembly-CSharp.dll','-Output',patched,'-CecilPath',cecil,'-Helper',helper])
        changed,offset=replace_entry(body,'Assembly-CSharp.dll',patched.read_bytes());candidate=pack_app(source,changed,offset)
        proof=compare(source,candidate)
        extracted=folder/'candidate.dll';extracted.write_bytes(unpack(candidate)[1]['Assembly-CSharp.dll'])
        structural=verify_assembly(extracted)
        if not structural['valid']: raise ValueError('IL structural verification failed: '+str(structural))
        model=AssemblyModel(extracted)
        # JIT all injected helper methods and native wrappers in shipped x86 Mono.
        tokens=[f'{model.method_token(rid):08x}' for rid,owner,row in model.iter_method_rows()
            if (owner.startswith('OniWidescreen52') or str(row.Name)=='OniOnGUI52' or
                owner=='FullScreenChanger' and str(row.Name) in {'Awake','addFullScreenCamera','getSceneCamera','fullScreen','get_OrthoSize'} or
                owner=='Option' and str(row.Name) in {'updateFullScreenMask','sceneChangeFullScreenMask'} or
                owner=='GloabalObjectRead' and str(row.Name) in {'setup','setupWindowCamera'} or
                owner in {'WindowMaskColor','WindowMaskPanel'} and str(row.Name)=='init' or
                owner.startswith('BrowserProxy/<openProcess>') and str(row.Name)=='MoveNext' or
                str(row.Name)=='OnGUI' and owner in {'Chat','mypageCastleTownRename','mypageSelfIntroduction','mypageSerialCodeWindow','FriendSearchWindow','vsSettingMacroProvisionWindow'}) and row.Rva]
        probe=folder/'jit.exe'
        run([csc,'/nologo','/platform:x86','/out:'+str(probe),Path(__file__).with_name('verify_item25_mono.cs')])
        jit=run([probe,mono,folder,extracted,*tokens])
        if 'assembly_loaded=true; game_code_executed=false' not in jit: raise ValueError('Mono JIT incomplete')
        manifest=dict(schema=1,**proof,preservation=preservation,compile=compile_log,structural=structural,mono_jit=jit,jit_methods=len(tokens),
            native_jit_excluded={'PoliticMapCamera.execute':'original type initializer requires Unity Quaternion internal calls; additive prefix checked by Cecil and structural IL verifier; helper Map itself is JIT verified'},
            runtime_playtest='pending after review/merge; no GUI, runtime, service, shortcuts or cloud changed')
        output.mkdir(parents=True)
        (output/'app.original.unity3d').write_bytes(source);(output/'app.unity3d').write_bytes(candidate)
        (output/'Assembly-CSharp.patched.dll').write_bytes(extracted.read_bytes())
        (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if app.read_bytes()!=source: raise ValueError('source changed while building')
    return manifest

def verify_output(output: Path, expected: str) -> dict:
    source=(output/'app.original.unity3d').read_bytes();candidate=(output/'app.unity3d').read_bytes()
    if digest(source)['sha256']!=expected.lower(): raise ValueError('rollback source differs from approved SHA256')
    manifest=json.loads((output/'manifest.json').read_text(encoding='utf-8'))
    proof=compare(source,candidate)
    if manifest.get('schema')!=1 or any(manifest.get(k)!=v for k,v in proof.items()): raise ValueError('candidate/backup differs from manifest')
    if (output/'Assembly-CSharp.patched.dll').read_bytes()!=unpack(candidate)[1]['Assembly-CSharp.dll']: raise ValueError('candidate assembly differs')
    return proof

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    build_parser=sub.add_parser('build')
    for name in ('app','cecil','references','csc','mono','output'): build_parser.add_argument('--'+name,type=Path,required=True)
    build_parser.add_argument('--base-sha256',required=True)
    for command in ('verify','rollback'):
        child=sub.add_parser(command);child.add_argument('--output',type=Path,required=True);child.add_argument('--base-sha256',required=True)
        if command=='rollback':child.add_argument('--restored',type=Path,required=True)
    args=p.parse_args()
    if args.command=='build':result=build(args.app,args.base_sha256,args.cecil,args.references,args.csc,args.mono,args.output)
    else:
        result=verify_output(args.output,args.base_sha256)
        if args.command=='rollback':
            restored=offline_output(args.restored)
            with restored.open('xb') as stream:stream.write((args.output/'app.original.unity3d').read_bytes())
            result=dict(restored=digest(restored.read_bytes()),byte_identical=True)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
