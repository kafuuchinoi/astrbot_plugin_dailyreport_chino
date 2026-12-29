"""Read the public events list. No account, cookies, or private API required."""
import asyncio
import datetime
import re
import shutil
from urllib.parse import urljoin, urlsplit

MARKET_URL = "https://touhou.market/main/events"
MARKET_NAME = "叮铃铃 · 东方市场"
MAX_PAGE = 3_000_000


class MarketError(Exception):
    """A short, safe diagnostic suitable for showing in chat."""


class UnrenderedList(MarketError):
    """The server returned a shell instead of the visible event list."""


# The list presents location, local date(s), UTC offset, fandom and type in order.
_DATE = re.compile(r"(?:(?P<year>\d{4})\s*年\s*)?(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*日")
_CATEGORY = re.compile(r"(?:^|\s|[0-9日])(?P<theme>[^\s・·•|]{1,30})\s*[・·•|]\s*(?P<kind>[^\s・·•|]{1,24})(?=\s|[・·•|]|$)")
_LOCATION = re.compile(r"中国\s*[-－—·/]|中国(?=\s|.{2,8}[省市区])|CHN-\d{6}(?:-\d{6})?")
# Some server-rendered cards contain region codes until the page hydrates.
_PROVINCES = dict(zip(
    "11 12 13 14 15 21 22 23 31 32 33 34 35 36 37 41 42 43 44 45 46 50 51 52 53 54 61 62 63 64 65 71 81 82".split(),
    "北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 广西 海南 重庆 四川 贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆 台湾 香港 澳门".split(),
))
_ZJ_CODES = {f"33{i:02d}": "-" + name + "市" for i, name in enumerate(
    "杭州 宁波 温州 嘉兴 湖州 绍兴 金华 衢州 舟山 台州 丽水".split(), 1)}
_CSS_IMAGE = re.compile(r"""background(?:-image)?\s*:[^;]*?url\(\s*['"]?([^'")]+)""", re.I)
_LOGIN = re.compile(r"(?:^|/)(?:login|sign-in|signin|auth)(?:/|$)", re.I)


