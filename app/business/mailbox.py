"""Private correspondence using independent, transactional mailbox records."""
from __future__ import annotations

from functools import partial
from hashlib import sha256
import json
import re
import time

from app import state
from app.business import response_shapes
from app.business.player_services import integer
from app.business.rpc_identity import operation_id
from app.state.player import player_ids_by_name

INDEX = "private_mail_index_v1"
MESSAGE = "private_mail_message_v1"
OP_PREFIX = "@onisoul-mail-op:"
STATUSES = {"inbox": "incoming", "unread": "incoming", "read": "incoming", "sent": "outgoing"}
MAX_RECIPIENTS = 8
MAX_SUBJECT = 80
MAX_BODY = 2000
MAX_BOX = 500
MAX_PAGE = 100
MAX_DELETE = 100
SEND_WINDOW = 60
SEND_LIMIT = 5
LEGACY_WINDOW = 120


def digest(*args: object) -> str:
    return sha256(json.dumps(args, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def mail_index(row: dict | None) -> dict:
    if row is None:
        return {"incoming": {}, "outgoing": {}, "attempts": []}
    if (not isinstance(row.get("incoming"), dict) or not isinstance(row.get("outgoing"), dict)
            or not isinstance(row.get("attempts"), list)):
        raise ValueError("私信索引损坏")
    return row


def side(value: object) -> str:
    if not isinstance(value, str) or value not in STATUSES:
        raise ValueError("未知的私信列表")
    return STATUSES[value]


def message_id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"m-[a-f0-9]{64}", value):
        raise ValueError("私信不可用")
    return value


def text_field(value: object, label: str, limit: int) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(ord(char) < 32 and char not in "\r\n\t" or 0xD800 <= ord(char) <= 0xDFFF for char in value)):
        raise ValueError(f"{label}须为 1～{limit} 字")
    return value


def recipients(value: object) -> tuple[list[str], str | None]:
    if not isinstance(value, list) or not value or len(value) > MAX_RECIPIENTS + 1:
        raise ValueError(f"请填写 1～{MAX_RECIPIENTS} 位收件人")
    names, operation = [], None
    for name in value:
        if isinstance(name, str) and name.startswith(OP_PREFIX):
            if operation is not None:
                raise ValueError("私信操作编号重复")
            operation = operation_id(name[len(OP_PREFIX):])
        else:
            names.append(text_field(name, "收件人角色名", 64).strip())
    if not 1 <= len(names) <= MAX_RECIPIENTS:
        raise ValueError(f"请填写 1～{MAX_RECIPIENTS} 位收件人")
    return list(dict.fromkeys(names)), operation


class SendLimit(ValueError):
    """Drop the current atomic attempt, including unallocated shared keys."""


