"""AstrBot's authenticated plugin-view bridge. No separate HTTP listener."""
import asyncio
import base64
import datetime
import hashlib
import html
import json
import re
from pathlib import Path

from . import portraits
from .subscriptions import config_entries, resolve_groups

SECTIONS = ["calendar", "news", "anime", "touhou", "touhou_events", "hotlists"]
TOGGLES = ["push_enabled", "ai_portrait_enabled", "rotate_portrait", "show_omikuji",
           "holiday_art_enabled", "ai_comment_enabled", "report_as_image", "touhou_event_covers",
           "anime_covers"] + ["show_" + k for k in SECTIONS]
FIELDS = TOGGLES + ["portrait_mode", "portrait_model", "portrait_profile", "portrait_prompt", "report_title", "report_theme", "touhou_events_source", "push_time", "push_interval", "push_group_ids", "section_order"]
SCHEMA = json.loads(Path(__file__).with_name("_conf_schema.json").read_text(encoding="utf8"))


def valid_order(order):
    return isinstance(order, list) and all(isinstance(v, str) for v in order) and sorted(order) == sorted(SECTIONS)


def ordered(template, order):
    if not valid_order(order):
        return template
    chunks = template.split("<!-- panel -->")
    if len(chunks) != len(SECTIONS) + 2:
        return template
    blocks = dict(zip(SECTIONS, chunks[1:-1]))
    return chunks[0] + "".join(blocks[k] for k in order) + chunks[-1]


def clean_preview(data):
    # Do not expose upstream exceptions, request URLs with tokens or diagnostic fields.
    result = {}
    for key in ("title", "date_main", "weekday", "calendar", "comment"):
        if key in data:
            result[key] = data[key]

    def public(section):
        if not section:
            return None
        if section.get("error"):
            return {"error": "数据源暂不可用", "items": [], "title": "未加载"}
        return {k: section[k] for k in ("items", "tip", "title", "weekday", "days", "region_label",
                "type_label", "checked_date", "source_name", "show_original") if k in section}

    for key in ("news", "anime", "touhou", "touhou_events"):
        result[key] = public(data.get(key))
    result["hotlists"] = [public(item) for item in data.get("hotlists", []) if item]
    return result


