"""Render an OFFLINE layout fixture through Orca's background browser tab.

Uses real client styles and viewport.js, no plugin, game server or native GUI.
The returned rectangles verify DOM layout; Unity rendering remains untested.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import subprocess
from tools.build_pc_shell import offline

ROOT=Path(__file__).resolve().parents[1]

def fixture() -> str:
    client=ROOT/'assets/pc/web/client'
    html=(client/'app.html').read_text(encoding='utf-8')
    style=re.search(r'<style type="text/css">(.*?)</style>',html,re.S)[1]
    css=(client/'app.css').read_text()
    body=html[html.index('<body>'):html.index('</body>')]
    frames=re.findall(r'#(\w*_frame)\s*\{',css)
    body=body.replace('<div id="unityPlayer">',''.join('<iframe id="'+name+'" frameborder="0"></iframe>' for name in frames)+'<div id="unityPlayer">')
    # Keep the real installer branch and DOM, but stop image network/file reads.
    body=re.sub(r'\bsrc="[^"]+"','src=""',body)
    return '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Item52 offline box model</title><style>'+style+css+'</style></head>'+body+'<script>'+(client/'js/viewport.js').read_text()+'\noniViewport.fit();</script></body></html>'

def check(cli: Path, output: Path) -> dict:
    output=offline(output);output.mkdir(parents=True)
    path=output/'layout.html';path.write_text(fixture(),encoding='utf-8')
    def run(*args):
        result=subprocess.run([str(cli),*args,'--json'],capture_output=True,text=True,encoding='utf-8',errors='replace')
        if result.returncode:raise ValueError(result.stdout+result.stderr)
        data=json.loads(result.stdout)
        if not data.get('ok'):raise ValueError(data)
        return data['result']
    created=run('tab','create','--url',path.as_uri());page=created['browserPageId']
    rows=[]
    try:
        run('snapshot','--page',page)
        expression='''(function(){var p=document.getElementById('unityPlayer').getBoundingClientRect(),a=[],f=document.getElementsByTagName('iframe');for(var i=0;i<f.length;i++){var r=f[i].getBoundingClientRect();a.push({id:f[i].id,x:r.left,y:r.top,width:r.width,height:r.height});}return {width:innerWidth,height:innerHeight,player:{x:p.left,y:p.top,width:p.width,height:p.height},header:document.querySelector('p.header').getBoundingClientRect().height,frames:a};}())'''
        for width,height in ((1920,1080),(1600,900),(1280,720)):
            run('viewport','--page',page,'--width',str(width),'--height',str(height))
            response=run('eval','--page',page,'--expression',expression)
            result=json.loads(response['result']) if isinstance(response['result'],str) else response['result']
            validate(result,width,height)
            (output/('%sx%s.json'%(width,height))).write_text(json.dumps(result,indent=2))
            rows.append(result)
        report=dict(engine='Orca embedded Chromium; Qt4 compatibility additionally covered by ES3/CSS2 code and tests',viewports=rows)
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        return report
    finally:
        run('tab','close','--page',page)

def validate(result: dict, width: int, height: int) -> None:
    if result['player'] != dict(x=0,y=0,width=width,height=height) or result['header'] != 0:
        raise ValueError('player viewport/header layout mismatch')
    frames=result['frames']
    if len(frames) != 17 or len({frame['id'] for frame in frames}) != 17:
        raise ValueError('expected all sixteen fixed frames plus bbs overlay')
    for frame in frames:
        if frame['x']+frame['width']/2 != width/2 or frame['y']+frame['height']/2 != height/2:
            raise ValueError('frame not centered: '+frame['id'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--orca',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();print(json.dumps(check(args.orca,args.output),indent=2))
if __name__=='__main__':main()
