"""Restore the native stamp-menu calls missing from the old empty local script."""
from __future__ import annotations

from tools.build_navigator_expiry_compat import build as build_script

ENTRY = "scr2_000012_01"


def build(template: bytes):
    calls = ["loadLayout", "setVisibleMessage", "politic_createLoginBounusMenu", "politic_stampLoginBounusMenu"]
    values = ['<string>talk_layout</string>', '<boolean>false</boolean>', '', '']
    body = ''.join(f'<call id="{name}" line="{i}" prefix="{ENTRY}">'
                   + (f'<value_list>{value}</value_list>' if value else '') + '</call>'
                   for i, (name, value) in enumerate(zip(calls, values), 1))
    body += (f'<call id="setVisibleMessage" line="5" prefix="{ENTRY}"><value_list><boolean>true</boolean></value_list></call>'
             f'<message id="local_stamp" line="6" prefix="{ENTRY}"/>'
             f'<call id="setVisibleMessage" line="7" prefix="{ENTRY}"><value_list><boolean>false</boolean></value_list></call>')
    return build_script(template, entry=ENTRY, xml=f'<?xml version="1.0" encoding="utf-8"?><root><{ENTRY}>{body}</{ENTRY}></root>',
                        messages={"local_stamp": {"JP": "今日签到奖励已入库。@"}})
