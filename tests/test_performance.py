"""Offline collection tests using the plugin methods without an AstrBot server."""
import ast
import asyncio
import datetime
import logging
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]


def harness(source):
    tree = ast.parse(source)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    names = {"_gather", "_collect_report", "_finish_report", "_embed_anime_covers",
             "_http_session", "_get_json", "_to_int", "terminate", "_cache_set"}
    cls.body = [n for n in cls.body if getattr(n, "name", "") in names]
    cls.bases = []
    cls.decorator_list = []
    ns = dict(globals(), WEEK_CN=list(range(7)), logger=logging.getLogger("perf"), _UA="test")
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "plugin", "exec"), ns)
    h = ns[cls.name]()
    h._report_task = h._scheduler = h._session = None
    h._cache = {}
    h.config = {"show_calendar": False, "report_title": "test"}
    h._hotlist_sources = lambda: list(range(4))
    return h


class PerformanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = harness((ROOT / "main.py").read_text(encoding="utf-8"))

    async def test_order_limit_and_shared_collection(self):
        h = self.h
        active = peak = calls = 0

        async def load(index=0):
            nonlocal active, peak, calls
            calls += 1
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.005 * (4 - index))
            active -= 1
            return index

        h._news_data = h._anime_data = h._touhou_data = h._touhou_events_data = h._hotlist_data = load
        a, b = await asyncio.gather(h._gather(), h._gather())
        self.assertEqual(a, b)
        self.assertEqual(a["hotlists"], list(range(4)))
        self.assertEqual((peak, calls), (4, 8))
        h.config["show_anime"] = False
        h._news_data = AsyncMock(side_effect=TimeoutError())
        with self.assertLogs("perf", "WARNING"):
            result = await h._gather()
        self.assertIsNone(result["news"])
        self.assertEqual(result["hotlists"], list(range(4)))
        self.assertEqual(calls, 14)

    async def test_cancel_one_waiter(self):
        ready, release = asyncio.Event(), asyncio.Event()

        async def collect():
            ready.set()
            await release.wait()
            return "ready"

        self.h._collect_report = AsyncMock(side_effect=collect)
        first = asyncio.create_task(self.h._gather())
        await ready.wait()
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        release.set()
        self.assertEqual(await self.h._gather(), "ready")
        self.h._collect_report.assert_awaited_once()

    async def test_cover_order_and_limit(self):
        active = peak = 0

        async def download(url):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0)
            active -= 1
            return url

        self.h._fetch_image_b64 = download
        items = [{"cover": str(i)} for i in range(10)]
        result = await self.h._embed_anime_covers({"anime": {"items": items}})
        self.assertEqual([x["img"] for x in result["anime"]["covers"]], list("01234567"))
        self.assertEqual(peak, 4)

    async def test_connection_reuse_and_close(self):
        transports = []

        async def respond(request):
            transports.append(request.transport)
            return web.json_response({"ok": True})

        app = web.Application()
        app.router.add_get("/", respond)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        url = f"http://127.0.0.1:{runner.addresses[0][1]}/"
        try:
            for _ in range(2):
                self.assertEqual(await self.h._get_json(url), {"ok": True})
            self.assertIs(transports[0], transports[1])
        finally:
            await self.h.terminate()
        self.assertTrue(self.h._session.closed)

    def test_cache_bound(self):
        for i in range(200):
            self.h._cache_set(i, i)
        self.h._cache_set(0, "fresh")
        self.h._cache_set(200, 200)
        self.assertEqual(len(self.h._cache), 200)
        self.assertNotIn(1, self.h._cache)
        self.assertEqual(self.h._cache[0][1], "fresh")
