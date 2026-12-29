import datetime
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("daily_slips", Path(__file__).resolve().parents[1] / "omikuji.py")
slips = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slips)


class DailyTests(unittest.TestCase):
    def test_rotation(self):
        start = datetime.date(2026, 12, 25)
        poses = [slips.portrait(start + datetime.timedelta(days=n)) for n in range(400)]
        self.assertEqual(set(poses), {0, 1, 2})
        self.assertTrue(all(a != b for a, b in zip(poses, poses[1:])))
        self.assertEqual(poses[0], slips.portrait(start))

    def test_command_and_card(self):
        day = datetime.date(2028, 2, 29)
        slip = slips.draw(day)
        text = slips.as_text(slips.draw(day))
        for field in ("title", "line", "grade", "number", "color", "good", "bad"):
            self.assertIn(str(slip[field]), text)
        self.assertGreaterEqual(slip["number"], 1)
        self.assertLessEqual(slip["number"], 9)