class Mailbox:
    def __init__(self, service, *, clock=time.time, lookup=player_ids_by_name) -> None:
        self.service, self.clock, self.lookup = service, clock, lookup

    def register(self, registry) -> None:
        for name, action in (("getMailHeaders", self.headers), ("getMailBody", self.body),
                             ("sendMails", self.send), ("deleteMails", self.delete)):
            api = "mailbox/" + name
            registry.register(api, partial(self.call, api, action))

    def call(self, api, action, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            return response_shapes.success(api, action(actor, params))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    @staticmethod
    def player_name(row: dict) -> str:
        entity = row.get("entity", {})
        name = entity.get("username")
        if entity.get("created") is not True or not isinstance(name, str) or not name:
            raise ValueError("请先创建角色")
        return name

    @staticmethod
    def unread_count(index: dict) -> int:
        return sum(not row["read"] for row in index["incoming"].values())

    def notifications(self, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return {}
        key = INDEX, actor
        with state.snapshot(shared_keys=(key,)) as unit:
            return {"unreadMail": float(self.unread_count(mail_index(unit.records[key])))}

    def headers(self, actor: str, params: dict) -> dict:
        status = params.get("status")
        box = side(status)
        start = integer(params.get("start"))
        end = integer(params.get("end"), -1)
        if end != -1 and not start <= end < start + MAX_PAGE:
            raise ValueError("私信分页范围无效")
        key = INDEX, actor
        with state.snapshot(player_ids=(actor,), shared_keys=(key,)) as unit:
            self.player_name(unit.players[actor])
            rows = mail_index(unit.records[key])[box]
        ids = sorted((ident for ident, row in rows.items()
                      if status not in ("unread", "read") or row["read"] == (status == "read")),
                     key=lambda ident: (rows[ident]["createdTime"], ident), reverse=True)
        page = ids[start:] if end == -1 else ids[start:end+1]
        return {"mailHeaders": {ident: rows[ident] for ident in page}, "totalCount": float(len(ids))}

    @staticmethod
    def authorize(record: dict | None, actor: str, box: str) -> None:
        if not record or not record["recipients"]:
            raise ValueError("私信不可用")
        if not (record["sender"] == actor if box == "outgoing" else actor in record["recipients"]):
            raise ValueError("私信不可用")

    def body(self, actor: str, params: dict) -> dict:
        box = side(params.get("status"))
        ident = message_id(params.get("mailId"))
        key, message = (INDEX, actor), (MESSAGE, ident)
        begin = state.atomic if box == "incoming" else state.snapshot
        with begin(player_ids=(actor,), shared_keys=(key, message)) as unit:
            self.player_name(unit.players[actor])
            row = mail_index(unit.records[key])[box].get(ident)
            if row is None:
                raise ValueError("私信不可用")
            record = unit.records[message]
            self.authorize(record, actor, box)
            if box == "incoming":
                row["read"] = True
            return {**row, "mailId": ident, "body": record["body"]}

    def delete(self, actor: str, params: dict) -> dict:
        box = side(params.get("status"))
        values = params.get("mailIds")
        if not isinstance(values, list) or not 1 <= len(values) <= MAX_DELETE:
            raise ValueError(f"请选择 1～{MAX_DELETE} 封私信")
        ids = tuple(dict.fromkeys(message_id(value) for value in values))
        key = INDEX, actor
        with state.atomic(player_ids=(actor,), shared_keys=(key, *((MESSAGE, ident) for ident in ids))) as unit:
            self.player_name(unit.players[actor])
            for ident in ids:
                self.authorize(unit.records[MESSAGE, ident], actor, box)
            rows = mail_index(unit.records[key])[box]
            for ident in ids:
                rows.pop(ident, None)
        return {}

    def send(self, actor: str, params: dict) -> dict:
        names, operation = recipients(params.get("to"))
        subject = text_field(params.get("subject"), "主题", MAX_SUBJECT)
        body = text_field(params.get("body"), "正文", MAX_BODY)
        intent = digest(sorted(names), subject, body)
        now = int(self.clock())
        bucket = now // LEGACY_WINDOW
        ids = ([(MESSAGE, "m-" + digest("web", actor, operation))] if operation else
               [(MESSAGE, "m-" + digest("legacy", actor, intent, window)) for window in (bucket, bucket - 1)])
        matches = self.lookup(tuple(names))
        participants = tuple({actor, *matches.values()})
        indexes = tuple((INDEX, pid) for pid in participants)
        try:
            with state.atomic(player_ids=participants, shared_keys=(*indexes, *ids)) as unit:
                sender = self.player_name(unit.players[actor])
                for key in ids:
                    saved = unit.records[key]
                    if saved is not None and (operation or now - saved["createdTime"] < LEGACY_WINDOW):
                        if saved["sender"] != actor or saved["intent"] != intent:
                            raise ValueError("私信操作编号已用于其他内容")
                        return saved["result"]
                return self.deliver(unit, ids[0], actor=actor, sender=sender, names=names, matches=matches,
                                    intent=intent, subject=subject, body=body, now=now)
        except SendLimit as exc:
            return {"failed": dict.fromkeys(names, str(exc))}

    def deliver(self, unit: state.UnitOfWork, key: tuple[str, str], *, actor: str, sender: str,
                names: list[str], matches: dict[str, str], intent: str, subject: str, body: str, now: int) -> dict:
        ident = key[1]
        sender_index = mail_index(unit.records[INDEX, actor])
        recent = [stamp for stamp in sender_index["attempts"] if now - stamp < SEND_WINDOW]
        if len(recent) >= SEND_LIMIT:
            raise SendLimit("发送过快，请稍后重试")
        if len(sender_index["outgoing"]) >= MAX_BOX:
            raise SendLimit("发件箱已满，请先清理")
        header = {"from": sender, "subject": subject, "createdTime": float(now)}
        accepted, failed = {}, {}
        for name in names:
            recipient = matches.get(name)
            if not recipient or unit.players[recipient]["entity"].get("created") is not True or (
                unit.players[recipient]["entity"].get("username") != name
            ):
                failed[name] = "找不到该角色"
                continue
            key_in = INDEX, recipient
            index = sender_index if recipient == actor else mail_index(unit.records[key_in])
            if len(index["incoming"]) >= MAX_BOX:
                failed[name] = "对方收件箱已满"
                continue
            index["incoming"][ident] = {**header, "to": [name], "read": False}
            unit.records[key_in] = index
            accepted[recipient] = name
        if accepted:
            sender_index["outgoing"][ident] = {**header, "to": list(accepted.values()), "read": True}
        sender_index["attempts"] = [*recent, now]
        unit.records[INDEX, actor] = sender_index
        result = {"failed": failed}
        unit.records[key] = {"sender": actor, "recipients": accepted, "body": body if accepted else "",
                             "intent": intent, "createdTime": now, "result": result}
        return result
