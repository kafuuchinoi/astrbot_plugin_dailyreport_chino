"""Local or explicitly selected cloud queue. The daily template always has its bundled art available."""
import asyncio
import base64
import datetime
import io
import json
import os
import secrets
import time
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None

from . import festival

REIMU = ("reimu", "灵梦", "博丽灵梦")
CHARACTERS = {
    "reimu": "hakurei reimu, touhou, dark brown hair, red hair ribbon, red white shrine maiden outfit, yellow necktie",
    "chino": "kafuu chino, gochuumon wa usagi desu ka, blue hair, blue eyes, cross hairpins, white rabbit on head, navy cafe uniform",
}
POSES = ("holding a teacup", "waving cheerfully", "holding an open book",
         "smiling with eyes closed", "holding a bouquet", "hands clasped, gentle smile")
SEASONS = ("winter scarf", "cherry blossom hair ornament", "summer fan", "maple leaf brooch")
PROPS = {
    "春节": "red lantern", "除夕": "dumplings", "元宵节": "bowl of tangyuan",
    "清明": "willow sprig, solemn", "端午节": "zongzi", "七夕": "star ribbons",
    "中秋节": "mooncake", "重阳节": "yellow chrysanthemums", "冬至": "winter scarf and soup",
    "元旦": "kagami mochi", "情人节": "heart chocolate box", "愚人节": "jester hat",
    "劳动节": "flowerpot", "儿童节": "pinwheel", "国庆节": "sparkler",
    "万圣节": "witch hat, pumpkin", "平安夜": "red apple", "圣诞节": "santa cape, gift",
    "生日限定": "birthday cake", "妇女节": "tulips", "母亲节": "pink carnations",
    "父亲节": "blue gift box", "教师节": "schoolbooks", "雏祭": "hina dolls",
    "七夕祭": "bamboo wish slips", "夏日祭": "yukata and fan", "跨年夜": "midnight clock",
}


def role(theme):
    if theme in REIMU:
        return "reimu"
    if theme in ("chino", "智乃", "香风智乃", "rabbit", "rabbit_house"):
        return "chino"
    return None