def market_link(value, base_url=MARKET_URL):
    """Only follow public HTTPS targets advertised by the market itself."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or value.startswith("#") or "\\" in value or len(value) > 2048:
        return ""
    try:
        link = urljoin(base_url, value)
        parts = urlsplit(link)
        host = parts.hostname or ""
        if (parts.scheme == "https" and parts.port in (None, 443) and not parts.username
                and not parts.password and any(host == domain or host.endswith("." + domain)
                                               for domain in ("touhou.market", "dlcomic.com"))):
            return link
    except ValueError:
        pass
    return ""


def _poster(card, base_url):
    for img in card.select("img, [style*='background']"):
        if re.search(r"logo|avatar|icon|placeholder", " ".join(img.get("class", [])) + " " + img.get("alt", ""), re.I):
            continue
        bg = _CSS_IMAGE.search(img.get("style", ""))
        for raw in (img.get("data-src"), img.get("data-original"), img.get("src"), bg and bg[1]):
            link = market_link(raw, base_url)
            if link and not re.search(r"/(?:logo|avatar|icon|placeholder)[._/-]", link, re.I):
                return link
    return ""


def _card_info(text, year):
    location = _LOCATION.search(text)
    if not location:
        return None
    date = _DATE.search(text, location.end())
    if not date:
        return None
    # Skip the end date of a multi-day event and any displayed UTC offset.
    tail = re.split(r"UTC\s*[+＋-]\s*\d{2}:?\d{2}", text[date.end():], maxsplit=1, flags=re.I)[-1]
    category = _CATEGORY.search(tail.strip())
    if not category:
        return None
    title = re.sub(r"^(?:(?:近期活动|申摊已结束|售票信息|购票)\s*)+", "", text[:location.start()].strip())
    if not title or len(title) > 300:
        return None
    try:
        start = datetime.date(int(date["year"] or year), int(date["month"]), int(date["day"]))
    except ValueError:
        return None
    place = text[location.start():date.start()].strip()
    if place.startswith("CHN-"):
        city = _ZJ_CODES.get(place.split("-")[-1][:4], "")
        place = "中国-" + _PROVINCES.get(place[4:6], "地区待确认") + city + "（" + place + "）"
    return title, start.isoformat(), place, category["theme"], category["kind"]


def parse_market(html, today, base_url=MARKET_URL, *, include_cancelled=False):
    """Match the smallest complete card, even when its fields use separate tags."""
    if not html or len(html) > MAX_PAGE:
        raise MarketError("活动页面为空或过大")
    if "Access Restricted" in html or "请求已被站点的安全策略拦截" in html:
        raise MarketError("站点安全策略限制访问")
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:
        raise MarketError("缺少 beautifulsoup4 依赖") from exc
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("script,style,noscript,template,svg"):
        tag.decompose()
    events = []
    seen = set()
    recognized = False
    for marker in soup.find_all(string=re.compile("中国|CHN-")):
        for card in marker.parents:
            if card.name in ("body", "html", "[document]"):
                break
            text = " ".join(card.stripped_strings).replace("\u200b", "")
            if len(text) > 1200 or len(_LOCATION.findall(text)) > 1:
                break
            record = _card_info(text, today.year)
            if record is None:
                continue
            title, date, location, theme, kind = record
            recognized = True
            if theme.casefold() not in ("东方", "東方", "东方project", "東方project", "touhou"):
                break
            # The metadata can be one level inside a wrapper containing the poster/link.
            for parent in card.parents:
                if parent.name in ("body", "html", "[document]"):
                    break
                outer = " ".join(parent.stripped_strings)
                if len(outer) > 1200 or len(_LOCATION.findall(outer)) != 1:
                    break
                if outer != text and not re.fullmatch(r"(?:已取消|申摊已结束|购票|售票信息|活动已取消|\s)*", outer.replace(text, "", 1)):
                    break
                card = parent
                text = outer
            cancelled = "已取消" in text
            if cancelled and not include_cancelled:
                break
            links = ([card] if card.has_attr("href") else []) + card.select("[href]")
            url = next((link for a in links if (link := market_link(a.get("href"), base_url))
                        and not _LOGIN.search(urlsplit(link).path)), base_url)
            title = title.removeprefix("已取消").strip()
            key = date, title, location, url
            if key not in seen:
                seen.add(key)
                events.append({"cancelled": cancelled, "title": title, "date": date, "country": "中国", "location": location,
                               "kind": kind, "url": url, "list_only": url == base_url,
                               "market_poster": _poster(card, base_url)})
            break
    if recognized:
        return events
    if soup.select_one('input[type="password"]') or re.search(r"请先登录|登录后(?:才能|可)查看", soup.get_text(" ", strip=True)):
        raise MarketError("需要登录")
    if re.search(r"暂无(?:近期|相关|符合条件的)?活动|没有找到相关活动", soup.get_text(" ", strip=True)):
        return []
    raise UnrenderedList("未识别到公开活动列表")


def _check_response(status, url):
    if status == 401 or _LOGIN.search(urlsplit(str(url)).path):
        raise MarketError("需要登录")
    if status in (403, 567):
        raise MarketError(f"站点限制访问（HTTP {status}）")
    if status != 200:
        raise MarketError(f"活动页返回 HTTP {status}")


async def _collect_pages(page, today):
    """Collect visible batches, including virtual lists that replace previous nodes."""
    records = {}
    for _ in range(7):
        if not market_link(page.url):
            raise MarketError("活动页跳转至未知站点")
        _check_response(200, page.url)
        html = await page.content()
        rows = await asyncio.to_thread(parse_market, html, today, page.url, include_cancelled=True)
        for row in rows:
            key = row["date"], row["title"], row["location"]
            if key not in records or row["cancelled"]:
                records[key] = row
        previous = await page.evaluate("""() => {
            const before = document.body.innerText;
            for (const el of [document.scrollingElement, ...document.querySelectorAll('main,section,div')]) {
                if (el.clientHeight > 120 && el.scrollHeight > el.clientHeight &&
                    (el === document.scrollingElement || /auto|scroll/.test(getComputedStyle(el).overflowY))) {
                    el.scrollTop = el.scrollHeight;
                }
            }
            return before;
        }""")
        from playwright.async_api import TimeoutError as PageTimeout
        try:
            await page.wait_for_function("text => document.body.innerText !== text",
                                         arg=previous, timeout=1400)
            await page.wait_for_timeout(350)
        except PageTimeout:
            break
    return list(records.values())


async def _render_public_list(url, timeout, proxy, today):
    """Optional local rendering for a successful HTML app shell, never a denial."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise MarketError("动态活动页需要 Playwright") from exc
    async with async_playwright() as driver:
        options = {"proxy": {"server": proxy}} if proxy else {}
        try:
            browser = await driver.chromium.launch(**options)
        except Exception:
            binary = shutil.which("chromium") or shutil.which("google-chrome")
            if not binary:
                raise MarketError("缺少可用的 Chromium 浏览器")
            browser = await driver.chromium.launch(executable_path=binary, **options)
        try:
            page = await browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai")
            response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
            _check_response(response.status if response else 0, page.url)
            await page.wait_for_function(
                r"""() => /[・·•]\s*[^・·•\n]{1,24}\s*[・·•]|暂无活动|请先登录|访问受限|Access Restricted/.test(document.body.innerText)""",
                timeout=timeout * 1000)
            _check_response(200, page.url)
            if not market_link(page.url):
                raise MarketError("活动页跳转至未知站点")
            return await _collect_pages(page, today)
        finally:
            await browser.close()


