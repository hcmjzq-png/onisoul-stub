"""Offline additive Wave4 baseline -> Item52 -> Tier3 build; never install."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_item25_client import compare, digest, offline_output, references_to, unpack, verify_mono
from tools.build_country_fix import pack_app, replace_entry
from tools.build_widescreen_client import build as build52, verify_output as verify52, run
from tools.oni_il import AssemblyModel
from tools.verify_il_bodies import verify_assembly
from tools.check_perf_tier3_runtime import check as check_runtime

BASE = 'a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699'


def tier(app: Path, cecil: Path, references: Path, csc: Path, mono: Path, output: Path) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    body, entries, _ = unpack(source)
    baseline = (app.parent/'app.original.unity3d').read_bytes()
    if digest(baseline)['sha256'] != BASE: raise ValueError('Item52 rollback source is not the Wave4 baseline')
    with TemporaryDirectory(prefix='oni-tier3-build-') as temporary:
        folder = Path(temporary)
        references_to(folder, references, entries)
        original=folder/'item52.original.dll';original.write_bytes(entries['Assembly-CSharp.dll'])
        prepared=folder/'prepared-reference.dll'
        run(['powershell','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',Path(__file__).with_name('patch_perf_tier3.ps1'),
            '-PrepareReference','-Original',original,'-Output',prepared,'-CecilPath',cecil])
        (folder/'Assembly-CSharp.dll').write_bytes(prepared.read_bytes())
        helper, patched, proof_path = folder/'OniPerfTier3.dll', folder/'patched.dll', folder/'methods.json'
        wave4 = folder/'wave4.dll'; wave4.write_bytes(unpack(baseline)[1]['Assembly-CSharp.dll'])
        layer_proof = folder/'item52-methods.json'
        helper_source = Path(__file__).with_name('client_perf_tier3.cs').read_bytes()
        local_source = folder/'client_perf_tier3.cs'; local_source.write_bytes(helper_source)
        compile_log = run([csc, '/nologo', '/noconfig', '/nostdlib', '/optimize+', '/target:library', '/out:'+str(helper),
            *('/reference:'+str(folder/name) for name in ('mscorlib.dll', 'System.dll', 'UnityEngine.dll', 'Assembly-CSharp-firstpass.dll', 'Assembly-CSharp.dll')),
            local_source])
        patch_log = run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', Path(__file__).with_name('patch_perf_tier3.ps1'),
            '-Original', original, '-Output', patched, '-CecilPath', cecil, '-Helper', helper, '-Proof', proof_path,
            '-Wave4', wave4, '-LayerProof', layer_proof])
        # Re-import a freshly compiled helper into the same input, without
        # repeating Mono/IL tests, to prove compiler MVIDs/timestamps cannot
        # affect the delivered assembly or compressed container.
        repeat_helper = folder/'repeat'/'OniPerfTier3.dll'; repeat_helper.parent.mkdir()
        run([csc, '/nologo', '/noconfig', '/nostdlib', '/optimize+', '/target:library', '/out:'+str(repeat_helper),
            *('/reference:'+str(folder/name) for name in ('mscorlib.dll','System.dll','UnityEngine.dll','Assembly-CSharp-firstpass.dll','Assembly-CSharp.dll')), local_source])
        repeated = folder/'repeated.dll'
        run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', Path(__file__).with_name('patch_perf_tier3.ps1'),
            '-Original', original, '-Output', repeated, '-CecilPath', cecil, '-Helper', repeat_helper,
            '-Proof', folder/'repeat-methods.json', '-Wave4', wave4, '-LayerProof', folder/'repeat-item52.json'])
        if patched.read_bytes() != repeated.read_bytes(): raise ValueError('Tier3 assembly build is not deterministic')
        changed, offset = replace_entry(body, 'Assembly-CSharp.dll', patched.read_bytes())
        candidate = pack_app(source, changed, offset)
        repeated_body,repeated_offset=replace_entry(body,'Assembly-CSharp.dll',repeated.read_bytes())
        if candidate!=pack_app(source,repeated_body,repeated_offset): raise ValueError('Tier3 compressed container is not deterministic')
        proof = compare(source, candidate)
        extracted = folder/'candidate.dll'; extracted.write_bytes(unpack(candidate)[1]['Assembly-CSharp.dll'])
        structural = verify_assembly(extracted)
        if not structural['valid']:
            raise ValueError('structural IL failure: '+str(structural))
        methods = json.loads(proof_path.read_text(encoding='utf-8-sig'))
        item52_methods = json.loads(layer_proof.read_text(encoding='utf-8-sig'))
        if {p['method'] for p in methods['changes']} & {p['method'] for p in item52_methods['changes']}:
            raise ValueError('performance whitelist overlaps Item52 original methods')
        model = AssemblyModel(extracted)
        # Generic AsyncLoadAsset closure requires a concrete type instantiation;
        # verifier separately prepares all its methods with GameObject in Mono.
        tokens = [f'{model.method_token(rid):08x}' for rid, owner, row in model.iter_method_rows()
            if row.Rva and (owner.startswith('OniPerfTier3') or owner in {'CallbackQueue', 'AssetCache/Cache'} and str(row.Name) in {'Update','clear'} or
                owner=='Loader' and str(row.Name) in {'process','cancelAllRequest','oniPerfRequestValid'} or owner.startswith('StreamingSceneChanger/<_process>') and str(row.Name)=='MoveNext' or
                owner=='WebApiClient' and str(row.Name) in {'getDecks','getDeckBonus','getProtectCharacters','getProtectEquips','getCharacterStorageInfo','httpCall','clear'} or
                owner=='RpcQueue' and str(row.Name)=='dropAllRequests' or owner=='AssetCache' and str(row.Name) in {'getCache','load'})]
        probe = folder/'jit.exe'
        run([csc, '/nologo', '/platform:x86', '/out:'+str(probe), Path(__file__).with_name('verify_perf_tier3_mono.cs')])
        generic_owner = next(owner for _,owner,row in model.iter_method_rows()
            if owner.startswith('AsyncLoadAsset`1/<load>') and str(row.Name)=='<>m__A')
        generic_name = generic_owner.replace('/', '+')+'[[UnityEngine.GameObject, UnityEngine]]'
        jit = run([probe, mono, folder, extracted, *tokens, 'type:'+generic_name])
        wave4 = verify_mono(extracted, folder, mono, csc)
        manifest = dict(schema=1, **proof, compile=compile_log, patch=patch_log, methods=methods, helper_source=digest(helper_source), deterministic_recompile=True,
            structural=structural, mono_jit=jit, jit_methods=len(tokens), wave4_mono_jit=wave4, item52_methods=item52_methods,
            engine_playtest='pending after cross-model review/owner merge; runtime directories and services untouched')
        output.mkdir(parents=True)
        (output/'app.original.unity3d').write_bytes(source)
        (output/'app.unity3d').write_bytes(candidate)
        (output/'Assembly-CSharp.patched.dll').write_bytes(extracted.read_bytes())
        (output/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return manifest


def build(app: Path, cecil: Path, references: Path, csc: Path, mono: Path, output: Path, item52_output: Path | None = None) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    if digest(source)['sha256'] != BASE:
        raise ValueError('require approved a02baa2d Wave4 baseline, not an old unpatched app')
    output.mkdir(parents=True)
    if item52_output is None:
        item52 = build52(app, BASE, cecil, references, csc, mono, output/'item52')
    else:
        verify52(item52_output, BASE)
        if (item52_output/'app.original.unity3d').read_bytes() != source: raise ValueError('cached Item52 input mismatch')
        shutil.copytree(item52_output, output/'item52')
        item52 = json.loads((output/'item52/manifest.json').read_text(encoding='utf-8'))
    perf = tier(output/'item52/app.unity3d', cecil, references, csc, mono, output/'tier3')
    runtime_fixture = check_runtime(references, csc, mono)
    proof = compare(source, (output/'tier3/app.unity3d').read_bytes())
    manifest = dict(schema=1, **proof,
        layers=[dict(name='Wave4 approved baseline (already present in a02baa2d)', sha256=BASE,
                     helpers=['oniDispatchRecoverable25','oniMissionOverflow25'], mono_jit=perf['wave4_mono_jit']),
                dict(name='Item52', source=item52['source'], candidate=item52['candidate'], preservation=item52['preservation'], jit_methods=item52['jit_methods'], methods=perf['item52_methods']),
                dict(name='Tier3', source=perf['source'], candidate=perf['candidate'], changes=perf['methods']['changes'],
                     preserved_methods=perf['methods']['preserved_methods'], shape_checked_methods=perf['methods']['shape_checked_methods'],
                     shape_mutation_rejections=perf['methods']['shape_mutation_rejections'], added_state_bridge=perf['methods']['added_state_bridge'],
                     wave4_preserved=True, item52_preserved=True)],
        zero_conflicts=True, preserved_non_assembly_entries=len(proof['preserved_entries']), deterministic_recompile=perf['deterministic_recompile'],
        original_mono_runtime_fixture=runtime_fixture,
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
    b.add_argument('--item52-output', type=Path, help='reuse a verified existing Item52 layer without repeating its JIT/IL checks')
    v = commands.add_parser('verify'); v.add_argument('--output', type=Path, required=True)
    r = commands.add_parser('rollback'); r.add_argument('--output', type=Path, required=True); r.add_argument('--restored', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'build':
        result = build(args.app, args.cecil, args.references, args.csc, args.mono, args.output, args.item52_output)
    else:
        result = verify(args.output)
        if args.command == 'rollback':
            restored = offline_output(args.restored)
            with restored.open('xb') as stream: stream.write((args.output/'app.original.unity3d').read_bytes())
            result = dict(byte_identical=True, restored=digest(restored.read_bytes()))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__': main()
