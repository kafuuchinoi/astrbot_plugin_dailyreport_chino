"""Offline portrait fallback checks. No real GPU, API, or outgoing bot messages."""
import ast
import asyncio
import datetime
import importlib
import io
import logging
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
pkg = types.ModuleType("portrait_test_plugin")
pkg.__path__ = [str(ROOT)]
sys.modules[pkg.__name__] = pkg
portraits = importlib.import_module(pkg.__name__ + ".portraits")
festival = portraits.festival
omikuji = importlib.import_module(pkg.__name__ + ".omikuji")
logger = logging.getLogger("portrait-test")


def png(transparent=True):
    img = Image.new("RGBA", (896, 896), (255, 255, 255, 255))
    if transparent:
        img.putalpha(Image.linear_gradient("L").resize(img.size))
        img.paste((0, 0, 0, 0), (0, 0, 896, 200))
        img.paste((255, 255, 255, 255), (0, 600, 896, 896))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class PortraitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = portraits.Portraits(None, {}, folder.name, logger)
        self.addAsyncCleanup(self.cache.close)
        self.day = datetime.date(2026, 12, 25)

    async def test_cloud_fallback_once(self):
        self.cache.config.update(portrait_mode="auto")
        with patch.object(portraits,"draw",side_effect=TimeoutError()), patch.object(portraits,"cloud",return_value=png()) as cloud:
            await self.cache.get(self.day,"chino")
            await self.finish()
            self.assertTrue(await self.cache.get(self.day,"chino"))
            cloud.assert_awaited_once()
            self.assertIn("云端成功", self.cache.history[-1][-1])

    async def test_cloud_first_success(self):
        self.cache.config.update(portrait_mode="cloud_first")
        with patch.object(portraits, "cloud", return_value=png()) as cloud, patch.object(portraits, "draw") as local:
            await self.cache.get(self.day, "reimu")
            await self.finish()
            cloud.assert_awaited_once()
            local.assert_not_awaited()

    async def test_cloud_first_fallback(self):
        self.cache.config.update(portrait_mode="cloud_first")
        with patch.object(portraits, "cloud", side_effect=TimeoutError()) as cloud, patch.object(portraits, "draw", return_value=png()) as local:
            await self.cache.get(self.day, "reimu")
            await self.finish()
            cloud.assert_awaited_once()
            local.assert_awaited_once()
            self.assertIn("云端 超时 → 本地成功", self.cache.history[-1][-1])

    async def test_cloud_first_both_fail(self):
        self.cache.config.update(portrait_mode="cloud_first")
        with patch.object(portraits, "cloud", side_effect=TimeoutError()) as cloud, patch.object(portraits, "draw", side_effect=RuntimeError()) as local:
            with self.assertLogs(logger):
                await self.cache.get(self.day, "reimu")
                await self.finish()
            self.assertIsNone(await self.cache.get(self.day, "reimu"))
            cloud.assert_awaited_once()
            local.assert_awaited_once()
            self.assertIn("使用本地图", self.cache.history[-1][-1])

    async def test_gallery_no_calls(self):
        self.cache.config.update(portrait_mode="gallery")
        await self.cache.get(self.day,"reimu",refresh=True)
        self.assertFalse(self.cache.tasks)

    async def test_cloud_profile_and_draw(self):
        from unittest.mock import Mock
        plugin = Mock(DEFAULT_CLOUD_PROFILE="默认")
        plugin._cloud_profiles.return_value = {}
        conn = dict(api_key="secret",base_url="private",model="original",provider="openai-compatible")
        plugin._cloud_connection.return_value = conn
        plugin._nai_tool_connection.side_effect = RuntimeError()
        plugin._daily_limit.return_value = plugin._config_int.return_value = 0
        queue = plugin._queue.return_value
        queue.wait = AsyncMock()
        queue.join.return_value.cancelled = False
        plugin._run_openai_image = AsyncMock(return_value=[(png(),"a.png")])
        context = Mock()
        context.get_registered_star.return_value.star_cls = plugin
        self.assertEqual(portraits.profiles(context), [["@default","默认方案","openai-compatible","original"]])
        raw = await portraits.cloud(context,"reimu",self.day,dict(portrait_model="override",portrait_prompt="flowers"))
        self.assertTrue(raw)
        call = plugin._run_openai_image.await_args
        self.assertIn("flowers",call.args[0])
        self.assertEqual(call.kwargs["conn"]["model"],"override")
        self.assertEqual(conn["model"],"original")
        queue.leave.assert_called_once()

    def test_wide_cloud_white_background(self):
        image = Image.new("RGB", (896, 819), (253, 254, 253))
        image.paste("red", (200, 50, 700, 819))
        image.paste("white", (250, 150, 600, 650))
        buf = io.BytesIO()
        image.save(buf, "PNG")
        with Image.open(io.BytesIO(portraits.normalize_cloud(buf.getvalue()))) as result:
            self.assertEqual(result.getpixel((5, 400))[3], 0)
            self.assertEqual(result.getpixel((450, 400))[3], 255)
            self.assertEqual(result.getpixel((450, 895))[3], 255)

    def test_gpt_solstice(self):
        day = datetime.date(2026, 12, 22)
        prompt = portraits.cloud_prompt("reimu", day, {}, "gpt-image-2.6-sunburst")
        self.assertIn("tangyuan", prompt)
        self.assertNotIn("chibi", prompt)
        self.assertIn("chibi", portraits.cloud_prompt("reimu", day, {}, "nai-diffusion-5-full"))

    def test_remove_background(self):
        image = Image.new("RGB",(512,512),"white")
        image.paste("red",(100,100,400,400))
        buf = io.BytesIO()
        image.save(buf,"JPEG")
        self.assertTrue(portraits.normalize_cloud(buf.getvalue()))

    async def test_staged_header_and_adoption(self):
        desk = importlib.import_module("portrait_test_plugin.dashboard")
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf8"))
        method = next(n for n in ast.walk(tree) if getattr(n, "name", "") == "_render_themed")
        layout = (ROOT / "templates/daily.html").read_text(encoding="utf8")
        ns = dict(globals(), REIMU_TMPL="{% set shrine = true %}" + layout,
                  CHINO_TMPL="chino", _asset_data_uri=lambda f: f)
        exec(compile(ast.Module(body=[method], type_ignores=[]), "main", "exec"), ns)
        h = types.SimpleNamespace(context=None, config=self.cache.config, _resolve_theme=lambda: "reimu",
            _render_scale=lambda: 1, _daily_art="normal", _reimu_art="original", _holiday_art=("", ""),
            _portraits=self.cache)
        h._render_themed = types.MethodType(ns["_render_themed"], h)
        d = desk.Dashboard(h)
        d.state = AsyncMock()
        row = d.plan()[1]
        body = dict(date=row["date"], role="reimu", revision=d.revision(), token="")
        path = self.cache.folder / ("reimu-" + row["date"] + ".png")
        with patch.object(portraits, "draw", return_value=png()) as draw:
            await d.portrait_action(dict(body, op="draw"))
            await self.finish()
            result = (await d.portrait_action(dict(body, op="art")))["data"]
            self.assertIn("HAKUREI SHRINE", result["current"])
            self.assertIn("data:image/png", result["effect"])
            self.assertFalse(path.exists())
            with self.assertRaises(ValueError):
                await d.portrait_action(dict(body, op="adopt"))
            await d.portrait_action(dict(body, op="adopt", token=result["token"]))
            self.assertTrue(path.exists())
            self.assertFalse(d.plan()[1]["token"])
            await self.cache.get(datetime.date.fromisoformat(row["date"]), "reimu")
            draw.assert_awaited_once()

    async def test_week_skips_existing(self):
        desk = importlib.import_module("portrait_test_plugin.dashboard")
        h = types.SimpleNamespace(context=None, config=self.cache.config, _resolve_theme=lambda: "reimu",
                                  _portraits=self.cache)
        d = desk.Dashboard(h)
        d.state = AsyncMock()
        rows = d.plan()
        for i, prefix in [(1, "reimu-"), (2, "draft-reimu-")]:
            (self.cache.folder / (prefix + rows[i]["date"] + ".png")).write_bytes(png())
        dates = [r["date"] for r in rows[3:]]
        with patch.object(portraits, "draw", return_value=png()) as draw:
            await d.portrait_action(dict(op="week", role="reimu", date=rows[0]["date"],
                                         dates=dates, revision=d.revision()))
            await self.finish()
            self.assertEqual(draw.await_count, 5)
            self.assertTrue(all(r["token"] for r in d.plan()[2:]))
            self.assertFalse(d.plan()[0]["token"])


    async def finish(self):
        await asyncio.gather(*list(self.cache.tasks.values()))

    async def test_unavailable_and_backoff(self):
        with patch.object(portraits, "draw", side_effect=TimeoutError()) as draw:
            with self.assertLogs(logger):
                self.assertIsNone(await self.cache.get(self.day, "reimu"))
                await self.finish()
            self.assertIsNone(await self.cache.get(self.day, "reimu"))
            draw.assert_awaited_once()

    async def test_failed_refresh_preserves_previous(self):
        raw = portraits.validate(png())
        with patch.object(portraits, "draw", return_value=raw):
            await self.cache.get(self.day, "chino")
            await self.finish()
        old = await self.cache.get(self.day, "chino")
        self.assertTrue(old.startswith("data:image/png;"))
        with patch.object(portraits, "draw", side_effect=ConnectionError()):
            with self.assertLogs(logger):
                await self.cache.get(self.day, "chino", refresh=True)
                await self.finish()
        self.assertEqual(old, await self.cache.get(self.day, "chino"))

    async def test_one_task_and_shutdown(self):
        with patch.object(portraits, "draw", new=AsyncMock(side_effect=asyncio.Event().wait)) as draw:
            async def hold(*args):
                await asyncio.Event().wait()
            draw.side_effect = hold
            await asyncio.gather(*(self.cache.get(self.day, "reimu") for _ in range(5)))
            await asyncio.sleep(0)
            draw.assert_awaited_once()
            await self.cache.close()
            self.assertFalse(self.cache.tasks)

    async def test_disabled(self):
        self.cache.config["ai_portrait_enabled"] = False
        self.assertIsNone(await self.cache.get(self.day, "reimu"))
        self.assertFalse(self.cache.tasks)

    def test_invalid_images(self):
        for bad in (b"damaged", png(False), b""):
            with self.assertRaises((ValueError, OSError)):
                portraits.validate(bad)

    async def test_real_renderer_retries_with_holiday(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf8"))
        method = next(n for n in ast.walk(tree) if getattr(n, "name", "") == "_render_themed")
        ns = dict(globals(), REIMU_TMPL="reimu", CHINO_TMPL="chino",
                  TOUHOU_SECTION_TMPL="", TOUHOU_EVENTS_SECTION_TMPL="",
                  _asset_data_uri=lambda f: f)
        exec(compile(ast.Module(body=[method], type_ignores=[]), "main", "exec"), ns)
        attempts = []

        async def render(tmpl, data):
            attempts.append(data.copy())
            if data.get("ai_art"):
                raise ValueError("mock render error")
            return "local.png"

        async def passthrough(data):
            return data

        h = types.SimpleNamespace(config={}, _resolve_theme=lambda: "reimu", _render_scale=lambda: 1,
            _daily_art="normal", _reimu_art="original", _holiday_art=("", ""),
            _portraits=types.SimpleNamespace(get=AsyncMock(return_value="generated")),
            _embed_anime_covers=passthrough, _embed_touhou_event_covers=passthrough, html_render=render)
        with self.assertLogs(logger):
            result = await ns["_render_themed"](h, {"date_main":"2026年12月25日"})
        self.assertEqual(result, "local.png")
        self.assertEqual(len(attempts), 2)
        self.assertNotIn("ai_art", attempts[-1])
        self.assertEqual(attempts[-1]["daily_art"], "holidays.png")
        self.assertEqual(attempts[-1]["holiday"].label, "圣诞节")
