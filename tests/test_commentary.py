"""Offline tests of complete report collection and AI response validation."""
import ast
import importlib.util
import json
import logging
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from test_performance import ROOT, harness

spec = importlib.util.spec_from_file_location("commentary", ROOT / "commentary.py")
commentary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(commentary)


class CommentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        h = self.h = harness(source)
        ns = h._collect_report.__globals__
        ns.update(commentary=commentary, time=time, logger=logging.getLogger("comment-test"))
        cls = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef))
        method = next(n for n in cls.body if getattr(n, "name", "") == "_cache_get")
        exec(compile(ast.Module(body=[method], type_ignores=[]), "cache", "exec"), ns)
        type(h)._cache_get = ns["_cache_get"]
        h.config.update(show_anime=False, show_touhou=False, show_touhou_events=False,
                        show_hotlists=False, report_title="private-title")
        h._anime_data = h._touhou_data = h._touhou_events_data = AsyncMock()
        h._resolve_theme = Mock(return_value="reimu")
        h._news_data = AsyncMock(return_value={"items": ["", "图书馆延时开放"], "tip": "private-tip"})
        provider = SimpleNamespace(meta=lambda: SimpleNamespace(id="chat"), get_model=lambda: "one")
        self.reply = SimpleNamespace(completion_text='{"id":2,"comment":"晚一点闭馆，就能多读一章啦。"}')
        h.context = SimpleNamespace(get_using_provider_async=AsyncMock(return_value=provider),
                                    get_provider_by_id=Mock(return_value=provider),
                                    llm_generate=AsyncMock(return_value=self.reply))

    async def test_reference_privacy_cache_and_role(self):
        h = self.h
        for _ in range(2):
            result = await h._gather()
            self.assertEqual(result["comment"]["index"], 2)
            self.assertEqual(result["comment"]["name"], "灵梦")
        call = h.context.llm_generate
        call.assert_awaited_once()
        self.assertEqual(json.loads(call.call_args.kwargs["prompt"]), [{"id": 2, "title": "图书馆延时开放"}])
        self.assertEqual(call.call_args.kwargs["contexts"], [])
        h._resolve_theme.return_value = "night"
        self.assertEqual((await h._gather())["comment"]["name"], "智乃")
        self.assertEqual(call.await_count, 2)
        h.config["ai_comment_provider_id"] = "custom"
        await h._gather()
        self.assertEqual(call.call_args.kwargs["chat_provider_id"], "custom")

    async def test_timeout_and_backoff(self):
        self.h.context.llm_generate.side_effect = TimeoutError()
        with self.assertLogs("comment-test"):
            for _ in range(2):
                report = await self.h._gather()
                self.assertIsNone(report["comment"])
                self.assertEqual(report["news"]["items"][1], "图书馆延时开放")
        self.h.context.llm_generate.assert_awaited_once()

    async def test_disabled_and_missing(self):
        self.h.config["ai_comment_enabled"] = False
        await self.h._gather()
        self.h.config["ai_comment_enabled"] = True
        self.h._news_data.return_value = {"items": [], "error": "no data"}
        await self.h._gather()
        self.h.context.llm_generate.assert_not_awaited()

    async def test_old_provider(self):
        provider = self.h.context.get_using_provider_async.return_value
        provider.text_chat = AsyncMock(return_value=self.reply)
        del self.h.context.llm_generate
        self.h._resolve_theme.return_value = "murasame"
        self.assertEqual((await self.h._gather())["comment"]["name"], "丛雨")

    def test_invalid_reply(self):
        for raw in ["bad", '{"id":1,"comment":"标题缺失时不要引用它"}',
                    '{"id":2,"comment":"<a>点击链接领取奖励</a>"}',
                    '{"id":2,"comment":"[CQ:at,qq=all]"}']:
            with self.assertRaises(ValueError):
                commentary.parse_reply(raw, [{"id": 2}], "智乃")
