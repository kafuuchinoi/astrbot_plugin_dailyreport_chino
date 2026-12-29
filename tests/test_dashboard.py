import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
pkg = sys.modules["desk_test"] = types.ModuleType("desk_test")
pkg.__path__ = [str(ROOT)]
desk = importlib.import_module("desk_test.dashboard")


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p = types.SimpleNamespace(
            context=types.SimpleNamespace(), config={"alapi_token": "secret"},
            _qq_platform_ids=lambda: ["qq"], _target_list=lambda: [],
            _subscription_warnings=[], _scheduler=None, _cache={},
            _portraits=types.SimpleNamespace(folder=ROOT/"missing", tasks={}, history=[]),
            _resolve_theme=lambda: "reimu", _save=Mock(return_value=True))
        self.d = desk.Dashboard(self.p)

    def save(self, **patch):
        self.d.save(dict(revision=self.d.revision(), changes=patch))

    async def test_private_data(self):
        self.assertNotIn("secret", str(await self.d.state()))
        self.assertNotIn("secret", str(desk.clean_preview({"news": {"error": "secret"}})))

    def test_event_source_settings(self):
        self.assertEqual(self.d.settings()["touhou_events_source"], "auto")
        self.save(touhou_events_source="market")
        with self.assertRaises(ValueError):
            self.save(touhou_events_source="https://example.org")
        self.assertEqual(self.d.settings()["touhou_events_source"], "market")
        self.save(touhou_events_source="thbwiki")
        self.assertEqual(self.p.config["touhou_events_source"], "thbwiki")

    def test_reject(self):
        for change in [dict(push_time="24:01"), dict(alapi_token="new"),
                       dict(push_group_ids=["123", "qq|123"]), dict(section_order=[None])]:
            with self.assertRaises(ValueError):
                self.save(**change)
        self.p._save.assert_not_called()

    def test_conflict(self):
        old = self.d.revision()
        self.save(report_title="测试日报", push_group_ids=["qq|123"])
        with self.assertRaises(ValueError):
            self.d.save(dict(revision=old, changes=dict(report_title="旧标题")))
        self.assertEqual(self.p.config["report_title"], "测试日报")
        self.assertEqual(self.p.config["alapi_token"], "secret")

    def test_rollback(self):
        self.p._save.return_value = False
        with self.assertRaises(ValueError):
            self.save(report_title="日报")
        self.assertNotIn("report_title", self.p.config)

    def test_order(self):
        from jinja2 import Environment
        raw = (ROOT/"templates/daily.html").read_text(encoding="utf8")
        out = desk.ordered(raw, desk.SECTIONS[::-1])
        self.assertLess(out.index("{% if news %}"), out.index("{% if calendar %}"))
        Environment(autoescape=True).from_string(out)
        self.assertEqual(raw, desk.ordered(raw, [None, 1]))
