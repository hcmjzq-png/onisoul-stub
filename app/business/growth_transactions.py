"""One CAS for growth costs, inventory and durable intent-bound responses.

operationId is a transport compatibility field (待验证, not a 2014 PC field).
Original material-consuming calls can safely reject consumed IDs without it;
repeatable currency purchases must require it. Receipts never expire/evict.
"""
from __future__ import annotations

from copy import deepcopy

from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices, OperationReceipts
from app.business.rpc_identity import operation_id

LEDGER = "growthOperationsV1"
LIMIT = 4096  # Explicit support bound; reject new IDs, retain all old receipts.


class GrowthTransactions(CardGrowthServices):
    def call(self, api, action, params, session):
        if "operationId" not in params:
            return super().call(api, action, params, session)
        found = self.service._session_player(api, session)
        if isinstance(found, dict):
            return found
        player_id, player, _ = found
        staged = deepcopy(player)
        try:
            self.require_player(staged)
            op = operation_id(params["operationId"])
            intent = OperationReceipts.intent(api, params)
            receipts = staged.get(LEDGER, {})
            if not isinstance(receipts, dict) or len(receipts) > LIMIT:
                raise ValueError("养成操作收据无效，请刷新后重试。")
            if op in receipts:
                row = receipts[op]
                if not isinstance(row, dict) or row.get("intent") != intent:
                    raise ValueError("操作标识已用于不同养成请求。")
                if not isinstance(row.get("response"), dict):
                    raise ValueError("养成操作收据无效。")
                return deepcopy(row["response"])
            if len(receipts) == LIMIT:
                raise ValueError("养成操作收据需要归档，未扣费。")
            # Preserve the explicit ID for handlers that require safe repeated
            # purchases, but never pass arbitrary client settlement fields.
            response = response_shapes.success(api, action(staged, params))
            staged[LEDGER] = {**receipts, op: {"intent": intent, "response": deepcopy(response)}}
        except ValueError as exc:
            return self.service._failure(api, str(exc))
        self.service._save(staged, player_id)
        return deepcopy(response)

    @staticmethod
    def require_identity(params: dict) -> None:
        if "operationId" not in params:
            raise ValueError("该付费养成需要操作标识，请使用已接入防重的客户端。")
        operation_id(params["operationId"])