async def fetch_market_events(session, today, timeout, proxy, *, homepage=False):
    headers = {"User-Agent": "AstrBot-DailyReport/3.4 (+https://github.com/kafuuchinoi/astrbot_plugin_dailyreport_chino)",
               "Accept": "text/html", "Accept-Language": "zh-CN"}
    url = "https://dlcomic.com/" if homepage else MARKET_URL
    for _ in range(3):
        async with session.get(url, headers=headers, proxy=proxy, allow_redirects=False) as response:
            if response.status in (301, 302, 303, 307, 308):
                location = response.headers.get("Location", "")
                if _LOGIN.search(urlsplit(location).path):
                    raise MarketError("需要登录")
                url = market_link(location, url)
                if not url:
                    raise MarketError("活动页跳转至未知站点")
                continue
            _check_response(response.status, url)
            raw = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > MAX_PAGE:
                    raise MarketError("活动页面过大")
            break
    else:
        raise MarketError("活动页重定向次数过多")
    html = raw.decode("utf-8-sig", errors="replace")
    try:
        initial = await asyncio.to_thread(parse_market, html, today, url, include_cancelled=True)
    except UnrenderedList:
        if (not re.search(r"""id=["'](?:app|root|__nuxt|__next)["']""", html, re.I)
                or not re.search(r"<script\b[^>]*\bsrc=", html, re.I)):
            raise
        return await _render_public_list(url, timeout, proxy, today)
    if not homepage or not initial or not re.search(r"<script\b", html, re.I):
        return initial
    # The homepage can already contain a partial list before scripts run.
    try:
        more = await asyncio.wait_for(_render_public_list(url, timeout, proxy, today),
                                      timeout=max(0.5, timeout * 0.7))
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("叮铃铃动态补查未完成，保留首批活动：%s", type(exc).__name__)
        return initial
    merged = {}
    for row in initial + more:
        key = row["date"], row["title"], row["location"]
        if key not in merged or not merged[key]["cancelled"]:
            merged[key] = row
    return list(merged.values())
