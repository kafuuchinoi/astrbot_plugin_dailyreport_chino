"""Public schedule parsing, date filtering and plugin integration checks."""
import ast
import asyncio
import datetime
import importlib.util
import logging
from pathlib import Path
import re
import time
import unittest
from urllib.parse import urlsplit
from unittest.mock import AsyncMock, patch, MagicMock

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("events_under_test",ROOT/"touhou_events.py")
events=importlib.util.module_from_spec(spec);spec.loader.exec_module(events)
market_spec=importlib.util.spec_from_file_location("market_under_test",ROOT/"touhou_market.py")
market=importlib.util.module_from_spec(market_spec);market_spec.loader.exec_module(market)
namespace=dict(events.__dict__,asyncio=asyncio,datetime=datetime,re=re,time=time,urlsplit=urlsplit,logger=logging.getLogger("event-test"))
namespace.update(MARKET_NAME=market.MARKET_NAME, MARKET_URL=market.MARKET_URL,
                 MarketError=market.MarketError, fetch_market_events=market.fetch_market_events)
tree=ast.parse((ROOT/"main.py").read_text(encoding="utf-8"))
plugin=next(node for node in tree.body if isinstance(node,ast.ClassDef))
names={"_market_schedule","_touhou_events_data","_touhou_events_text","_cache_get","_cache_set","_cache_ttl","_to_int"}
methods=[node for node in plugin.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in names]
cls=ast.ClassDef(name="Harness",bases=[],keywords=[],body=methods,decorator_list=[])
exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),"actual_event_methods","exec"),namespace)

def item(date,kind="展会",title="东方Only",location="浙江省台州市",url="/event#1"):
    return f'<li><b><a href="{url}">{date}</a></b> <b>{kind}</b> {title} 于 {location} 举办</li>'

FIXTURE='<h2><span class="mw-headline">中国</span></h2><ul>'+item("2026年11月05日",url="/past")+item("2026年11月06日",url="/today")+item("2026年11月07日","聚会/展会",url="/tomorrow")+item("2026年11月07日","聚会",url="/party")+item("2026年11月08日",location="上海市",url="/shanghai")+item("2026年11月08日",location="上海市",url="/shanghai")+'</ul><h2><span class="mw-headline">日本</span></h2><ul>'+item("2026年11月07日",location="东京",url="/japan")+'</ul>'

