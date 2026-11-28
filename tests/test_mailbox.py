"""Mailbox contracts with independent, atomic player/shared rows and native envelopes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from app import state
from app.business.gameplay import GameplayService
from app.business.mailbox import INDEX, MESSAGE, OP_PREFIX, Mailbox
from app.business.periodic import API as PERIODIC, register as register_periodic
from app.business.registry import Registry
from app.state.transactions import _keys
from app.state.player import player_ids_by_name
from app.transport.static import StaticFiles


ACCOUNTS = {"alpha": "甲方", "beta": "乙方", "gamma": "旁观者"}


class MailboxTests(unittest.TestCase):
    def setUp(self):
        self.players = {pid: {"entity": {"playerId": pid, "username": name, "created": True},
                              "socialInbox": {"version": 1, "pending": {"old": {"createdTime": 100,
                                              "rewards": {"item11_0000101": 1}}}, "resolved": {}}}
                        for pid, name in ACCOUNTS.items()}
        self.initial_players = deepcopy(self.players)
        self.records = {}
        self.now = 359
        self.lock = threading.RLock()
        self.fail_next = self.lose_ack = False
        self.sequence = 0
        game = GameplayService()
        self.mailbox = Mailbox(game, clock=lambda: self.now, lookup=self.lookup)
        self.registry = Registry()
        self.mailbox.register(self.registry)
        register_periodic(self.registry, mail_provider=self.mailbox.notifications,
                          notification_provider=lambda session: {"inboxParcel": 1.0} if session else {})
        self.enterContext(patch.object(state, "atomic", self.atomic))
        self.enterContext(patch.object(state, "snapshot", self.snapshot))

    def lookup(self, names):
        with self.lock:
            return {row["entity"]["username"]: pid for pid, row in self.players.items()
                    if row["entity"]["username"] in names}

    def unit(self, player_ids, shared_keys):
        pids, keys = _keys(player_ids, shared_keys)
        return state.UnitOfWork({pid: deepcopy(self.players[pid]) for pid in pids},
                                {key: deepcopy(self.records.get(key)) for key in keys})

    @contextmanager
    def snapshot(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            yield self.unit(player_ids, shared_keys)

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            unit = self.unit(player_ids, shared_keys)
            yield unit
            if self.fail_next:
                self.fail_next = False
                raise state.StateConflictError("injected transaction rollback")
            self.players.update(unit.players)
            self.records.update({key: row for key, row in unit.records.items() if row is not None})
            if self.lose_ack:
                self.lose_ack = False
                raise state.StateConflictError("committed but response was lost")

    def call(self, rpc, actor, **params):
        api = rpc if "/" in rpc else "mailbox/" + rpc
        return self.registry.dispatch(api, params, {"playerId": actor, "token": "new-session"} if actor else None)[1]

    def send(self, actor="alpha", *, to=None, op=None, subject="密信", body="消息"):
        names = ["乙方"] if to is None else list(to)
        if op != "legacy":
            self.sequence += 1
            names.append(OP_PREFIX + (op or f"{self.sequence:032x}"))
        return self.call("sendMails", actor, to=names, subject=subject, body=body)

    def headers(self, actor, status="inbox", start=0, end=-1):
        return self.call("getMailHeaders", actor, status=status, start=start, end=end)

    def only_id(self, actor, status="inbox"):
        reply = self.headers(actor, status)
        self.assertEqual(reply["totalCount"], 1)
        return next(iter(reply["mailHeaders"]))

    def test_send_read_unread_relogin_and_split_safe_delete(self):
        self.assertEqual(self.call(PERIODIC, "beta")["unreadMail"], 0)
        self.assertEqual(self.send(body="<b>原文</b>\n次行")["failed"], {})
        ident = self.only_id("alpha", "sent")
        self.assertEqual(self.only_id("beta", "unread"), ident)
        self.assertEqual(self.call(PERIODIC, "beta")["unreadMail"], 1)
        sent = self.call("getMailBody", "alpha", status="sent", mailId=ident)
        self.assertEqual(sent["body"], "<b>原文</b>\n次行")
        self.assertEqual(self.headers("beta", "unread", 0, -1)["totalCount"], 1)
        for _ in range(2):
            self.assertTrue(self.call("deleteMails", "alpha", status="sent", mailIds=[ident])["succeeded"])
        self.assertEqual(self.headers("alpha", "sent")["totalCount"], 0)
        received = self.call("getMailBody", "beta", status="unread", mailId=ident)
        self.assertEqual(received["body"], sent["body"])
        self.assertIs(received["read"], True)
        stored = deepcopy(self.records)
        again = self.call("getMailBody", "beta", status="unread", mailId=ident)
        self.assertEqual(again["body"], sent["body"])
        self.assertEqual(self.records, stored)
        self.assertEqual(self.headers("beta", "unread")["totalCount"], 0)
        self.assertEqual(self.only_id("beta", "read"), ident)
        self.assertEqual(self.call(PERIODIC, "beta")["unreadMail"], 0)
        self.assertEqual(self.call(PERIODIC, "beta")["inboxParcel"], 1)
        self.assertEqual(self.players, self.initial_players)

    def test_scoped_read_and_all_or_nothing_delete(self):
        self.send(to=["乙方"])
        other = self.only_id("beta")
        self.send("beta", to=["甲方"])
        own = self.only_id("alpha")
        before = deepcopy(self.records)
        for actor, box, ident in (("alpha", "inbox", other), ("gamma", "inbox", own),
                                  ("beta", "sent", other), (None, "inbox", own)):
            with self.subTest(actor=actor, box=box):
                self.assertFalse(self.call("getMailBody", actor, status=box, mailId=ident)["succeeded"])
                self.assertFalse(self.call("deleteMails", actor, status=box, mailIds=[ident])["succeeded"])
        self.assertFalse(self.call("deleteMails", "alpha", status="inbox", mailIds=[own, other])["succeeded"])
        self.assertEqual(self.records, before)
        self.assertTrue(self.call("deleteMails", "alpha", status="inbox", mailIds=[own, own])["succeeded"])
        self.assertFalse(self.call("getMailBody", "alpha", status="inbox", mailId=own)["succeeded"])
        self.assertTrue(self.call("getMailBody", "beta", status="sent", mailId=own)["succeeded"])

    def test_partial_success_deduplicates_and_revalidates_current_names(self):
        reply = self.send(to=[" 乙方 ", "乙方", "不存在", "旁观者"])
        self.assertEqual(reply["failed"], {"不存在": "找不到该角色"})
        ident = self.only_id("alpha", "sent")
        self.assertEqual(self.only_id("beta"), ident)
        self.assertEqual(self.only_id("gamma"), ident)
        self.assertEqual(self.headers("beta")["mailHeaders"][ident]["to"], ["乙方"])
        self.assertEqual(self.headers("alpha", "sent")["mailHeaders"][ident]["to"], ["乙方", "旁观者"])
        self.players["beta"]["entity"]["username"] = "改名后"
        self.mailbox.lookup = lambda names: {"乙方": "beta"}
        reply = self.send(to=["乙方"])
        self.assertEqual(reply["failed"], {"乙方": "找不到该角色"})
        self.assertEqual(self.only_id("beta"), ident)

    def test_same_intent_exactly_once_under_contention_ack_loss_and_late_replay(self):
        op = "a" * 32
        self.lose_ack = True
        self.assertFalse(self.send(op=op)["succeeded"])
        self.now += 1000
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.send(op=op), range(24)))
        self.assertTrue(all(reply["succeeded"] and reply["failed"] == {} for reply in results))
        self.assertEqual(self.headers("beta", "unread")["totalCount"], 1)
        self.assertEqual(len([key for key in self.records if key[0] == MESSAGE]), 1)
        self.assertFalse(self.send(op=op, body="不同意思")["succeeded"])
        self.assertTrue(self.send(op="b" * 32)["succeeded"])
        self.assertEqual(self.headers("beta", "unread")["totalCount"], 2)

    def test_atomic_failure_and_concurrent_reverse_sends(self):
        self.fail_next = True
        self.assertFalse(self.send(to=["乙方", "旁观者"], op="a" * 32)["succeeded"])
        self.assertEqual(self.records, {})
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.send("alpha" if i % 2 == 0 else "beta",
                to=["乙方", "旁观者"] if i % 2 == 0 else ["甲方"], op=f"{i + 1:032x}"), range(8)))
        self.assertTrue(all(reply["failed"] == {} for reply in results))
        for actor in ("alpha", "beta", "gamma"):
            self.assertEqual(self.headers(actor, "unread")["totalCount"], 4)
        self.assertEqual(self.players, self.initial_players)

    def test_stable_paging_rate_and_legacy_dedup(self):
        self.assertTrue(self.send(op="legacy")["succeeded"])
        self.now += 2  # Across a time bucket, still in the legacy retry window.
        self.assertTrue(self.send(op="legacy")["succeeded"])
        self.assertEqual(self.headers("beta")["totalCount"], 1)
        self.now += 120
        for i in range(5):
            self.assertEqual(self.send(op=f"{i:032x}")["failed"], {})
        self.assertEqual(self.send()["failed"], {"乙方": "发送过快，请稍后重试"})
        result = self.headers("beta", "unread", 0, 4)
        self.assertEqual(result["totalCount"], 6)
        self.assertEqual(list(result["mailHeaders"]), sorted(result["mailHeaders"], reverse=True))
        self.assertEqual(len(self.headers("beta", "unread", 5, 5)["mailHeaders"]), 1)
        self.assertEqual(self.headers("beta", "unread", 6, -1)["mailHeaders"], {})
        self.assertFalse(self.headers("beta", "unread", 0, 100)["succeeded"])
        self.assertFalse(self.headers("beta", "wrong")["succeeded"])

    def test_text_and_batch_validation_create_no_records(self):
        for params in ({"to": []}, {"to": [str(i) for i in range(9)]}, {"subject": "x" * 81},
                       {"body": "x" * 2001}, {"body": "\ud800"}, {"to": ["乙方", OP_PREFIX + "broken"]}):
            payload = {"to": ["乙方"], "subject": "主题", "body": "正文", **params}
            self.assertFalse(self.call("sendMails", "alpha", **payload)["succeeded"], params)
        self.assertFalse(self.call("sendMails", None, to=["乙方"], subject="主题", body="正文")["succeeded"])
        self.assertEqual(self.records, {})


class MailboxStaticTests(unittest.TestCase):
    def test_both_original_paths_share_the_page_and_serve_its_assets(self):
        web = Path(__file__).resolve().parents[1] / "assets/pc/web"
        static = StaticFiles(web_dir=web)
        mailbox = static.resolve("/client/mailbox/mailbox.html?revision=30662010")
        self.assertEqual(static.resolve("/client/mail/mail.html").path, mailbox.path)
        self.assertIn("秘书箱", mailbox.path.read_text(encoding="utf-8"))
        for filename in ("mailbox.js", "mailbox.css"):
            self.assertIsNotNone(static.resolve("/client/mailbox/" + filename))

    def test_exact_names_query_uses_binary_unique_index_parameters(self):
        with patch("app.db.connection") as connection:
            cursor = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [{"username_key": "乙方".encode(), "player_id": "beta"}]
            self.assertEqual(player_ids_by_name(("乙方", "乙方2")), {"乙方": "beta"})
            query, values = cursor.execute.call_args.args
            self.assertIn("username_key IN (%s, %s)", query)
            self.assertEqual(values, ("乙方".encode(), "乙方2".encode()))
