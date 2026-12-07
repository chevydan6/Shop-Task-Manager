import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
from shop_tasks.core import Store


class Deadlines(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        self.s = Store(Path(self.tmp.name) / "db.sqlite3", clock=lambda: self.now)

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_presets_and_selected_shift(self):
        self.assertIsNone(self.s.resolve_deadline("NONE"))
        self.assertEqual(
            self.s.resolve_deadline("SHIFT_END", [1]),
            datetime(2026, 11, 17, 15, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("SHIFT_END", [2]),
            datetime(2026, 11, 17, 23, tzinfo=timezone.utc),
        )
        self.now = self.now.replace(hour=16)
        self.assertEqual(
            self.s.resolve_deadline("SHIFT_END", [1]),
            datetime(2026, 11, 18, 15, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("SHIFT_END"),
            datetime(2026, 11, 17, 23, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("WEEK_END"),
            datetime(2026, 11, 23, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("MONTH_END"),
            datetime(2026, 12, 1, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("CUSTOM", custom_date=date(2026, 11, 25)),
            datetime(2026, 11, 26, 0, tzinfo=timezone.utc),
        )
        with self.assertRaises(ValueError):
            self.s.resolve_deadline("CUSTOM", custom_date=date(2026, 11, 16))

    def test_overnight_leap_year_and_timezone(self):
        self.now = datetime(2028, 2, 29, 1, tzinfo=timezone.utc)
        self.assertEqual(
            self.s.resolve_deadline("SHIFT_END", [3]),
            datetime(2028, 2, 29, 7, tzinfo=timezone.utc),
        )
        self.assertEqual(
            self.s.resolve_deadline("MONTH_END"),
            datetime(2028, 3, 1, 0, tzinfo=timezone.utc),
        )
        self.now = datetime(2026, 12, 31, 8, tzinfo=timezone.utc)
        self.assertEqual(
            self.s.resolve_deadline("MONTH_END"),
            datetime(2027, 1, 1, 0, tzinfo=timezone.utc),
        )
        self.s.zone = ZoneInfo("Asia/Tokyo")
        self.assertEqual(
            self.s.resolve_deadline("MONTH_END"),
            datetime(2026, 12, 31, 15, tzinfo=timezone.utc),
        )
