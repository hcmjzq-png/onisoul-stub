"""Extract raid web art from the operator's existing TGA collection.

Source fingerprints and crop boxes make this reconstructed skin reproducible.
No original art is committed. Item URLs follow ItemsTableAccessor's CRC32.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import zlib

SOURCES = {
    'mypageRanking.tga': '3c2f472fbe11d41c0fa3bdd3b4a846d019d48f77a58535c4474160036ab94c73',
    'raidBoss.tga': '25c7630ce2ca5c3ce4cb2c1628874058a39c65d937f31a9159b8b5e910d47605',
    'RewardMenu.tga': 'bd43af40321fc46e2dc8f8879eed87b001283a0db8513723e507fae32dfe5189',
}
CROPS = {
    'panel.png': ('mypageRanking.tga', (0, 506, 1188, 1024)),
    'button.png': ('mypageRanking.tga', (1620, 724, 1823, 749)),
    'raid-banner.png': ('raidBoss.tga', (190, 530, 431, 612)),
    'item-frame.png': ('RewardMenu.tga', (0, 136, 134, 256)),
}

def icon_path(name: str) -> Path:
    def crc(value):
        return format(zlib.crc32(value.encode('utf8')) & 0xffffffff, '08x')
    return Path('assets/item') / crc(name) / (crc(name + '_01') + '.png')

def build(art: Path, tables: Path, output: Path) -> dict:
    from PIL import Image
    paths = {p.name: p for p in art.rglob('*.tga')}
    images = {}
    for name, expected in SOURCES.items():
        p = paths[name]
        if hashlib.sha256(p.read_bytes()).hexdigest() != expected:
            raise ValueError('unexpected source art: ' + name)
        images[name] = Image.open(p).convert('RGBA')
    target = output / 'raid/img'
    target.mkdir(parents=True, exist_ok=True)
    proof = {'sources': SOURCES, 'crops': {}, 'icons': [], 'compatIcons': []}
    for name, (source, box) in CROPS.items():
        images[source].crop(box).save(target / name)
        proof['crops'][name] = {'source': source, 'box': box}
    definitions = {}
    for n in range(1, 17):
        p = tables / f'item{n:02}.json'
        if p.is_file():
            definitions.update(next(iter(json.loads(p.read_text(encoding='utf-8-sig')).values())))
    rewards = json.loads((tables / 'reward06_trophy.json').read_text(encoding='utf-8-sig'))['reward06_trophy']
    trophy = json.loads((tables / 'raidBoss_trophy.json').read_text(encoding='utf-8-sig'))['raidBoss_trophy']
    wanted = set()
    for row in trophy.values():
        if row.get('category') == 'raidBossPoint':
            wanted.update(value for key, value in rewards[row['clearReward']].items()
                          if key.startswith('itemId') and isinstance(value, str))
    countries = json.loads((tables / 'reward99_country.json').read_text(encoding='utf-8-sig'))['reward99_country']
    for code in tuple(wanted):
        if code.startswith('country_') and code.endswith('_self'):
            wanted.update(value for value in countries.get(code[:-5], {}).values()
                          if isinstance(value, str) and value.startswith('item'))
    for code in sorted(wanted):
        name = definitions.get(code, {}).get('iconName', '')
        if not name or name == 'none':
            continue
        source = paths.get(name + '_01.tga')
        relative = icon_path(name)
        p = output / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        if source is None:
            Image.open(target / 'item-frame.png').save(p)
            proof['compatIcons'].append({'item': code, 'url': relative.as_posix()})
            continue
        Image.open(source).convert('RGBA').save(p)
        proof['icons'].append({'item': code, 'source': source.name, 'url': relative.as_posix(),
                               'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest()})
    (target.parent / 'art-manifest.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf8')
    return {'crops': len(CROPS), 'originalIcons': len(proof['icons']), 'compatIcons': len(proof['compatIcons'])}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('art', 'tables', 'output'):
        parser.add_argument('--' + arg, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.art, args.tables, args.output)))

if __name__ == '__main__':
    main()
