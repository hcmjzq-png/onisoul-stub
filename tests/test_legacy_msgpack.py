import io
import json
from types import SimpleNamespace
import unittest

from app.protocol.legacy_msgpack import NativeMsgpackResponse, pack, unpack
from app.transport.http_server import _json_response
from tools.proxy80 import capture_body


class LegacyMsgpackTests(unittest.TestCase):
    def test_legacy_pc_prefixes_and_roundtrip(self):
        body = {"succeeded": True, "amount": 3, "name": "武将" * 30,
                "many": list(range(100)), "empty": None, "no": False}
        self.assertEqual(pack(3), b"\xcb\x40\x08\x00\x00\x00\x00\x00\x00")
        self.assertEqual(pack("x" * 32)[:3], b"\xda\x00\x20")
        self.assertEqual(unpack(pack(body)), body)
        for raw in (b"\xda\xff\xff", b"\xdd\xff\xff\xff\xff", b"\xcb", b"\xc1", pack({}) + b"x"):
            with self.assertRaises(ValueError):
                unpack(raw)

    def test_only_opted_in_native_responses_switch_wire_format(self):
        body = NativeMsgpackResponse({"prizes": {"0": {"item": 1}, "1": {"other": 3}},
                                      "characters": {"0": {"baseId": "card"}}, "id": "draw"})
        for content, response, native in (("application/x-www-form-urlencoded", body, True),
                                          ("application/json", body, False),
                                          ("application/x-www-form-urlencoded", dict(body), False)):
            headers = {}
            handler = SimpleNamespace(headers={"Content-Type": content}, wfile=io.BytesIO(),
                send_response=lambda status: self.assertEqual(status, 200),
                send_header=headers.__setitem__, end_headers=lambda: None)
            _json_response(handler, 200, response)
            raw = handler.wfile.getvalue()
            self.assertEqual(int(headers["Content-Length"]), len(raw))
            self.assertIn("no-store", headers["Cache-Control"])
            if native:
                self.assertEqual(headers["Content-Type"], "application/msgpack")
                self.assertEqual(unpack(raw)["characters"], [{"baseId": "card"}])
            else:
                self.assertEqual(json.loads(raw), body)

    def test_gateway_capture_redacts_binary_response_and_never_dumps_invalid_bytes(self):
        value = {"token": "secret", "rows": [{"password": "hidden", "amount": 1}]}
        captured = capture_body(pack(value), "application/msgpack")
        self.assertNotIn("secret", captured); self.assertNotIn("hidden", captured)
        self.assertEqual(json.loads(captured)["rows"][0]["amount"], 1)
        self.assertEqual(capture_body(b"secret", "application/msgpack"), "<unparsed response>")
