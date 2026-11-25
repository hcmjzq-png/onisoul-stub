"""Build a minimal local rental-expiry notice, using an installed PC script pack."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_legacy_media import pack_pc, repack_serialized
from tools.repair_unityweb_lzma import layout

OLD = "scr2_000001_01"
NAME = "scr2_000015_01"
MESSAGE = "租用军师已到期，已切回先前军师。@"


def script():
    root = ET.Element("root")
    entry = ET.SubElement(root, NAME)

    def call(name, kind=None, value=None):
        node = ET.SubElement(entry, "call", id=name)
        if kind:
            ET.SubElement(ET.SubElement(node, "value_list"), kind).text = value

    call("loadLayout", "string", "talk_layout")
    call("setVisibleMessage", "boolean", "true")
    ET.SubElement(entry, "message", id="local_expired")
    call("setVisibleMessage", "boolean", "false")
    # Native FSM: answer 0 opens the missing original selector; 1 resumes town.
    call("politic_pushSelectAnswer", "integer", "1")
    for index, node in enumerate(entry, 1):
        for child in node.iter():
            child.set("line", str(index))
            child.set("prefix", NAME)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def build(template: bytes, *, entry: str = NAME, xml: str | None = None, messages: dict | None = None):
    import UnityPy

    objects = list(UnityPy.load(template).objects)
    texts = [o for o in objects if o.type.name == "TextAsset"]
    container, = [o for o in objects if o.type.name == "AssetBundle"]
    if len(objects) != 3 or {o.read().m_Name for o in texts} != {OLD, OLD + "_stringtable.json"}:
        raise ValueError("unexpected installed PC startup script template")
    payloads = {entry: script() if xml is None else xml, entry + "_stringtable.json": json.dumps(
        {"message": {"local_expired": {"JP": MESSAGE}} if messages is None else messages}, ensure_ascii=False)}
    changes = {}
    for obj in texts:
        tree = obj.read_typetree()
        name = tree["m_Name"].replace(OLD, entry)
        tree.update(m_Name=name, m_Script=payloads[name], m_PathName="")
        changes[obj.path_id] = obj.save_typetree(tree)
    tree = container.read_typetree()
    tree["m_Container"] = [(name.replace(OLD, entry), ref) for name, ref in tree["m_Container"]]
    changes[container.path_id] = container.save_typetree(tree)
    serialized = container.assets_file
    body = repack_serialized(serialized.reader.bytes, serialized, changes)
    offset, _, _ = layout(template)
    result = pack_pc(template[:offset], "CustomAssetBundle-" + hashlib.md5(body).hexdigest(), body)
    actual = {name: bytes(ptr.read().m_Script).decode("utf-8")
              for name, ptr in UnityPy.load(result).container.items()}
    if actual != payloads:
        raise ValueError("notice script readback failed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    blob = build(args.template.read_bytes())
    with args.out.open("xb") as stream:
        stream.write(blob)
    print("Compatibility notice SHA-256 " + hashlib.sha256(blob).hexdigest())


if __name__ == "__main__":
    main()