class Dashboard:
    def __init__(self, plugin):
        self.p = plugin
        self.lock = asyncio.Lock()
        self.last = {}
        register = getattr(plugin.context, "register_web_api", None)
        if register:
            for method, handler in [("GET", self.state), ("POST", self.action)]:
                register("/astrbot_plugin_dailyreport/desk", handler, [method], "博丽日报台")

    def close(self):
        routes = getattr(self.p.context, "registered_web_apis", None)
        if isinstance(routes, list):
            routes[:] = [r for r in routes if r[1] not in (self.state, self.action)]

    def settings(self):
        cfg = {k: self.p.config.get(k, SCHEMA[k]["default"]) for k in FIELDS}
        cfg["push_group_ids"] = config_entries(cfg["push_group_ids"])
        if not valid_order(cfg["section_order"]):
            cfg["section_order"] = SECTIONS.copy()
        return cfg

    def revision(self):
        return hashlib.sha256(json.dumps(self.settings(), sort_keys=True).encode()).hexdigest()

    def save(self, body):
        p = self.p
        if body.get("revision") != self.revision():
            raise ValueError("配置已被修改，请重新读取后再编辑。")
        patch = body.get("changes")
        if not isinstance(patch, dict) or not patch or not set(patch) <= set(FIELDS):
            raise ValueError("没有有效的配置变更。")
        for k, val in patch.items():
            valid = type(val) is bool if k in TOGGLES else False
            if k == "portrait_mode":
                valid = val in SCHEMA[k]["options"]
            elif k == "portrait_prompt":
                valid = isinstance(val, str) and len(val) <= 300
            elif k == "portrait_model":
                valid = isinstance(val, str) and re.fullmatch(r"[a-zA-Z0-9._:/-]{0,120}", val)
            elif k == "portrait_profile":
                valid = val in [x[0] for x in portraits.profiles(p.context)]
            elif k in ("report_theme", "touhou_events_source"):
                valid = val in SCHEMA[k]["options"]
            elif k == "report_title":
                valid = isinstance(val, str) and len(val) <= 40 and not re.search(r"[<>\r\n]", val)
            elif k == "push_time":
                valid = isinstance(val, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", val)
            elif k == "push_interval":
                valid = type(val) is int and 1 <= val <= 300
            elif k == "section_order":
                valid = valid_order(val)
            elif k == "push_group_ids":
                valid = isinstance(val, list) and len(val) <= 300 and all(
                    isinstance(v, str) and re.fullmatch(r"(?:[^|:\s,，]{1,80}\|)?[0-9]{1,20}", v) for v in val)
                if valid:
                    bindings, errors = resolve_groups(val, p.config.get("push_group_platform_id", ""), p._qq_platform_ids())
                    if errors:
                        raise ValueError(errors[0])
                    valid = len({umo for _, umo in bindings}) == len(bindings)
            if not valid:
                raise ValueError("请检查设置项 " + k)
        merged = {**self.settings(), **patch}
        if merged["portrait_mode"] in ("cloud", "auto", "cloud_first") and merged["ai_portrait_enabled"] and any(k.startswith("portrait_") or k == "ai_portrait_enabled" for k in patch):
            if merged["portrait_profile"] not in [x[0] for x in portraits.profiles(p.context)]:
                raise ValueError("所选方案不可用，请检查绘图台云端开关、地址和密钥。")
        if p._portraits.tasks and any(k.startswith("portrait_") or k in ("report_theme","ai_portrait_enabled","holiday_art_enabled") for k in patch):
            raise ValueError("请等待绘图任务结束后再更改立绘设置。")
        previous = dict(p.config)
        refresh = bool(set(patch) & {"push_time", "push_enabled", "ai_portrait_enabled", "portrait_mode"})
        try:
            p.config.update(patch)
            if refresh:
                self.reschedule()
                if p.config.get("push_enabled") and not getattr(p._scheduler, "running", False):
                    raise ValueError("定时任务启动失败，已撤销更改。")
            if not p._save():
                raise ValueError("写入配置失败。")
        except Exception:
            for k in patch:
                if k in previous:
                    p.config[k] = previous[k]
                else:
                    p.config.pop(k, None)
            if refresh:
                self.reschedule()
            raise

    def reschedule(self):
        p = self.p
        if getattr(p._scheduler, "running", False):
            p._scheduler.shutdown(wait=False)
        p._scheduler = None
        p._setup_scheduler()

    def gallery(self):
        folder = self.p._portraits.folder
        if not folder.is_dir():
            return []
        return sorted([f.name for f in folder.glob("*.png")
                       if not f.is_symlink() and re.fullmatch(r"(?:reimu|chino)-\d{4}-\d\d-\d\d\.png", f.name)],
                      key=lambda n: n[-14:], reverse=True)[:30]

    def plan(self):
        p = self.p
        role = portraits.role(p._resolve_theme())
        if not role:
            return []
        start = datetime.date.today()
        rows = []
        mode = p.config.get("portrait_mode", "local")
        profile = p.config.get("portrait_profile", "@default")
        model = p.config.get("portrait_model") or next((x[3] for x in portraits.profiles(p.context) if x[0] == profile), "")
        for i in range(8):
            day = start + datetime.timedelta(days=i)
            path = p._portraits.folder / f"{role}-{day}.png"
            candidate = path.with_name("draft-" + path.name)
            holiday = portraits.festival.select(day, role == "reimu", p.config)
            prompts = []
            if mode in ("cloud", "auto", "cloud_first"):
                prompts.append("云端 · " + portraits.cloud_prompt(role, day, p.config, model))
            if mode in ("local", "auto", "cloud_first"):
                prompts.insert(0 if mode == "auto" else len(prompts), "本地 · " + portraits.make_prompt(role, day, p.config))
            rows.append(dict(date=str(day), role=role, holiday=holiday.label if holiday else "",
                             prompt="\n\n".join(prompts) or "仅本地图库",
                             saved=path.is_file(), token=self.token(candidate)))
        return rows

    @staticmethod
    def token(path):
        if path.is_symlink() or not path.is_file():
            return ""
        return str(path.stat().st_mtime_ns)

    async def portrait_action(self, body):
        p = self.p
        store = p._portraits
        plans = self.plan()
        row = next((x for x in plans if x["date"] == body.get("date")), None)
        if not row or body.get("revision") != self.revision() or body.get("role") != row["role"]:
            raise ValueError("日期、角色或设置有变化，请重新读取。")
        day = datetime.date.fromisoformat(row["date"])
        path = store.folder / f"{row['role']}-{day}.png"
        candidate = path.with_name("draft-" + path.name)
        op = body["op"]
        if op == "art":
            from jinja2 import Environment
            data = dict(date_main=day.strftime("%Y年%m月%d日"), weekday="星期" + "一二三四五六日"[day.weekday()],
                        title=p.config.get("report_title") or ("灵梦的神社日报" if row["role"] == "reimu" else "智乃的今日日报"),
                        hotlists=[])
            rendered = await p._render_themed(data, preview=True, header_only=True)
            if not rendered:
                raise ValueError("该主题暂不支持立绘预览。")
            template, params = rendered
            header = template.split("</header>", 1)[0] + "</header></main></body></html>"
            tpl = Environment(autoescape=True).from_string(header)
            params["scale"] = 1
            result = dict(current=tpl.render(params), image=params.get("ai_art"), token=row["token"])
            if row["token"]:
                raw = await asyncio.to_thread(store._read, candidate)
                if raw:
                    result["candidate"] = "data:image/png;base64," + base64.b64encode(raw).decode()
                    result["effect"] = tpl.render(dict(params, ai_art=result["candidate"]))
            return {"status": "ok", "data": result}
        if store.tasks or store.closed:
            raise ValueError("请等待当前绘图任务结束。")
        if not p.config.get("ai_portrait_enabled", True) or p.config.get("portrait_mode") == "gallery":
            raise ValueError("请先启用 AI 立绘。")
        if op == "adopt":
            if not row["token"] or row["token"] != body.get("token") or not store._read(candidate):
                raise ValueError("候选图已更新或不可用，请重新查看。")
            candidate.replace(path)
            store.retry.pop(path, None)
        else:
            days = [day]
            if op == "week":
                dates = [x["date"] for x in plans[1:] if not x["saved"] and not x["token"]]
                if not dates or dates != body.get("dates"):
                    raise ValueError("待生成日期已变化，请重新读取。")
                days = [datetime.date.fromisoformat(x) for x in dates]
            elif row["token"] != body.get("token"):
                raise ValueError("候选图已变化，请重新读取。")
            store.stage(days, row["role"])
        return await self.state()


    async def state(self):
        p = self.p
        targets = p._target_list()
        jobs = {}
        if getattr(p._scheduler, "running", False):
            jobs = {j.id: j.next_run_time.strftime("%m-%d %H:%M") for j in p._scheduler.get_jobs() if j.next_run_time}
        return {"status": "ok", "data": dict(settings=self.settings(), revision=self.revision(),
                day=datetime.date.today().isoformat(), theme=p._resolve_theme(), jobs=jobs,
                targets=len(targets), warnings=p._subscription_warnings, platforms=p._qq_platform_ids(),
                plan=self.plan(), profiles=portraits.profiles(p.context), files=self.gallery(), drawing=bool(p._portraits.tasks), history=p._portraits.history[-12:],
                sources=[[k, *v] for k,v in self.last.items()], cache=len(p._cache))}

    async def preview(self):
        from jinja2 import Environment
        if self.lock.locked():
            raise ValueError("日报正在生成，请稍后再试。")
        async with self.lock:
            data = clean_preview(await self.p._gather())
            result = await self.p._render_themed(data, preview=True)
            if result:
                template, params = result
                params["scale"] = 1
                return Environment(autoescape=True).from_string(template).render(params)
            return "<pre style='white-space:pre-wrap'>" + html.escape(self.p._report_text(data)) + "</pre>"

    async def action(self):
        from astrbot.api.web import request
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("请求无效。")
            op = body.get("op")
            if op == "save":
                self.save(body)
            elif op == "preview":
                if self.lock.locked():
                    raise ValueError("日报正在生成，请稍后再试。")
                try:
                    return {"status": "ok", "data": {"html": await self.preview()}}
                except Exception:
                    return {"status": "error", "message": "预览生成失败，请检查数据源和模板。"}
            elif op == "image":
                name = body.get("file")
                if name not in self.gallery():
                    raise ValueError("找不到该立绘。")
                folder = self.p._portraits
                raw = await asyncio.to_thread(folder._read, folder.folder / name)
                if not raw:
                    raise ValueError("图片已损坏。")
                return {"status": "ok", "data": {"image": "data:image/png;base64," + base64.b64encode(raw).decode()}}
            elif op in ("art", "draw", "week", "adopt"):
                return await self.portrait_action(body)
            else:
                raise ValueError("不支持的操作。")
            return await self.state()
        except ValueError as exc:
            return {"status": "error", "message": str(exc)[:120]}
        except Exception:
            return {"status": "error", "message": "操作失败，请检查日报插件和 AstrBot 日志。"}
