"use strict";
const $=id=>document.getElementById(id);
const themes={reimu:"博丽灵梦",chino:"香风智乃",auto:"昼夜自动切换",night:"智乃星夜",murasame:"丛雨",plain:"文字日报"};
const parts={calendar:"日历与黄历",news:"每日新闻",anime:"今日番剧",touhou:"东方资讯",touhou_events:"东方漫展",hotlists:"各站热榜"};
const switches={features:{report_as_image:"图片日报",show_omikuji:"每日御神签",anime_covers:"番剧封面",touhou_event_covers:"漫展海报",ai_comment_enabled:"AI 角色点评"},artConfig:{ai_portrait_enabled:"启用 AI 生成",holiday_art_enabled:"节日限定立绘",rotate_portrait:"日常立绘轮换"},schedule:{push_enabled:"定时推送"}};
let state,draft,tab="home",busy=false,dragged,poll;
const demo=window.DESK_SAMPLE;
function el(tag,text,cls){let n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function note(text=""){$("notice").textContent=text}
function row(root,...items){const r=el("div",undefined,"row");r.append(...items);$(root).append(r);return r}
function btn(text,fn,cls){const b=el("button",text,cls);b.onclick=fn;return b}
async function api(op,body={}){
 if(demo)return demo(op,body);
 const sdk=window.AstrBotPluginView;
 if(!sdk)throw Error("请在 AstrBot 插件页面打开博丽日报台。");
 await sdk.ready();
 const result=await (op==="read"?sdk.apiGet("desk"):sdk.apiPost("desk",{op,...body}));
 if(!result||result.status==="error")throw Error(result?.message||"未收到插件响应。");
 return result.data??result
}
function dirty(){return Object.keys(draft).filter(k=>JSON.stringify(draft[k])!==JSON.stringify(state.settings[k]))}
function cloudMode(){return ["cloud","auto","cloud_first"].includes(draft.portrait_mode)}
function updated(){
 const gallery=draft.portrait_mode==="gallery",online=cloudMode();
 $("online").hidden=!online;$("extra").hidden=gallery;
 const profile=(state.profiles||[]).find(p=>p[0]===draft.portrait_profile);
 $("provider").textContent=profile?"接口 · "+profile[2]+"　默认模型 · "+profile[3]:"请先在博丽绘图台配置并启用云端图片方案。";
 const ai=$("artConfig").querySelector("input");if(ai)ai.disabled=gallery;
 $("drawStatus").textContent=state.drawing?"正在排队或绘图，完成后自动更新。":gallery?"仅使用内置立绘，不调用绘图服务。":"仅支持灵梦和智乃日间主题。失败时使用本地图片。"+(draft.portrait_mode==="auto"?"本地失败后尝试一次所选云端方案。":draft.portrait_mode==="cloud_first"?"先尝试所选云端方案，失败后调用一次本地 ComfyUI。":"");
 const count=dirty().length;
 $("savebar").hidden=!count;$("dirty").textContent=count+" 项未保存";
 $("save").disabled=busy;$("draw").disabled=busy||gallery||(online&&!profile)||state.drawing||!!count||!draft.ai_portrait_enabled;
 $("preview").disabled=busy||!!count;planControls();
}
async function run(fn){
 if(busy)return;
 busy=true;note();$("reload").disabled=true;
 if(state)updated();
 try{await fn()}catch(e){note(e.message||"操作未完成。")}finally{busy=false;$("reload").disabled=false;if(state)updated()}
}
function accept(s){
 if(!s?.settings)throw Error("读取失败，请确认日报插件已加载。");
 state=s;draft=structuredClone(s.settings);
 $("mode").textContent=demo?"离线演示":"已连接";
 $("mode").style.color=demo?"#955226":"";
 document.querySelector("main").hidden=false;
 const profiles=s.profiles||[],select=$("portrait_profile");select.replaceChildren();
 for(const [id,title,kind,model] of profiles)select.add(new Option(title+" · "+model,id));
 if(!profiles.some(p=>p[0]===draft.portrait_profile))select.add(new Option("未配置或不可用",draft.portrait_profile));
 for(const k of ["touhou_events_source","portrait_mode","portrait_profile","portrait_prompt","portrait_model","report_title","report_theme","push_interval","push_time","push_group_ids"]){
  $(k).value=k==="push_group_ids"?draft[k].join("\n"):draft[k]
 }
 for(const [id,items] of Object.entries(switches)){
  $(id).replaceChildren();
  for(const [k,label] of Object.entries(items)){
   const node=el("label",label,"row");node.append(toggle(k,label));$(id).append(node)
  }
 }
 order();display();updated();watch();loadArt()
}
function toggle(k,label){
 const t=el("input");t.type="checkbox";t.checked=!!draft[k];t.setAttribute("aria-label",label);
 t.onchange=()=>{draft[k]=t.checked;updated()};return t
}
function move(from,to){
 if(to<0||to>=draft.section_order.length||from===to)return;
 const a=draft.section_order;a.splice(to,0,a.splice(from,1)[0]);order();updated()
}
function order(){
 $("order").replaceChildren();
 draft.section_order.forEach((k,i)=>{
  const up=btn("↑",()=>move(i,i-1),"arrow"),down=btn("↓",()=>move(i,i+1),"arrow");
  up.disabled=!i;down.disabled=i===draft.section_order.length-1;
  up.setAttribute("aria-label","上移"+parts[k]);down.setAttribute("aria-label","下移"+parts[k]);
  const r=row("order",el("span","⠿","grip"),el("span",parts[k]),up,down,toggle("show_"+k,parts[k]));
  r.classList.add("sort");r.draggable=true;
  r.ondragstart=e=>{dragged=i;e.dataTransfer.setData("text/plain",k)};
  r.ondragover=e=>{e.preventDefault();r.classList.add("over")};r.ondragleave=()=>r.classList.remove("over");
  r.ondragend=()=>{dragged=undefined;order()};
  r.ondrop=e=>{e.preventDefault();if(Number.isInteger(dragged))move(dragged,i);dragged=undefined}
 })
}
function display(){
 const s=state,c=s.settings,j=s.jobs;
 $("date").textContent=s.day.replaceAll("-"," / ")+"　·　"+(demo?"演示数据":"服务器日期");
 $("title").textContent=c.report_title||(s.theme==="reimu"?"灵梦的神社日报":"智乃的今日日报");
 $("summary").textContent=!c.push_enabled?"定时推送已关闭":!s.targets?"尚未配置有效推送目标":!j.report?"推送任务未启动，请检查插件日志":"下次推送 "+j.report+"，共 "+s.targets+" 个订阅会话。";
 $("stats").replaceChildren();
 for(const [label,value] of [["当前主题",themes[s.theme]||s.theme],["每日推送",c.push_enabled?c.push_time:"关闭"],["有效订阅",s.targets+" 个"],["AI 立绘",s.drawing?"生成中":c.portrait_mode==="gallery"?"本地图库":c.ai_portrait_enabled?({auto:"本地优先",cloud_first:"云端优先",cloud:"云端",local:"本地"})[c.portrait_mode]:"已关闭"]]){
  const m=el("div",label,"metric");m.append(el("strong",value));$("stats").append(m)
 }
 for(const id of ["included","agenda","history","sources","tasks"])$(id).replaceChildren();
 c.section_order.forEach((k,i)=>row("included",el("span",String(i+1).padStart(2,"0"),"rank"),el("span",parts[k]),el("em",c["show_"+k]?"显示":"隐藏",c["show_"+k]?"":"off")));
 for(const [name,value] of [["立绘预生成",j.portrait||"未安排"],["日报推送",j.report||"未安排"],["备用立绘",c.holiday_art_enabled?"节日 / 日常":"日常"],["AI 新闻点评",c.ai_comment_enabled?"开启":"关闭"]])
 row("agenda",el("span",name),el("b",value));
 $("platforms").textContent="可用平台："+(s.platforms.join("、")||"暂无")+"。"+s.warnings.join(" ");
 $("drawStatus").textContent=s.drawing?"正在排队或绘图，完成后自动更新。":"生成失败会使用本地图片。仅支持灵梦和智乃日间主题，重绘会占用本地 GPU。";
 for(const file of s.files)$("history").append(btn(file.replace("reimu","灵梦").replace("chino","智乃").replace(".png",""),()=>run(async()=>{
  const result=await api("image",{file});const img=el("img");img.src=result.image;img.alt=file;modal(file,img)
 })));
 if(!s.files.length)$("history").append(el("p","暂无已缓存的 AI 立绘。"));
 for(const [k,status,at] of s.sources)row("sources",el("span",parts[k]||k.replace("hotlists_","热榜 #")),el("small",at),el("em",status,status==="正常"?"":"off"));
 if(!s.sources.length)$("sources").append(el("p","本次加载后还没有抓取记录。"));
 for(const [at,who,seconds,status] of [...s.history].reverse())row("tasks",el("span",themes[who]),el("small",at+" · "+seconds+" 秒"),el("b",status));
 if(!s.history.length)$("tasks").append(el("p","暂无绘图记录。"));
}
function watch(){
 clearTimeout(poll);
 if(state.drawing)poll=setTimeout(async()=>{
  if(busy){watch();return}
  try{const s=await api("read");if(!dirty().length&&!busy)accept(s);else{for(const k of ["files","drawing","history","plan"])state[k]=s[k];display();updated();watch();loadArt()}}
  catch(e){note("自动刷新失败，请重新读取。")}
 },4000)
}
function ask(message){
 return new Promise(resolve=>{
  const d=el("dialog"),box=el("div");
  box.style.cssText="padding:24px;max-width:360px;line-height:1.7";
  box.append(el("p",message),btn("取消",()=>d.close()),btn("确认",()=>d.close("yes"),"primary"));
  d.style.width="fit-content";d.append(box);document.body.append(d);
  d.onclose=()=>{d.remove();resolve(d.returnValue==="yes")};d.showModal()
 })
}
function modal(title,node){$("body").replaceChildren(node);$("dialogTitle").textContent=title;$("dialog").showModal()}
$("close").onclick=()=>$("dialog").close();
function section(id){
 tab=id;for(const s of document.querySelectorAll("main>section"))s.hidden=s.id!==id;
 for(const b of document.querySelectorAll("nav button"))b.classList.toggle("active",b.dataset.tab===id);
 if(id==="art"&&state)loadArt();
 if(state)note(dirty().length?"请保存或放弃修改后再预览、重绘。":"")
}
for(const b of document.querySelectorAll("[data-tab]"))b.onclick=()=>section(b.dataset.tab);
for(const [k,title] of Object.entries(themes))$("report_theme").add(new Option(title,k));
for(const key of ["touhou_events_source","portrait_mode","portrait_profile","portrait_prompt","portrait_model","report_theme","report_title","push_time","push_interval","push_group_ids"]){
 $(key).oninput=()=>{draft[key]=key==="push_interval"?Number($(key).value):key==="push_group_ids"?$(key).value.split(/[,，\s]+/).filter(Boolean):$(key).value;updated()}
}
$("save").onclick=()=>run(async()=>{
 for(const k of ["push_time","push_interval"])if(!$(k).reportValidity())return;
 const changes=Object.fromEntries(dirty().map(k=>[k,draft[k]]));
 if((changes.push_group_ids||changes.push_enabled===true)&&draft.push_enabled&&!await ask("保存后将按 "+draft.push_time+" 每日推送到配置的订阅会话。确认保存？"))return;
 if(!demo&&cloudMode()&&draft.ai_portrait_enabled&&dirty().some(k=>k.startsWith("portrait_")||k==="ai_portrait_enabled")&&!await ask("保存后，定时任务及日报请求可能将立绘提示词发送至所选云端并产生费用。确认启用？"))return;
 accept(await api("save",{changes,revision:state.revision}));note(demo?"演示修改只在当前页面生效。":"已保存，下一份日报将使用新设置。")
});
$("discard").onclick=()=>{accept(state);note()};
$("reload").onclick=()=>run(async()=>{
 if(state&&dirty().length&&!await ask("重新读取将丢弃尚未保存的修改。继续吗？"))return;
 loaded="";accept(await api("read"))
});
$("preview").onclick=()=>run(async()=>{
 if(!demo&&!await ask("使用已保存设置生成预览。会读取数据源，已启用的翻译和 AI 点评可能消耗模型额度。不会发消息或启动绘图。"))return;
 note("正在生成预览…");
 const r=await api("preview");note();
 if(r.image){const img=el("img");img.src=r.image;modal("排版示例 · 静态样图",img);return}
 const f=el("iframe");f.setAttribute("sandbox","");f.title="日报预览";f.srcdoc='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'+r.html;
 modal("今日预览 · 未发送",f)
});
let chosen="",requestNo=0,seen="",loaded="";
const selectedDay=()=>state?.plan?.find(p=>p.date===chosen);
const missingDays=()=>state.plan.slice(1).filter(p=>!p.saved&&!p.token).map(p=>p.date);
function artBody(p){return {revision:state.revision,date:p.date,role:p.role,token:p.token}}
function planControls(){
 const days=state.plan||[];
 if(!selectedDay())chosen=days[0]?.date||"";
 const p=selectedDay(),disabled=$("draw").disabled;
 $("planner").hidden=!p;
 $("draw").disabled=disabled||!p;
 $("week").disabled=disabled||!p||!missingDays().length;
 $("adopt").disabled=disabled||!seen||seen!==p?.token;
 if(!p){loaded="";$("drawStatus").textContent="请切换到灵梦或智乃日间主题查看立绘。";return}
 $("week").textContent="提前生成未来 7 天 · "+missingDays().length+" 张";
 $("draw").textContent=state.drawing?"生成中…":p.token?"重新生成候选图":"生成候选图";
 $("dates").replaceChildren();
 days.forEach((d,i)=>{
  const b=btn((i===0?"今天":i===1?"明天":d.date.slice(5).replace("-","/"))+(d.token?" · 待选":d.saved?" ✓":""),()=>{chosen=d.date;seen="";updated();loadArt()});
  b.classList.toggle("picked",d===p);b.disabled=busy;$("dates").append(b)
 });
 const profile=state.profiles?.find(x=>x[0]===state.settings.portrait_profile);
 const model=state.settings.portrait_model||profile?.[3]||"未配置";
 const local="ComfyUI · 鬼针草-极速";
 const mode=state.settings.portrait_mode;
 $("planTitle").textContent=p.date+"　"+themes[p.role]+" · "+(p.holiday||"日常");
 $("planModel").textContent=state.settings.ai_portrait_enabled?({local,cloud:model,auto:local+" → "+model,cloud_first:model+" → "+local,gallery:"仅本地图库"})[mode]:"AI 已关闭";
 $("words").textContent=p.prompt;
}
function headerFrame(html){
 const box=el("div",undefined,"crop"),f=el("iframe");
 f.setAttribute("sandbox","");f.title="日报页眉效果";
 f.srcdoc='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'">'+html;
 box.append(f);return box
}
function showArt(where,html,image){
 const root=$(where);root.replaceChildren();
 if(html)root.append(headerFrame(html));
 if(image){
  const b=btn("查看立绘大图",()=>{const img=el("img");img.src=image;modal(chosen+" · 立绘",img)});
  if(!html){const img=el("img");img.src=image;root.append(img)}
  root.append(b)
 }
}
async function loadArt(){
 const p=selectedDay();
 if(!p||tab!=="art")return;
 const key=JSON.stringify([p.role,p.date,p.token,p.saved,state.revision]);
 if(loaded===key)return;
 loaded=key;
 const id=++requestNo;
 seen="";$("adopt").disabled=true;$("compare").hidden=true;
 $("original").textContent="正在读取已保存的立绘…";
 try{
  const r=await api("art",artBody(p));
  if(id!==requestNo)return;
  showArt("original",r.current,r.image);
  $("source").textContent=r.image?"当前 · 已采用的 AI 立绘":"当前 · 本地图库";
  if(r.candidate){
   seen=r.token;$("compare").hidden=false;showArt("candidate",r.effect,r.candidate);
   $("adopt").disabled=$("draw").disabled||seen!==p.token
  }
 }catch(e){if(id===requestNo){loaded="";$("original").textContent=e.message}}
}
function generate(week){return run(async()=>{
 const p=selectedDay(),dates=week?missingDays():[p.date];
 const cost=cloudMode()?"每个日期最多尝试一次云端方案，可能计费。":"将使用本地 GPU。";
 if(!demo&&!await ask(dates.join("、")+"，共 "+dates.length+" 张。"+$("planModel").textContent+"。"+cost+"生成成功后仅更新候选图，须逐张采用。继续吗？"))return;
 accept(await api(week?"week":"draw",{...artBody(p),dates}));
 note(demo?"离线演示，不调用绘图服务。":"已提交，完成后请切换日期查看候选图。")
})}
$("draw").onclick=()=>generate(false);
$("week").onclick=()=>generate(true);
$("adopt").onclick=()=>run(async()=>{
 const p=selectedDay();
 if(!demo&&!await ask("采用 "+p.date+" 的候选图？将替换该日正式立绘，不发送消息。"))return;
 accept(await api("adopt",{...artBody(p),token:seen}));note("已采用 "+p.date+" 的立绘。")
});

section("home");$("reload").click();
