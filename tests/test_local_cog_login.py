from contextlib import contextmanager
from copy import deepcopy
import unittest
from unittest.mock import patch
from app import auth
from app.business.local_compat import local_cog_login as cog


class CogLoginTest(unittest.TestCase):
    def setUp(self):
        self.now=1000;self.service=cog.LocalCogLogin(clock=lambda:self.now)
        self.receipt={};self.sessions={"original":("local","account",99999)}
        self.session={"playerId":"local","accountKey":"account"}
        self.mapping="local";self.player={"entity":{"created":True,"playerId":"local"}}
        for mocked in (patch.object(cog,"transaction",self.transaction),patch.object(cog,"enabled",return_value=True)):
            mocked.start();self.addCleanup(mocked.stop)

    @contextmanager
    def transaction(self,pid):
        before=deepcopy((self.receipt,self.sessions));self.pid=pid
        try:
            if pid!="local" or not self.player["entity"]["created"]:raise ValueError("missing local role")
            yield self,self.receipt,self.player
        except BaseException:
            self.receipt,self.sessions=before;raise

    def execute(self,sql,args):
        self.result=None
        if sql.startswith("SELECT player_id FROM accounts"):
            self.result={"player_id":self.mapping} if args[0]=="account" else None
        elif sql.startswith("INSERT INTO sessions"):
            token,account,pid,_,_,expires=args;self.sessions[token]=(pid,account,expires)
        elif sql.startswith("SELECT player_id FROM sessions"):
            row=self.sessions.get(args[0]);self.result={"player_id":row[0]} if row and row[2]>args[1] else None
        elif sql.startswith("DELETE FROM sessions"):
            token,pid,account=args
            if self.sessions.get(token,(None,None))[:2]==(pid,account):self.sessions.pop(token)
        else:raise AssertionError(sql)

    def fetchone(self):return self.result
    def ticket(self):return self.service.ticket({},self.session)

    def test_real_bound_session_receipt_and_retry_do_not_create_another_session(self):
        ticket=self.ticket();before=deepcopy(self.player)
        self.assertNotIn(ticket["password"],str(self.receipt))
        first=self.service.login(ticket,None);second=self.service.login(ticket,None)
        self.assertEqual(first["token"],second["token"])
        self.assertEqual(first["playerId"],"local")
        self.assertTrue(first["isCreatedPlayer"])
        self.assertEqual(len(self.sessions),2);self.assertEqual(self.player,before)

    def test_undo_revokes_only_new_session_and_rejects_retired_ticket(self):
        ticket=self.ticket();issued=self.service.login(ticket,None)
        self.service.restore("local")
        self.assertEqual(set(self.sessions),{"original"})
        self.assertFalse(self.service.login(ticket,None)["succeeded"])
        self.assertFalse(self.service.view("local")["active"])

    def test_mint_requires_bound_existing_authenticated_role(self):
        for session in (None,{}, {"playerId":"local"}):
            self.assertFalse(self.service.ticket({},session)["succeeded"])
        self.player["entity"]["created"]=False
        self.assertFalse(self.ticket()["succeeded"])
        self.assertEqual(len(self.sessions),1)

    def test_wrong_password_id_and_expiry_are_atomic(self):
        ticket=self.ticket();before=deepcopy((self.receipt,self.sessions))
        for bad in ({**ticket,"password":"x"*43},{**ticket,"loginId":"external-user"},{**ticket,"password":None}):
            self.assertFalse(self.service.login(bad,None)["succeeded"])
        self.now+=120;self.assertFalse(self.service.login(ticket,None)["succeeded"])
        self.assertEqual((self.receipt,self.sessions),before)

    def test_account_mapping_change_and_revoked_session_are_not_reissued(self):
        ticket=self.ticket();self.mapping="other"
        self.assertFalse(self.service.login(ticket,None)["succeeded"])
        self.mapping="local";issued=self.service.login(ticket,None);self.sessions.pop(issued["token"])
        self.assertFalse(self.service.login(ticket,None)["succeeded"])
        self.assertEqual(len(self.sessions),1)

    def test_local_only_preauth_exception_and_cloud_remains_closed(self):
        self.assertIsNone(auth.check(cog.API,None))
        with patch.object(cog,"enabled",return_value=False):
            self.assertIsNotNone(auth.check(cog.API,None))
            self.assertFalse(self.ticket()["succeeded"])
            self.assertFalse(self.service.login({},None)["succeeded"])
            with self.assertRaises(ValueError):self.service.restore("local")

    def test_active_ticket_cannot_be_overwritten_and_new_ticket_retires_old_secret(self):
        old=self.ticket();self.assertFalse(self.ticket()["succeeded"])
        self.service.restore("local");new=self.ticket()
        self.assertNotEqual(old["password"],new["password"])
        self.assertFalse(self.service.login(old,None)["succeeded"])
        self.assertTrue(self.service.login(new,None)["succeeded"])

    def test_public_view_never_exposes_ticket_password_hash_or_session_token(self):
        ticket=self.ticket();issued=self.service.login(ticket,None);view=self.service.view("local")
        self.assertFalse({"issuedToken","passwordHash","account"}&view.keys())
        self.assertNotIn(issued["token"],str(view));self.assertNotIn(ticket["password"],str(view))
