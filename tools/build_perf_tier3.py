"""Offline additive Wave4 baseline -> Item52 -> Tier3 build; never install."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_item25_client import compare, digest, offline_output, references_to, unpack, verify_mono
from tools.build_country_fix import pack_app, replace_entry
from tools.build_widescreen_client import build as build52, run
from tools.oni_il import AssemblyModel
from tools.verify_il_bodies import verify_assembly

BASE = 'a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699'


def tier(app: Path, cecil: Path, references: Path, csc: Path, mono: Path, output: Path) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    body, entries, _ = unpack(source)
    with TemporaryDirectory(prefix='oni-tier3-build-') as temporary:
        folder = Path(temporary)
        references_to(folder, references, entries)
        helper, patched, proof_path = folder/'OniPerfTier3.dll', folder/'patched.dll', folder/'methods.json'
        compile_log = run([csc, '/nologo', '/noconfig', '/nostdlib', '/optimize+', '/target:library', '/out:'+str(helper),
            *('/reference:'+str(folder/name) for name in ('mscorlib.dll', 'System.dll', 'UnityEngine.dll', 'Assembly-CSharp-firstpass.dll', 'Assembly-CSharp.dll')),
            Path(__file__).with_name('client_perf_tier3.cs')])
        patch_log = run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', Path(__file__).with_name('patch_perf_tier3.ps1'),
            '-Original', folder/'Assembly-CSharp.dll', '-Output', patched, '-CecilPath', cecil, '-Helper', helper, '-Proof', proof_path])
        changed, offset = replace_entry(body, 'Assembly-CSharp.dll', patched.read_bytes())
        candidate = pack_app(source, changed, offset)
        proof = compare(source, candidate)
        extracted = folder/'candidate.dll'; extracted.write_bytes(unpack(candidate)[1]['Assembly-CSharp.dll'])
        structural = verify_assembly(extracted)
        if not structural['valid']:
            raise ValueError('structural IL failure: '+str(structural))
        methods = json.loads(proof_path.read_text(encoding='utf-8-sig'))
        model = AssemblyModel(extracted)
        changed_names = {item['method'] for item in methods['changes']}
        # Generic AsyncLoadAsset closure requires a concrete type instantiation;
        # verifier separately prepares all its methods with GameObject in Mono.
        tokens = [f'{model.method_token(rid):08x}' for rid, owner, row in model.iter_method_rows()
            if row.Rva and (owner.startswith('OniPerfTier3') or owner in {'CallbackQueue', 'AssetCache/Cache'} and str(row.Name) in {'Update','clear'} or
                owner=='Loader' and str(row.Name)=='process' or owner.startswith('StreamingSceneChanger/<_process>') and str(row.Name)=='MoveNext' or
                owner=='WebApiClient' and str(row.Name) in {'getDecks','getDeckBonus','getProtectCharacters','getProtectEquips','getCharacterStorageInfo','httpCall','clear'} or
                owner=='RpcQueue' and str(row.Name)=='dropAllRequests' or owner=='AssetCache' and str(row.Name) in {'getCache','load'})]
        probe = folder/'jit.exe'
        run([csc, '/nologo', '/platform:x86', '/out:'+str(probe), Path(__file__).with_name('verify_item25_mono.cs')])
        jit = run([probe, mono, folder, extracted, *tokens])
        wave4 = verify_mono(extracted, folder, mono, csc)
        manifest = dict(schema=1, **proof, compile=compile_log, patch=patch_log, methods=methods,
            structural=structural, mono_jit=jit, jit_methods=len(tokens), wave4_mono_jit=wave4,
            engine_playtest='pending after cross-model review/owner merge; runtime directories and services untouched')
        output.mkdir(parents=True)
        (output/'app.original.unity3d').write_bytes(source)
        (output/'app.unity3d').write_bytes(candidate)
        (output/'Assembly-CSharp.patched.dll').write_bytes(extracted.read_bytes())
        (output/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return manifest


def build(app: Path, cecil: Path, references: Path, csc: Path, mono: Path, output: Path) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    if digest(source)['sha256'] != BASE:
        raise ValueError('require approved a02baa2d Wave4 baseline, not an old unpatched app')
    output.mkdir(parents=True)
    item52 = build52(app, BASE, cecil, references, csc, mono, output/'item52')
    perf = tier(output/'item52/app.unity3d', cecil, references, csc, mono, output/'tier3')
    proof = compare(source, (output/'tier3/app.unity3d').read_bytes())
    manifest = dict(schema=1, **proof,
        layers=[dict(name='Wave4 approved baseline (already present in a02baa2d)', sha256=BASE,
                     helpers=['oniDispatchRecoverable25','oniMissionOverflow25'], mono_jit=perf['wave4_mono_jit']),
                dict(name='Item52', source=item52['source'], candidate=item52['candidate'], preservation=item52['preservation'], jit_methods=item52['jit_methods']),
                dict(name='Tier3', source=perf['source'], candidate=perf['candidate'], changes=perf['methods']['changes'],
                     preserved_methods=perf['methods']['preserved_methods'], wave4_preserved=True, item52_preserved=True)],
        zero_conflicts=True, preserved_non_assembly_entries=len(proof['preserved_entries']),
        runtime_playtest='pending after review and merge; no install, client launch, service or cloud mutation')
    (output/'app.unity3d').write_bytes((output/'tier3/app.unity3d').read_bytes())
    (output/'app.original.unity3d').write_bytes(source)
    (output/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    if app.read_bytes() != source:
        raise ValueError('input changed during build')
    return manifest


def verify(output: Path) -> dict:
    manifest = json.loads((output/'manifest.json').read_text(encoding='utf-8'))
    source, candidate = (output/'app.original.unity3d').read_bytes(), (output/'app.unity3d').read_bytes()
    if digest(source)['sha256'] != BASE: raise ValueError('baseline mismatch')
    proof = compare(source, candidate)
    if any(manifest.get(k) != v for k, v in proof.items()): raise ValueError('manifest mismatch')
    if candidate != (output/'tier3/app.unity3d').read_bytes(): raise ValueError('layer mismatch')
    if (output/'item52/app.original.unity3d').read_bytes() != source: raise ValueError('Item52 source mismatch')
    if (output/'tier3/app.original.unity3d').read_bytes() != (output/'item52/app.unity3d').read_bytes(): raise ValueError('Tier3 source mismatch')
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__); commands = parser.add_subparsers(dest='command', required=True)
    b = commands.add_parser('build')
    for name in ('app','cecil','references','csc','mono','output'): b.add_argument('--'+name, type=Path, required=True)
    v = commands.add_parser('verify'); v.add_argument('--output', type=Path, required=True)
    r = commands.add_parser('rollback'); r.add_argument('--output', type=Path, required=True); r.add_argument('--restored', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'build':
        result = build(args.app, args.cecil, args.references, args.csc, args.mono, args.output)
    else:
        result = verify(args.output)
        if args.command == 'rollback':
            restored = offline_output(args.restored)
            with restored.open('xb') as stream: stream.write((args.output/'app.original.unity3d').read_bytes())
            result = dict(byte_identical=True, restored=digest(restored.read_bytes()))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__': main()
