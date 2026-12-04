"""Local-only Cog wrapper adapter: existing authenticated role -> short ticket."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import re
import secrets
import time

from app import db, environment
from app.business import response_shapes
from app.sessions.sessions import SESSION_TTL

API = "debug/debugLoginCog"
TICKET = "debug/localCogTicket"
NAMESPACE = "local_cog_login_v1"


def enabled():
    return environment.identity().get("environment") == "local-test"


@contextmanager
def transaction(pid):
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT state_json FROM players WHERE player_id=%s FOR UPDATE", (pid,))
        row = cur.fetchone()
        if not row: raise ValueError("missing local player")
        player = json.loads(row["state_json"])
        if not player.get("entity", {}).get("created"): raise ValueError("existing local role required")
        cur.execute("INSERT INTO shared_records (namespace,record_key,state_json,revision,updated_at) "
                    "VALUES (%s,%s,NULL,0,%s) ON DUPLICATE KEY UPDATE revision=revision", (NAMESPACE,pid,time.time()))
        cur.execute("SELECT state_json,revision FROM shared_records WHERE namespace=%s AND record_key=%s FOR UPDATE", (NAMESPACE,pid))
        row=cur.fetchone(); receipt=json.loads(row["state_json"]) if row["state_json"] else {"_revision":row["revision"]}
        before=deepcopy(receipt)
        yield cur,receipt,player
        if receipt != before:
            receipt["_revision"] = row["revision"]+1
            cur.execute("UPDATE shared_records SET state_json=%s,revision=%s,updated_at=%s WHERE namespace=%s AND record_key=%s",
                        (json.dumps(receipt),receipt["_revision"],time.time(),NAMESPACE,pid))


class LocalCogLogin:
    def __init__(self, *, clock=time.time): self.clock=clock

    def register(self, registry):
        if enabled():
            registry.register(TICKET,self.ticket)
            registry.register(API,self.login)

    def ticket(self, params, session):
        try:
            if not enabled() or not session or not session.get("playerId") or not session.get("accountKey"):
                raise ValueError("authenticated local role required")
            pid=session["playerId"]
            with transaction(pid) as (cur,receipt,player):
                if receipt.get("active"): raise ValueError("restore the current local Cog ticket first")
                secret=secrets.token_urlsafe(32)
                receipt.update(active=True,status="prepared",account=session["accountKey"],
                    passwordHash=hashlib.sha256(secret.encode()).hexdigest(),expires=int(self.clock())+120,issuedToken=None)
            return response_shapes.success(TICKET,{"loginId":"local-cog:"+pid,"password":secret})
        except ValueError as exc: return self.failure(TICKET,str(exc))

    def login(self, params, session):
        try:
            ident=params.get("loginId","")
            password=params.get("password","")
            if not enabled() or not isinstance(ident,str) or not re.fullmatch(r"local-cog:[a-z0-9_:-]{1,64}",ident):
                raise ValueError("local Cog ticket required")
            if not isinstance(password,str) or not 32 <= len(password) <= 128:
                raise ValueError("invalid local Cog ticket")
            pid=ident[len("local-cog:"):]
            with transaction(pid) as (cur,receipt,player):
                if not receipt.get("active") or self.clock() >= receipt["expires"] or not secrets.compare_digest(
                        receipt["passwordHash"],hashlib.sha256(password.encode()).hexdigest()):
                    raise ValueError("invalid or expired local Cog ticket")
                cur.execute("SELECT player_id FROM accounts WHERE account_key=%s",(receipt["account"],))
                account=cur.fetchone()
                if not account or account["player_id"] != pid: raise ValueError("local account mapping changed")
                token=receipt.get("issuedToken")
                if token:
                    cur.execute("SELECT player_id FROM sessions WHERE token=%s AND expires_at>%s",(token,self.clock()))
                    issued=cur.fetchone()
                    if not issued or issued["player_id"] != pid: raise ValueError("issued local session revoked")
                else:
                    token=secrets.token_urlsafe(32); now=self.clock()
                    cur.execute("INSERT INTO sessions (token,account_key,player_id,created_at,last_seen,expires_at) VALUES (%s,%s,%s,%s,%s,%s)",
                                (token,receipt["account"],pid,now,now,now+SESSION_TTL))
                    receipt.update(issuedToken=token,status="issued")
            return response_shapes.success(API,{"token":token,"playerId":pid,"isCreatedPlayer":True})
        except ValueError as exc: return self.failure(API,str(exc))

    @staticmethod
    def failure(api, reason):
        from app.protocol import envelope
        return envelope.error(envelope.ERR_UNAUTHORIZED,reason,{"errorReason":reason})

    def view(self,pid):
        if not enabled(): raise ValueError("local-test required")
        with transaction(pid) as (cur,receipt,player):
            return {k:v for k,v in receipt.items() if k not in ("passwordHash","issuedToken","account")}

    def restore(self,pid):
        if not enabled(): raise ValueError("local-test required")
        with transaction(pid) as (cur,receipt,player):
            if not receipt.get("active"): raise ValueError("no active local Cog ticket")
            if receipt.get("issuedToken"):
                cur.execute("DELETE FROM sessions WHERE token=%s AND player_id=%s AND account_key=%s",
                            (receipt["issuedToken"],pid,receipt["account"]))
            receipt.update(active=False,status="undone",issuedToken=None,passwordHash="")
