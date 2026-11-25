"""Create a minimal PC friend-visit script pack; original dialogue is absent.

Only resumes the native friend-map FSM. Does not grant rewards, call APIs or
replace game logic. Uses the verified startup TextAsset template and checks the
serialized payloads again before creating an output file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from tools import build_navigator_expiry_compat as template_builder

NAME = "scr2_000005_01"
XML = ('<?xml version="1.0" encoding="utf-8"?><root><scr2_000005_01>'
       '<call id="loadLayout" line="1" prefix="scr2_000005_01">'
       '<value_list><string>talk_layout</string></value_list></call>'
       '<call id="setVisibleMessage" line="2" prefix="scr2_000005_01">'
       '<value_list><boolean>false</boolean></value_list></call>'
       '</scr2_000005_01></root>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--template-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--entry", choices=(NAME, "scr2_000006_01"), default=NAME)
    args = parser.parse_args()
    source = args.template.read_bytes()
    if hashlib.sha256(source).hexdigest() != args.template_sha256:
        raise ValueError("PC script template checksum differs")
    result = template_builder.build(source, entry=args.entry, xml=XML.replace(NAME, args.entry))
    with args.out.open("xb") as stream:
        stream.write(result)
    proof = {"logical": args.entry.rsplit("_", 1)[0], "entry": args.entry,
             "template_sha256": args.template_sha256,
             "sha256": hashlib.sha256(result).hexdigest(),
             "restored_original": False, "compatibility": "resume_native_friend_map_without_dialogue"}
    args.out.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
