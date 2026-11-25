"""Per-intent identity added before the compatible PC's HTTP retry loop."""
import re


def operation_id(value) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("需要新版客户端操作标识，请刷新客户端。")
    return value
