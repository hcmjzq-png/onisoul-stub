"""Local monthly fourteen-stamp sheet; never a recovered historical campaign."""
from datetime import datetime, timezone
import time

from app.business.account_progress_daily import AccountProgressDaily, CLIENT_SHA256, LoginStampPlan, StampReward


def login_stamps(service, *, now=None):
    now = int(time.time() if now is None else now)
    local = datetime.fromtimestamp(now + 8 * 3600, timezone.utc)
    start = datetime(local.year, local.month, 1, tzinfo=timezone.utc)
    end = datetime(local.year + (local.month == 12), local.month % 12 + 1, 1, tzinfo=timezone.utc)
    resources = ("item11_0000101", "item11_0000201", "item11_0000301", "item11_0000401")
    plan = LoginStampPlan(f"local-monthly-{local.year:04d}{local.month:02d}", "local-v1-cap", CLIENT_SHA256,
        "docs/analysis/daily-stamp-20261125.md (explicit local policy, not original rewards)",
        int(start.timestamp()) - 8 * 3600, int(end.timestamp()) - 8 * 3600,
        16 * 3600, "preserve", tuple(StampReward(resources[i % 4], 100, "gold" if i == 13 else "silver")
                                   for i in range(14)), resource_overflow="cap")
    return AccountProgressDaily(service, plan=plan, clock=lambda: now)
