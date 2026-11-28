"""Deterministic, OFFLINE Qt4 geometry/DPI patch. Never install or launch a client."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import xml.etree.ElementTree as ET

ORIGINAL_SHA256 = 'dfa87c6b89ee78048e8c498069e2af61a2686be628ba6ef00a7a64a2b39cb744'
MODES = {'borderless1080': (1920, 1080), 'window900': (1600, 900), 'legacy720': (1280, 720)}

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def pe_layout(data: bytes) -> dict:
    if data[:2] != b'MZ': raise ValueError('not a PE')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe+4] != b'PE\0\0': raise ValueError('bad PE signature')
    machine, count = struct.unpack_from('<HH', data, pe+4)
    optsize = struct.unpack_from('<H', data, pe+20)[0]
    opt = pe+24
    if machine != 0x14c or struct.unpack_from('<H', data, opt)[0] != 0x10b: raise ValueError('expected x86 PE32')
    table = opt+optsize
    sections = []
    for i in range(count):
        offset = table+i*40
        vs, va, rawsize, raw = struct.unpack_from('<IIII', data, offset+8)
        if raw+rawsize > len(data): raise ValueError('truncated PE section')
        sections.append(dict(offset=offset, name=data[offset:offset+8], vs=vs, va=va, size=rawsize, raw=raw))
    return dict(pe=pe, opt=opt, table=table, sections=sections)

def rva_offset(layout: dict, rva: int) -> int:
    for s in layout['sections']:
        if s['va'] <= rva < s['va'] + s['size']: return s['raw'] + rva-s['va']
    raise ValueError('unmapped RVA')

def manifest_entry(data: bytes, layout: dict) -> int:
    rva = struct.unpack_from('<I', data, layout['opt']+96+16)[0]
    root = rva_offset(layout, rva)
    def entries(offset):
        named, ids = struct.unpack_from('<HH', data, offset+12)
        return [struct.unpack_from('<II', data, offset+16+i*8) for i in range(named+ids)]
    kind = next(value for name,value in entries(root) if name == 24)
    name = next(value for name,value in entries(root+(kind & 0x7fffffff)) if name == 1)
    languages = entries(root+(name & 0x7fffffff))
    if len(languages) != 1 or languages[0][1] & 0x80000000: raise ValueError('unexpected manifest languages')
    return root+languages[0][1]

def manifest(data: bytes) -> bytes:
    layout = pe_layout(data); entry = manifest_entry(data, layout)
    rva, size = struct.unpack_from('<II', data, entry)
    offset = rva_offset(layout, rva)
    return data[offset:offset+size]

def checksum(data: bytes) -> int:
    offset = pe_layout(data)['opt']+64
    work = bytearray(data); work[offset:offset+4] = b'\0'*4
    if len(work)%2: work.append(0)
    total = 0
    for (word,) in struct.iter_unpack('<H',work):
        total += word; total = (total & 65535) + (total >> 16)
    return ((total & 65535)+(total >> 16))+len(data)

def patch(data: bytes, mode: str) -> tuple[bytes, dict]:
    if sha(data) != ORIGINAL_SHA256: raise ValueError('unknown original Qt executable SHA256')
    width, height = MODES[mode]
    out = bytearray(data); changes=[]
    def edit(offset, before, after):
        if data[offset:offset+len(before)] != before or len(before) != len(after): raise ValueError('instruction mismatch at %x' % offset)
        out[offset:offset+len(after)] = after
        changes.append(dict(offset=hex(offset), before=before.hex(), after=after.hex()))
    def imm(offset, old, new): edit(offset, struct.pack('<i',old), struct.pack('<i',new))
    imm(0x1ae0,1280,width); imm(0x1aee,762,height)
    # Work-area height excludes the taskbar; force the known game branch so
    # borderless1080 does not silently fall back to 960x563 on a 1080p desktop.
    edit(0x1ae7,bytes.fromhex('0f8cd1000000'),b'\x90'*6)
    edit(0x1af5,bytes.fromhex('0f8cc3000000'),b'\x90'*6)
    x,y=(0,0) if mode=='borderless1080' else (30,55)
    for offset,old,new in [(0x1b38,30,x),(0x1b40,55,y),(0x1b48,1309,x+width-1),(0x1b50,816,y+height-1),
        (0x1b62,3000,width),(0x1b6a,760,height),(0x1b7c,-7,0),(0x1b8c,1289,width-1),(0x1b94,761,height-1),(0x1ba6,1280,width)]:
        imm(offset,old,new)
    layout=pe_layout(data); opt=layout['opt']; sections=layout['sections']
    # Keep the original dependencies/privilege manifest, add modern DPI flags.
    old=manifest(data).decode('utf-8')
    dpi='''<application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
<dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
<dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2,PerMonitor</dpiAwareness>
</windowsSettings></application>'''
    payload=old.replace('</assembly>',dpi+'</assembly>').encode('utf-8')
    alignment,filealign=struct.unpack_from('<II',data,opt+32)
    align=lambda n,a:(n+a-1)//a*a
    va=align(max(s['va']+max(s['vs'],s['size']) for s in sections),alignment)
    raw=align(len(data),filealign); size=align(len(payload),filealign)
    header=layout['table']+40*len(sections)
    if header+40 > min(s['raw'] for s in sections): raise ValueError('no section header room')
    out[header:header+40]=struct.pack('<8sIIIIIIHHI',b'.oni52\0\0',len(payload),va,size,raw,0,0,0,0,0x40000040)
    struct.pack_into('<H',out,layout['pe']+6,len(sections)+1)
    struct.pack_into('<I',out,opt+56,align(va+len(payload),alignment))
    struct.pack_into('<I',out,opt+8,struct.unpack_from('<I',data,opt+8)[0]+size)
    struct.pack_into('<II',out,manifest_entry(data,layout),va,len(payload))
    out.extend(b'\0'*(raw-len(out))); out.extend(payload);out.extend(b'\0'*(size-len(payload)))
    struct.pack_into('<I',out,opt+64,checksum(out))
    result=bytes(out); verify(result,mode)
    return result,dict(mode=mode,width=width,height=height,source_sha256=sha(data),sha256=sha(result),changes=changes,checksum=checksum(result),dpi='PerMonitorV2,PerMonitor',original_dependencies_preserved=True)

def verify(data: bytes, mode: str) -> None:
    layout=pe_layout(data); opt=layout['opt']; width,height=MODES[mode]
    if struct.unpack_from('<I',data,opt+64)[0] != checksum(data): raise ValueError('PE checksum mismatch')
    if struct.unpack_from('<I',data,0x1ae0)[0]!=width or struct.unpack_from('<I',data,0x1aee)[0]!=height: raise ValueError('wrong mode')
    if struct.unpack_from('<i',data,0x1b7c)[0]!=0: raise ValueError('left crop remains')
    tree=ET.fromstring(manifest(data))
    values={node.tag.rsplit('}',1)[-1]:node.text for node in tree.iter()}
    if values.get('dpiAware')!='true/pm' or values.get('dpiAwareness')!='PerMonitorV2,PerMonitor': raise ValueError('DPI manifest missing')

def offline(path: Path) -> Path:
    path=path.resolve()
    if any(p.lower() in {'onisoul-local','oni-soul'} for p in path.parts) or path.exists(): raise ValueError('choose a new OFFLINE output')
    return path

def build(source: Path, output: Path, csc: Path) -> dict:
    output=offline(output); data=source.read_bytes()
    if sha(data)!=ORIGINAL_SHA256: raise ValueError('unknown original Qt executable SHA256')
    output.mkdir(parents=True)
    (output/'original.exe').write_bytes(data)
    proof={}
    for mode in MODES:
        binary,proof[mode]=patch(data,mode); (output/(mode+'.exe')).write_bytes(binary)
    command=[str(csc),'/nologo','/optimize+','/target:winexe','/out:'+str(output/'OniSoulWindow.exe'),str(Path(__file__).with_name('pc_window_launcher.cs'))]
    result=subprocess.run(command,capture_output=True,text=True,errors='replace')
    if result.returncode: raise ValueError(result.stdout+result.stderr)
    proof['launcher_sha256']=sha((output/'OniSoulWindow.exe').read_bytes())
    (output/'manifest.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
    if source.read_bytes()!=data: raise ValueError('source changed during offline build')
    return proof

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--csc',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(build(args.source,args.output,args.csc),indent=2))
if __name__=='__main__': main()