class EventTests(unittest.IsolatedAsyncioTestCase):
    def test_real_structure_country_type_range_and_duplicates(self):
        parsed=events.parse_schedule(FIXTURE)
        selected=events.filter_events(parsed,today=datetime.date(2026,11,6),days=2)
        self.assertEqual([row['date'] for row in selected],['2026-11-06','2026-11-07','2026-11-08'])
        self.assertEqual([row['days_left'] for row in selected],[0,1,2])
        self.assertNotIn('东京',[row['location'] for row in selected])
        nearby=events.filter_events(parsed,today=datetime.date(2026,11,6),days=2,regions=['台州'])
        self.assertEqual(len(nearby),2)
        self.assertEqual(len(events.filter_events(parsed,today=datetime.date(2026,11,6),days=2,types=[])),4)
        self.assertEqual(len(events.filter_events(parsed,today=datetime.date(2026,11,6),days=2,limit=1)),1)

    def test_invalid_source_and_unsafe_link(self):
        with self.assertRaises(ValueError):events.parse_schedule('<html>Access denied</html>')
        bad='<h2><span class="mw-headline">中国</span></h2>'+item('2026年11月07日',url='javascript:bad()')
        with self.assertRaises(ValueError):events.parse_schedule(bad)

    async def test_cache_region_override_and_cross_day(self):
        h=namespace['Harness']();h.config={'touhou_event_regions':['台州'],'touhou_events_source':'thbwiki'};h._cache={};calls=[]
        clock={'today':datetime.date(2026,11,6)};old=namespace['china_today'];namespace['china_today']=lambda:clock['today']
        async def get_json(url):calls.append(url);return {'parse':{'text':FIXTURE}}
        h._get_json=get_json
        try:
            local=await h._touhou_events_data();self.assertEqual(len(local['items']),2)
            all_regions=await h._touhou_events_data('全国');self.assertEqual(len(all_regions['items']),3)
            empty=await h._touhou_events_data('宁波');self.assertEqual(empty['items'],[]);self.assertIsNone(empty['error'])
            self.assertEqual(h.config['touhou_event_regions'],['台州']);self.assertEqual(len(calls),1)
            clock['today']=datetime.date(2026,11,9)
            self.assertEqual((await h._touhou_events_data('全国'))['items'],[]);self.assertEqual(len(calls),1)
            self.assertIn('详情：https://thwiki.cc/today',h._touhou_events_text(local))
        finally:namespace['china_today']=old

    async def test_failure_is_distinct_from_empty_results(self):
        h=namespace['Harness']();h.config={'touhou_events_source':'thbwiki'};h._cache={}
        async def bad(url):raise TimeoutError()
        h._get_json=bad
        result=await h._touhou_events_data();self.assertTrue(result['error']);self.assertEqual(result['items'],[])
        self.assertIn('读取失败',h._touhou_events_text(result))


    def test_market_fandom_types_dates_and_details(self):
        html = """
        <main><article><a href="/example/%E8%8C%B6%E4%BC%9A"><img data-src="/posters/a.webp">
        <div><b>湖畔冬日茶会</b><p>中国-浙江省-台州市</p><time>2027年1月2日 - 1月3日 UTC+0800</time>
        <small>东方・即卖会・80 人</small></div></a></article>
        <div>另一场例会中国-上海市12月30日 UTC+0800东方・聚会・45 人</div>
        <div>迎新演出中国-上海市12月30日 UTC+0800东方・Live・40 人</div>
        <div>东方街区嘉年华中国-上海市12月31日 UTC+0800综合・即卖会・50 人</div>
        <div>已取消<div>取消的活动中国-浙江省-宁波市2027年1月2日 UTC+0800东方・即卖会・50 人</div></div>
        <div>冬日即卖会中国-浙江省-台州市2027年1月3日 UTC+0800蔚蓝档案・即卖会・50 人</div>
        </main>"""
        today=datetime.date(2026,12,29)
        rows=market.parse_market(html,today)
        self.assertEqual(len(rows),3)
        selected=events.filter_events(rows,today=today,regions=["浙江"])
        self.assertEqual(len(selected),1)
        self.assertEqual(selected[0]["date"],"2027-01-02")
        self.assertEqual(selected[0]["days_left"],4)
        self.assertEqual(selected[0]["display_url"],"https://touhou.market/example/茶会")
        self.assertEqual(selected[0]["market_poster"],"https://touhou.market/posters/a.webp")
        self.assertEqual(len(events.filter_events(rows,today=today,types=["聚会","LIVE"])),2)
        self.assertEqual(len(events.filter_events(rows,today=today,types=[])),3)

    def test_market_no_guessed_links_and_no_unsafe_images(self):
        today=datetime.date(2026,12,29)
        html="""<div><a href="javascript:bad()"><img src="http://127.0.0.1/a">冬日茶会</a>
        中国-浙江省-台州市 12月29日 UTC+0800 东方 ・ 聚会 ・ 25 人</div>
        <article><img src="https://touhou.market.example.org/a">春日茶会 CHN-330000-331000 12月29日 UTC+0800 东方・聚会・25 人</article>"""
        rows=market.parse_market(html,today)
        self.assertEqual(len(events.filter_events(rows,today=today,regions=["浙江"],types=[])),2)
        for row in rows:
            self.assertTrue(row["list_only"])
            self.assertEqual(row["url"],market.MARKET_URL)
            self.assertEqual(row["market_poster"],"")
        self.assertEqual(market.parse_market("<p>暂无近期活动</p>",today),[])
        with self.assertRaisesRegex(market.MarketError,"需要登录"):
            market.parse_market('<input type="password">',today)
        with self.assertRaisesRegex(market.MarketError,"限制访问"):
            market.parse_market('<title>Access Restricted</title>',today)
        with self.assertRaisesRegex(market.MarketError,"567"):
            market._check_response(567,market.MARKET_URL)

    async def test_denials_and_login_never_start_browser_or_retry(self):
        for status,location,word in [(567,"","567"),(302,"/login","需要登录"),(401,"","需要登录")]:
            session=MagicMock()
            response=session.get.return_value.__aenter__.return_value
            response.status=status
            response.headers={"Location":location}
            with patch.object(market,"_render_public_list",new_callable=AsyncMock) as render:
                with self.assertRaisesRegex(market.MarketError,word):
                    await market.fetch_market_events(session,datetime.date(2026,12,29),10,None)
                session.get.assert_called_once()
                render.assert_not_awaited()

    async def test_default_market_retains_empty_filters_and_caches(self):
        h=namespace["Harness"]();h.config={"touhou_events_source":"market"};h._cache={};h._http_session=MagicMock()
        h._get_json=AsyncMock(side_effect=AssertionError("unexpected fallback"))
        today=datetime.date(2026,12,29)
        rows=market.parse_market("<div>冬日茶会中国-浙江省-台州市12月30日 UTC+0800东方・即卖会・45 人</div>",today)
        fetch=AsyncMock(return_value=rows)
        with patch.dict(namespace,china_today=lambda:today,fetch_market_events=fetch):
            one,two=await asyncio.gather(h._touhou_events_data("浙江"),h._touhou_events_data("辽宁"))
            self.assertEqual(len(one["items"]),1)
            self.assertEqual(two["items"],[])
            self.assertIsNone(two["error"])
            self.assertEqual(one["source_name"],market.MARKET_NAME)
            self.assertIn(market.MARKET_URL,h._touhou_events_text(one))
            self.assertNotIn("THBWiki",h._touhou_events_text(one))
            self.assertEqual(fetch.await_count,2)
            h._get_json.assert_not_awaited()

    async def test_taizhou_later_listing(self):
        h=namespace["Harness"]()
        h.config={"touhou_event_types":["展会","聚会"]}
        today=datetime.date(2026,12,29)
        rows=market.parse_market("<article>台州THP04·山海台缘绘<p>中国-浙江省-台州市2027年2月11日 UTC+0800东方・聚会・80 人</p></article>",today,"https://dlcomic.com/")
        h._market_schedule=AsyncMock(side_effect=[[],rows])
        with patch.dict(namespace,china_today=lambda:today):
            result=await h._touhou_events_data("台州")
        self.assertEqual(result["items"][0]["days_left"],44)
        self.assertEqual(result["source_url"],"https://dlcomic.com/")

    async def test_partial_and_cancelled_archive(self):
        h=namespace["Harness"]()
        h.config={"touhou_event_types":["展会","聚会"],"touhou_events_source":"market"}
        today=datetime.date(2026,12,29)
        h._market_schedule=AsyncMock(return_value=[])
        with patch.dict(namespace,china_today=lambda:today):
            result=await h._touhou_events_data("台州")
            self.assertEqual(result["items"],[])
            self.assertIn("台州THP04",h._touhou_events_text(result))
            self.assertEqual(len(result["diagnostics"]),2)
            self.assertNotIn("archive_note",await h._touhou_events_data("全国"))
            h._market_schedule.return_value=market.parse_market("<div>已取消台州 THP04中国-浙江省-台州市2027年2月11日 UTC+0800东方・聚会・80 人</div>",today,include_cancelled=True)
            self.assertNotIn("archive_note",await h._touhou_events_data("台州"))
        with patch.dict(namespace,china_today=lambda:datetime.date(2027,2,12)):
            h._market_schedule.return_value=[]
            self.assertNotIn("archive_note",await h._touhou_events_data("台州"))

    async def test_regional_retry_and_cancelled_notice(self):
        h=namespace["Harness"]();h.config={"touhou_event_types":["展会","聚会"]};h._cache={}
        today=datetime.date(2026,12,29)
        rows=market.parse_market("<div>已取消宁波Only中国-浙江省-宁波市2027年1月2日 UTC+0800东方・即卖会・400 人</div>",today,include_cancelled=True)
        h._market_schedule=AsyncMock(return_value=rows)
        wiki='<h2><span class="mw-headline">中国</span></h2><ul>'+item("2027年1月3日",location="台州市")+item("2027年1月2日",title="宁波Only",location="宁波市",url="/x")+item("2027年1月2日",title="新年茶会",location="宁波市",url="/y")+'</ul>' 
        h._get_json=AsyncMock(return_value={"parse":{"text":wiki}})
        with patch.dict(namespace,china_today=lambda:today):
            self.assertFalse((await h._touhou_events_data())["items"])
            h._get_json.assert_not_awaited()
            result=await h._touhou_events_data("浙江")
            self.assertEqual([x["location"] for x in result["items"]],["宁波市","台州市"])
            self.assertIn("已取消",h._touhou_events_text(result))
            self.assertIn("THBWiki",result["source_name"])
            self.assertEqual([x["title"] for x in (await h._touhou_events_data("宁波"))["items"]], ["新年茶会"])

    async def test_access_denial_fallback_cooldown_and_market_only(self):
        h=namespace["Harness"]();h.config={};h._cache={};h._http_session=MagicMock()
        h._get_json=AsyncMock(return_value={"parse":{"text":FIXTURE}})
        fetch=AsyncMock(side_effect=market.MarketError("站点限制访问（HTTP 567）"))
        with patch.dict(namespace,china_today=lambda:datetime.date(2026,11,6),fetch_market_events=fetch):
            auto=await h._touhou_events_data()
            self.assertEqual(len(auto["items"]),3)
            self.assertIn("THBWiki",auto["source_name"])
            self.assertIn("567",auto["source_note"])
            h.config["touhou_events_source"]="market"
            only=await h._touhou_events_data()
            self.assertIn("567",only["error"])
            self.assertEqual(only["items"],[])
            fetch.assert_awaited_once()
            h._get_json.assert_awaited_once()

if __name__=='__main__':unittest.main()
