import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.local_client_evidence import ClientEvidence, Reply, lottery_evidence, withdrawal_evidence


def capture(api, body, status=200):
    return (json.dumps({"api": api, "status": status, "resp_body": json.dumps(body),
                        "req_body": '{"token":"<redacted>"}'}) + "\n").encode()


class ClientEvidenceTest(unittest.TestCase):
    def test_cursor_ignores_earlier_activity_and_keeps_partial_lines_across_polls(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "capture-20261123.jsonl"
            path.write_bytes(capture("common/getEventStatuses", {"succeeded": True}))
            evidence = ClientEvidence(path.parent)
            evidence.mark()
            self.assertEqual(evidence.read(), [])
            line = capture("politic/lottery/lot", {"succeeded": True, "id": "new"})
            with path.open("ab") as stream:
                stream.write(line[:30])
            self.assertEqual(evidence.read(), [])
            with path.open("ab") as stream:
                stream.write(line[30:])
            self.assertEqual(evidence.read(), [Reply("politic/lottery/lot", 200, {"succeeded": True, "id": "new"})])
            self.assertEqual(evidence.read(), [])
            (path.parent / "capture-20261124.jsonl").write_bytes(capture("turfWar/entryWar", {"succeeded": True}))
            self.assertEqual([reply.api for reply in evidence.read()], ["turfWar/entryWar"])

    def test_lottery_requires_the_saved_settlement_id(self):
        api = "politic/lottery/lot"
        proof = [Reply(api, 200, {"succeeded": True, "id": "mine"})]
        self.assertTrue(lottery_evidence(proof, {"response": {"id": "mine"}}))
        self.assertFalse(lottery_evidence(proof, {"response": {"id": "another"}}))
        self.assertFalse(lottery_evidence(proof, {}))

    def test_withdrawal_requires_an_activity_read_without_reentry(self):
        read = [Reply("common/getEventStatuses", 200, {"succeeded": True})]
        self.assertTrue(withdrawal_evidence(read))
        self.assertFalse(withdrawal_evidence([]))
        self.assertFalse(withdrawal_evidence([Reply("common/getEventStatuses", 502, {})]))
        self.assertFalse(withdrawal_evidence(read + [Reply("turfWar/entryWar", 200, {"team": "none"})]))
