"""Endpoint response-shape regression tests."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app import auth
from app.business import contract, placeholders, response_shapes
from app.business.registry import Registry
from app.business.admin_debug_services import DISABLED_ENDPOINTS
from app.main import build_registry


class ResponseShapeTest(unittest.TestCase):
    def test_unimplemented_building_confluence_is_explicit_failure(self):
        status, body = Registry().register_contract_defaults().dispatch(
            "politic/building/conflateBuilding", {}, None
        )
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("no stub response", body["errorReason"])

    def test_shape_rules_are_known_disjoint_endpoints(self):
        unknown = sorted(set(response_shapes.BARE_MAP_ENDPOINTS) - set(contract.endpoints()))
        self.assertEqual(unknown, [])
        unknown_scalar = sorted(
            set(response_shapes.SCALAR_ROOT_EVIDENCE) - set(contract.endpoints())
        )
        self.assertEqual(unknown_scalar, [])
        self.assertFalse(
            response_shapes.BARE_MAP_ENDPOINTS
            & set(response_shapes.SCALAR_ROOT_EVIDENCE)
        )
        for evidence in {
            **response_shapes.BARE_MAP_EVIDENCE,
            **response_shapes.SCALAR_ROOT_EVIDENCE,
        }.values():
            self.assertIn(":", evidence)

    def test_bare_map_placeholder_has_no_envelope(self):
        registry = Registry().register_contract_defaults()
        for api in response_shapes.BARE_MAP_ENDPOINTS:
            with self.subTest(api=api):
                status, body = registry.dispatch(api, {}, None)
                self.assertEqual(status, 200)
                if api in placeholders.BLOCKED_WRITES:
                    self.assertIs(body["succeeded"], False)
                    self.assertIn("no stub response", body["errorReason"])
                    continue
                if api in DISABLED_ENDPOINTS:
                    self.assertIs(body["succeeded"], False)
                    self.assertIn("disabled", body["errorReason"])
                    self.assertEqual(placeholders.make_handler(api)({}, None), {})
                    continue
                self.assertEqual(body, {})

    def test_character_collection_is_an_authenticated_bare_map(self):
        api = "politic/mypage/getCharacterCollection"
        session = {"player_id": "test-player"}
        self.assertEqual(build_registry().dispatch(api, {}, session), (200, {}))
        self.assertEqual(response_shapes.success(api, {"12301": 2}), {"12301": 2})
        with patch.dict("os.environ", {"AUTH_MODE": "strict"}):
            self.assertEqual(auth.check(api, None), {"errorReason": "authentication required"})
            self.assertIsNone(auth.check(api, session, has_token=True))

    def test_scalar_root_endpoints_keep_typed_contract_keys(self):
        registry = Registry().register_contract_defaults()
        for api in response_shapes.SCALAR_ROOT_EVIDENCE:
            with self.subTest(api=api):
                status, body = registry.dispatch(api, {}, None)
                self.assertEqual(status, 200)
                self.assertIs(body["succeeded"], True)
                self.assertIsInstance(body["now"], float)
                fields = {
                    field["key"]: field["type"]
                    for field in contract.response(api)
                    if field["type"] and field["key"] not in {"succeeded", "now"}
                }
                self.assertTrue(fields)
                for key in fields:
                    ok, _ = contract.lookup(body, key)
                    self.assertTrue(ok, key)

    def test_every_envelope_endpoint_keeps_envelope_and_typed_keys(self):
        registry = Registry().register_contract_defaults()
        for api in contract.endpoints():
            if response_shapes.shape_for(api) is not response_shapes.ResponseShape.ENVELOPE:
                continue
            with self.subTest(api=api):
                status, body = registry.dispatch(api, {}, None)
                self.assertEqual(status, 200)
                self.assertIs(body["succeeded"],
                              api not in placeholders.BLOCKED_WRITES and api not in DISABLED_ENDPOINTS)
                self.assertIsInstance(body["now"], float)
                if api in DISABLED_ENDPOINTS:
                    self.assertIn("errorReason", body)
                    self.assertNotIn("enable", body)
                    continue  # Denials contain no fabricated privileged result.
                if api in placeholders.RECOVERABLE_WRITES:
                    self.assertIn("errorReason", body)  # no authenticated session
                    continue  # Refusals must not publish fabricated success data.
                for field in contract.response(api):
                    key, typ = field["key"], field["type"]
                    if (
                        not typ
                        or key in {"succeeded", "now"}
                        or "<" in key
                        or ">" in key
                    ):
                        continue
                    ok, _ = contract.lookup(body, key)
                    self.assertTrue(ok, key)

    def test_envelope_placeholder_keeps_timestamp_and_success(self):
        registry = Registry().register_contract_defaults()
        status, body = registry.dispatch("common/getServerTime", {}, None)
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], True)
        self.assertIsInstance(body["now"], float)

    def test_registry_does_not_rewrap_handler_response(self):
        registry = Registry()
        registry.register("test/raw", lambda params, session: {"id": {"value": 1}})
        status, body = registry.dispatch("test/raw", {}, None)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"id": {"value": 1}})


if __name__ == "__main__":
    unittest.main()
