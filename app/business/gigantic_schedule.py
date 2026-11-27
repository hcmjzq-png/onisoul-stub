"""Operator-owned giant raid schedule (Beijing time), not a recovered original calendar.

ONISOUL_GIGANTIC_SCHEDULE is an optional JSON object. Daily defaults are
20:00-22:00, ten seconds of settlement and one hour to view results.
Absolute windows support local acceptance without changing the system clock.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os

TZ = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    close: int
    result_close: int
    boss: str
    event_id: str = ""
    source: str = "schedule"

    @property
    def id(self) -> str:
        return self.event_id or str(self.start)

    def status(self, now: int | float) -> str | None:
        if self.start <= now < self.end:
            return "open"
        if self.end <= now < self.close:
            return "pause"
        if self.close <= now < self.result_close:
            return "close"
        return None


class GiganticSchedule:
    def __init__(self, config: dict | None=None) -> None:
        self.config = config if config is not None else json.loads(os.environ.get("ONISOUL_GIGANTIC_SCHEDULE", "{}"))
        c = self.config
        if not isinstance(c, dict) or set(c) - {"enabled", "start", "end", "settlementSeconds", "resultSeconds", "boss", "windows"}:
            raise ValueError("invalid gigantic schedule configuration")
        self.boss = c.get("boss", "giganticRaidBoss_00016_01")
        if not isinstance(self.boss, str) or not self.boss:
            raise ValueError("invalid gigantic boss")
        self.settlement = self.number(c.get("settlementSeconds", 10), 1, 3600)
        self.retention = self.number(c.get("resultSeconds", 3600), 1, 86400)
        if not isinstance(c.get("enabled", True), bool):
            raise ValueError("gigantic enabled must be boolean")
        self.start_minute, self.end_minute = self.minute(c.get("start", "20:00")), self.minute(c.get("end", "22:00"))
        if self.end_minute <= self.start_minute:
            raise ValueError("gigantic daily end must follow start")
        if (self.end_minute-self.start_minute)*60+self.settlement+self.retention > 86400:
            raise ValueError("gigantic daily result windows overlap")
        self.windows = []
        for item in c.get("windows", []):
            start, end = self.number(item["start"], 0, 2**53-1), self.number(item["end"], 0, 2**53-1)
            if end-start < 11:
                raise ValueError("gigantic window must last over ten seconds")
            self.windows.append(self.window(start, end))
        self.windows.sort(key=lambda w:w.start)
        if any(a.result_close > b.start for a,b in zip(self.windows, self.windows[1:])):
            raise ValueError("gigantic absolute windows overlap")

    @staticmethod
    def number(value: int, low: int, high: int) -> int:
        if type(value) is not int or not low <= value <= high:
            raise ValueError("invalid gigantic schedule integer")
        return value

    @staticmethod
    def minute(value: str) -> int:
        if not isinstance(value, str):
            raise ValueError("gigantic time must be HH:mm")
        parts = value.split(":")
        if len(parts) != 2 or any(len(x)!=2 or not x.isdecimal() for x in parts):
            raise ValueError("gigantic time must be HH:mm")
        h,m = map(int, parts)
        if h>23 or m>59:
            raise ValueError("invalid gigantic time")
        return 60*h+m

    def window(self, start: int, end: int) -> Window:
        return Window(start, end, end+self.settlement, end+self.settlement+self.retention, self.boss)

    def current(self, now: int | float) -> Window | None:
        if not self.config.get("enabled", True):
            return None
        if "windows" in self.config:
            return next((w for w in self.windows if w.status(now)), None)
        midnight = datetime.fromtimestamp(now, TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        for day in (midnight-timedelta(days=1), midnight):
            start = int(day.timestamp())
            w = self.window(start+self.start_minute*60, start+self.end_minute*60)
            if w.status(now):
                return w
        return None

    def current_window(self, store: dict, now: int | float) -> Window | None:
        """One provider for admission, battle and reads; controls never cross instances.

        Control and event snapshots live in the raid shared record, under its
        existing transaction lock. A sealed scheduled event cannot be reopened
        by clearing an override during that same daily slot.
        """
        control = store.get("localControl", {})
        if (os.environ.get("ONI_ENVIRONMENT") == "local-test"
                and os.environ.get("ONI_INSTANCE_ID")
                and control.get("instanceId") == os.environ["ONI_INSTANCE_ID"]
                and control.get("active")):
            event = store.get("events", {}).get(control["eventId"])
            window = event_window(event) if event else None
            return window if window and window.status(now) else None
        window = self.current(now)
        event = store.get("events", {}).get(window.id) if window else None
        if event and event.get("sealed"):
            window = event_window(event)
            return window if window.status(now) else None
        return window


def event_window(event: dict) -> Window:
    return Window(event["start"], event["end"], event["close"], event["resultClose"],
                  event["definition"]["id"], event["id"], event.get("source", "schedule"))


def event_order(event: dict) -> tuple[int, int]:
    return event["start"], event.get("sequence", 0)