def make_prompt(character, day, config):
    holiday = festival.select(day, character == "reimu", config)
    detail = PROPS[holiday.label] if holiday else SEASONS[day.month % 12 // 3]
    prompt = ("masterpiece, high quality, anime illustration, chibi, cel shading, solo, "
              "fully clothed, waist up, centered, entire head visible, plain white background, "
              + CHARACTERS[character] + ", " + detail)
    if not holiday:
        prompt += ", " + POSES[day.toordinal() % len(POSES)]
    extra = config.get("portrait_prompt", "").strip()[:300]
    return prompt + (", " + extra if extra else "")


def cloud_prompt(character, day, config, model):
    if "gpt-image" not in str(model).lower():
        return make_prompt(character, day, config) + ", 2D anime only, isolated on pure white, no text"
    holiday = festival.select(day, character == "reimu", config)
    detail = PROPS[holiday.label] if holiday else SEASONS[day.month % 12 // 3] + ", " + POSES[day.toordinal() % len(POSES)]
    if holiday and holiday.label == "冬至":
        detail = ("Winter solstice. A chunky ivory cable-knit scarf wraps softly around the shoulders. "
                  "Both hands cradle a small vermilion lacquer bowl of tangyuan with a delicate gold blossom motif. "
                  "Her eyes curve shut in a contented smile, cheeks rosy from the warmth. "
                  "A few loose strands of hair sweep sideways in the winter breeze.")
    extra = str(config.get("portrait_prompt") or "").strip()[:300]
    return ("Paint a polished Japanese anime seasonal illustration for a daily newsletter. "
            "One fully clothed character: " + CHARACTERS[character] + ". " + detail + ". "
            "Use natural anime proportions, a softly turned three-quarter pose and an expressive face. "
            "Draw fine tapered colored linework, layered flowing hair with warm reflected light, "
            "delicate embroidery, crisp fabric folds and soft painterly shadows. "
            "Light from the upper left, warm highlights and cool violet shadow tones. "
            "Keep the face and hands legible at thumbnail size. Square waist-up composition, "
            "fill the frame down to the bottom edge. Keep all hair ornaments and sleeves inside "
            "the frame with a narrow clear margin above and on both sides. "
            "Pure solid white background for cutout. No cast shadow, scenery, border, lettering, "
            "watermark, photorealism, 3D rendering or sticker outlines. "
            + ("Additional art direction: " + extra if extra else ""))


def workflow(raw, character, day, config):
    # Accept only the known local Anima graph. Drop the upscaler and all saved output nodes.
    graph = json.loads(raw)
    expected = {"4": "CLIPTextEncode", "5": "KSampler", "6": "EmptyLatentImage",
                "9": "VAEDecodeTiled", "16": "CLIPLoader", "17": "VAELoader",
                "22": "UNETLoader", "24": "CLIPTextEncode", "25": "Power Lora Loader (rgthree)"}
    if any(graph[k]["class_type"] != kind for k, kind in expected.items()):
        raise ValueError("Unsupported graph")
    graph = {k: graph[k] for k in expected}
    sampler = graph["5"]["inputs"]
    if sampler["positive"] != ["24", 0] or sampler["negative"] != ["4", 0]:
        raise ValueError("Unexpected conditioning")
    prompt = make_prompt(character, day, config)
    graph["24"]["inputs"]["text"] = prompt
    graph["4"]["inputs"]["text"] = ("photorealistic, realistic, 3d, nsfw, nudity, revealing clothes, "
                                    "text, watermark, cropped head, multiple people, bad anatomy")
    sampler["seed"] = secrets.randbits(48)
    graph["6"]["inputs"].update(width=896, height=896, batch_size=1)
    graph["91"] = {"class_type": "RMBG", "inputs": {"image": ["9", 0], "model": "RMBG-2.0", "background": "Alpha"}}
    graph["92"] = {"class_type": "PreviewImage", "inputs": {"images": ["91", 0]}}
    return graph


def validate(raw):
    if not raw or len(raw) > 6000000 or Image is None:
        raise ValueError("Invalid portrait")
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != "PNG" or image.size != (896, 896) or image.mode != "RGBA":
            raise ValueError("Expected square transparent PNG")
        alpha = image.getchannel("A").histogram()
        if min(sum(alpha[:32]), sum(alpha[224:])) < 896 * 896 * 0.05:
            raise ValueError("Missing foreground or transparency")
        # Discard embedded workflow metadata before saving or rendering.
        image.info.clear()
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return buf.getvalue()


async def draw(context, character, day, config):
    meta = context.get_registered_star("astrbot_plugin_comfyui_draw")
    plugin = meta.star_cls if meta and meta.activated else None
    if not plugin or not plugin.config.get("enable_local_draw", True) or Image is None:
        raise RuntimeError("Local drawing unavailable")
    graph = workflow(plugin._resolve_named("鬼针草-极速"), character, day, config)
    plugin._enforce_effective_limits(dict(width=896, height=896, steps=graph["5"]["inputs"]["steps"], batch_size=1))
    queue = plugin._queue("local")
    uid = "dailyreport-portrait"
    limit = plugin._daily_limit("local")
    cap = plugin._config_int("max_queue_size", 20, 0, 1000)
    if (cap and len(queue.waiting) >= cap) or (limit and plugin._usage_today(uid, "local") >= limit):
        raise RuntimeError("Local queue or quota full")
    ticket = queue.join(uid, "每日日报", "本地立绘")
    try:
        await queue.wait(ticket)
        if ticket.cancelled:
            raise RuntimeError("Cancelled")
        ticket.task = asyncio.create_task(plugin._run_comfyui(graph))
        outputs = await ticket.task
        plugin._add_usage(uid, "local", 1)
        return await asyncio.to_thread(validate, outputs[0][0])
    finally:
        queue.leave(ticket)


def plugin_for(context):
    meta = context.get_registered_star("astrbot_plugin_comfyui_draw")
    if not meta or not meta.activated:
        raise RuntimeError("绘图插件未启用")
    return meta.star_cls


def connection(plugin, name):
    if not plugin._draw_enabled("cloud"):
        raise RuntimeError("云绘图已关闭")
    if name == "@nai":
        conn = plugin._nai_tool_connection(plugin.DEFAULT_CLOUD_PROFILE)
    elif name == "@default":
        conn = plugin._cloud_connection(plugin.DEFAULT_CLOUD_PROFILE)
    elif name.startswith("profile:") and name[8:] in plugin._cloud_profiles():
        conn = plugin._cloud_connection(name[8:])
    else:
        raise RuntimeError("方案不存在")
    if not conn["base_url"] or not conn["api_key"]:
        raise RuntimeError("云端配置不完整")
    return dict(conn)


def profiles(context):
    result = []
    try:
        plugin = plugin_for(context)
        names = [("@default", "默认方案"), ("@nai", "NovelAI")]
        names.extend(("profile:" + n, n) for n in plugin._cloud_profiles())
        for key, title in names:
            try:
                conn = connection(plugin, key)
                result.append([key, title, conn["provider"], conn["model"]])
            except Exception:
                continue
    except Exception:
        pass
    return result


def normalize_cloud(raw):
    from PIL import ImageOps, ImageDraw
    if not raw or len(raw) > 16000000:
        raise ValueError("图片过大")
    with Image.open(io.BytesIO(raw)) as src:
        if min(src.size) < 256 or max(src.size) > 4096 or src.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("无效图片")
        image = src.convert("RGBA")
    # Padding alone must never count as evidence that the background was removed.
    bounds = image.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("Empty portrait")
    content = image.crop(bounds)
    if sum(content.getchannel("A").histogram()[:224]) < content.width * content.height * 0.05:
        image = ImageOps.contain(content, (896, 896))
        # Only remove near-white pixels connected to the outer edge.
        mask = image.convert("RGB").convert("L").point(lambda x: 255 if x >= 235 else 0)
        mask = ImageOps.expand(mask, 1, fill=255)
        ImageDraw.floodfill(mask, (0, 0), 128)
        edge = mask.crop((1, 1, image.width + 1, image.height + 1)).point(lambda x: 255 if x == 128 else 0)
        image.paste((255,255,255,0), mask=edge)
        if image.getchannel("A").histogram()[0] < image.width * image.height * 0.05:
            raise ValueError("Background removal failed")
    image = ImageOps.pad(image, (896, 896), color=(255,255,255,0), centering=(0.5, 1.0))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return validate(buf.getvalue())


async def cloud(context, character, day, config):
    plugin = plugin_for(context)
    conn = connection(plugin, config.get("portrait_profile", "@default"))
    model = config.get("portrait_model", "").strip()
    if model:
        conn["model"] = plugin._nai_model(model) if conn["provider"] == "novelai" else model
    uid = "dailyreport-portrait"
    queue = plugin._queue("cloud")
    limit = plugin._daily_limit("cloud")
    cap = plugin._config_int("max_queue_size", 20, 0, 1000)
    if (cap and len(queue.waiting) >= cap) or (limit and plugin._usage_today(uid, "cloud") >= limit):
        raise RuntimeError("队列或配额已满")
    ticket = queue.join(uid, "每日日报", "云端立绘")
    try:
        await queue.wait(ticket)
        if ticket.cancelled:
            raise RuntimeError("排队取消")
        prompt = cloud_prompt(character, day, config, conn["model"])
        ticket.task = asyncio.create_task(plugin._run_openai_image(prompt, "1024x1024", 1, conn=conn))
        outputs = await ticket.task
        plugin._add_usage(uid, "cloud", 1)
        return await asyncio.to_thread(normalize_cloud, outputs[0][0])
    finally:
        queue.leave(ticket)



class Portraits:
    def __init__(self, context, config, folder, logger):
        self.context, self.config, self.folder, self.logger = context, config, Path(folder), logger
        self.tasks = {}
        self.retry = {}
        self.closed = False
        self.history = []

    def _read(self, path):
        if path.is_file() and path.stat().st_size <= 6000000:
            try:
                return validate(path.read_bytes())
            except Exception:
                return None

    async def get(self, day, theme, refresh=False, cached_only=False):
        character = role(theme)
        if self.config.get("portrait_mode") == "gallery" or self.closed or not character or not self.config.get("ai_portrait_enabled", True):
            return None
        path = self.folder / f"{character}-{day.isoformat()}.png"
        try:
            raw = await asyncio.to_thread(self._read, path)
            if raw and not refresh:
                return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            if not cached_only and not self.closed and path not in self.tasks and (refresh or time.monotonic() >= self.retry.get(path, 0)):
                self.tasks[path] = asyncio.create_task(self._generate(day, character, path))
        except Exception as exc:
            self.logger.warning(f"[dailyreport] 立绘缓存不可用，沿用本地图：{type(exc).__name__}")
        return None

    def stage(self, days, character):
        cfg = dict(self.config)
        key = self.folder / "batch"

        async def worker():
            try:
                for day in days:
                    if self.closed or self.config.get("portrait_mode", "local") != cfg.get("portrait_mode", "local"):
                        break
                    target = self.folder / f"draft-{character}-{day}.png"
                    await self._generate(day, character, target, cfg)
            finally:
                self.tasks.pop(key, None)

        self.tasks[key] = asyncio.create_task(worker())

    async def _generate(self, day, character, path, snapshot=None):
        start = time.monotonic()
        outcome = "已取消"
        try:
            trace = []
            cfg = snapshot if snapshot is not None else dict(self.config)
            mode = cfg.get("portrait_mode", "local")
            attempts = {"local": [draw], "cloud": [cloud], "auto": [draw, cloud], "cloud_first": [cloud, draw]}[mode]
            for fn in attempts:
                label = "本地" if fn is draw else "云端"
                try:
                    raw = await asyncio.wait_for(fn(self.context, character, day, cfg), 180)
                    trace.append(label + "成功")
                    break
                except Exception as exc:
                    reason = "超时" if isinstance(exc, TimeoutError) else "图片校验失败" if isinstance(exc, ValueError) else type(exc).__name__
                    if str(exc) in ("云绘图已关闭", "绘图插件未启用", "方案不存在", "云端配置不完整", "队列或配额已满", "排队取消"):
                        reason = str(exc)
                    trace.append(label + " " + reason)
            else:
                raise RuntimeError("生成失败")
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(raw)
            os.replace(tmp, path)
            self.retry.pop(path, None)
            outcome = " → ".join(trace)
        except Exception as exc:
            outcome = " → ".join(trace) + " · 使用本地图"
            self.retry[path] = time.monotonic() + 1800
            self.logger.warning(f"[dailyreport] 立绘生成失败，沿用本地图：{type(exc).__name__}")
        finally:
            if snapshot is not None:
                outcome = f"{day:%m-%d} 候选 · " + outcome
            self.history.append([datetime.datetime.now().strftime("%m-%d %H:%M"), character,
                                 round(time.monotonic() - start, 1), outcome])
            self.history = self.history[-12:]
            self.tasks.pop(path, None)

    async def close(self):
        self.closed = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
