import importlib.util
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("festival", Path(__file__).resolve().parents[1] / "festival.py")
festival = importlib.util.module_from_spec(spec)
spec.loader.exec_module(festival)


class FestivalTests(unittest.TestCase):
    def test_birthday(self):
        day = date(2026, 12, 4)
        self.assertIsNone(festival.select(day, True, {}))
        self.assertEqual(festival.select(day, False, {})[0], "right")
        self.assertIsNone(festival.select(day, False, {"chino_birthday": ""}))

    def test_priority_and_disable(self):
        day = date(2026, 12, 25)
        cfg = {"reimu_birthday": "12-25"}
        self.assertEqual(festival.select(day, True, cfg)[0], "right")
        cfg["holiday_art_enabled"] = False
        self.assertIsNone(festival.select(day, True, cfg))

    def test_christmas(self):
        for d in (24, 25):
            self.assertEqual(festival.select(date(2026, 12, d), True, {}).label, "平安夜" if d == 24 else "圣诞节")
        self.assertIsNone(festival.select(date(2026, 12, 26), False, {}))

    @unittest.skipUnless(festival.cnlunar, "cnlunar unavailable")
    def test_spring_window(self):
        for d in (6, 7, 8):
            self.assertEqual(festival.select(date(2027, 2, d), False, {})[0], "left")
        self.assertEqual(festival.select(date(2027, 2, 5), False, {}).label, "除夕")
        self.assertIsNone(festival.select(date(2027, 2, 9), False, {}))

    def test_without_lunar_module(self):
        with patch.object(festival, "cnlunar", None):
            self.assertIsNone(festival.select(date(2027, 2, 6), True, {}))

    def test_every_pair_unique(self):
        seen = set()
        for entries in festival.SHEETS.values():
            for name, *_ in entries:
                for shrine in (True, False):
                    h = festival.artwork(name, shrine)
                    self.assertTrue((Path(__file__).resolve().parents[1] / "assets" / h.asset).is_file())
                    seen.add((h.asset, h.x, h.y))
        self.assertEqual(len(seen), 54)

    def test_parents(self):
        self.assertEqual(festival.select(date(2026,5,10), True, {}).label, "母亲节")
        self.assertEqual(festival.select(date(2026,6,21), False, {}).label, "父亲节")

    @unittest.skipUnless(festival.cnlunar, "cnlunar unavailable")
    def test_special_dates(self):
        for d, label in [(date(2026,2,16),"除夕"),(date(2024,2,9),"除夕"),
                         (date(2026,4,5),"清明"),(date(2026,12,22),"冬至"),
                         (date(2026,9,25),"中秋节"),(date(2026,6,19),"端午节")]:
            self.assertEqual(festival.traditional(d),label)
        self.assertEqual(festival.select(date(2021,2,14), True, {}).label,"春节")
