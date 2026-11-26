from datetime import datetime
from unittest import TestCase

from app.business.gigantic_schedule import GiganticSchedule, TZ


class ScheduleTests(TestCase):
    def test_daily_boundaries_and_beijing_date(self):
        s = GiganticSchedule()
        start = int(datetime(2026,11,26,20,tzinfo=TZ).timestamp())
        self.assertIsNone(s.current(start-1))
        self.assertEqual(s.current(start).status(start), "open")
        end = start+7200
        self.assertEqual(s.current(end).status(end), "pause")
        self.assertEqual(s.current(end+10).status(end+10), "close")
        self.assertIsNone(s.current(end+3610))

    def test_absolute_window_and_disabled(self):
        s = GiganticSchedule({"windows":[{"start":100,"end":200}]})
        self.assertIsNone(s.current(99))
        self.assertEqual(s.current(100).id,"100")
        self.assertEqual(s.current(200).status(200),"pause")
        self.assertIsNone(GiganticSchedule({"enabled":False}).current(100))

    def test_results_across_midnight(self):
        s = GiganticSchedule({"start":"22:00","end":"23:30"})
        now = int(datetime(2026,11,27,0,15,tzinfo=TZ).timestamp())
        self.assertEqual(s.current(now).status(now),"close")

    def test_reject_invalid_and_overlapping_windows(self):
        for config in ({"start":"25:00"}, {"end":"19:00"}, {"enabled":1},
                       {"windows":[{"start":100,"end":110}]},
                       {"windows":[{"start":100,"end":200},{"start":300,"end":400}]}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                GiganticSchedule(config)
