"""Run the built frontend in Edge against a local in-memory Tauri contract double."""

import json
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend/dist"
VERSION = json.loads((ROOT / "frontend/package.json").read_text())["version"]
MOCK = r"""
window.coverRequests=[]
window.discovery=[]
window.batches=0
const prefs={path:'D:\\Books',formats:['images'],images:3,tasks:2,tray:false,timeout:25,retries:2,theme:'auto',last:null}
let rows=['running','queued','paused','failed','done','done'].map((state,i)=>({
 key:'key'+i,aid:String(111+i),state,formats:['images','zip'],folder:'D:\\Books\\JM'+(111+i),created:'2026-01-12 13:00',title:['山海之间','远洋','风起时','归途','晚霞','树影'][i],count:[12,0,9,7,24,24][i],total:i===1?null:24,percent:[40,null,30,23,100,100][i],attempts:1,detail:'',speedBps:state==='running'?1280000:null
}))
window.__TAURI_INTERNALS__={
 metadata:{currentWindow:{label:'main'},currentWebview:{label:'main'}},transformCallback:()=>1,
 invoke:async(cmd,{method,params}={})=>{
 if(cmd==='benchmark')return false
 if(cmd==='watch')return
 if(cmd==='check_release')throw Error('offline test')
 if(cmd==='choose_directory')return 'E:\\选择目录'
 if(cmd==='clipboard_text')return 'JM0001,2'
 if(cmd!=='query')throw Error(cmd)
 if(method.startsWith('discover.')){
  window.discovery.push({method,...params})
  if(method==='discover.tags')return ['旅行','风景','海洋']
  if(method==='discover.categories')return [
   {name:'同人',slug:'doujin',subs:[{name:'图集',slug:'CG'}]},
   {name:'短篇',slug:'short',subs:[{name:'汉化',slug:'chinese'}]}
  ]
  if(method==='discover.cover')return 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=='
  if(method!=='discover.list')throw Error(method)
  const {period,mode,tag,page,category,sub}=params
  if(window.failNext){window.failNext=false;throw Error('模拟断网')}
  if(mode==='rank' && period==='day')return {items:[],total:0,pages:1}
  if(mode==='rank' && period==='month')await new Promise(resolve=>window.finishMonth=resolve)
  const prefix=mode==='random'?'推荐'+(++window.batches):mode==='tag'?tag:mode==='category'?(category==='short'?'短篇':'同人')+(sub==='CG'?'图集':sub==='chinese'?'汉化':''):period
  const items=['山海之间','远洋','风起时','归途','晚霞','树影','云上的城市','秋日来信'].map((title,i)=>({
   title:prefix+' · '+title,author:'演示作者',aid:String(301+i),category:'短篇',position:(page-1)*8+i+1
  }))
  return {items,total:16,pages:2}
 }
 if(method==='tasks.list'){
  let items=rows.filter(r=>(['all','history'].includes(params.view)||r.state===params.view)&&('JM'+r.aid+r.title).includes(params.q))
  return {items,total:items.length,page:0,counts:rows.reduce((c,r)=>{c[r.state]=(c[r.state]||0)+1;return c},{all:rows.length}),revision:1,issues:0,speedBps:rows.find(r=>r.state==='running')?.speedBps??null}
 }
 if(method==='tasks.add'){
  window.added=params
  return {added:['a','b'],skipped:[],errors:[]}
 }
 if(method==='preferences.get')return structuredClone(prefs)
 if(method==='preferences.set')return structuredClone(Object.assign(prefs,JSON.parse(JSON.stringify(params))))
 if(method==='cover.get'){
  window.coverRequests.push(params.key)
  return 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=='
 }
 if(method==='cache.info')return 0
 if(method==='tasks.action'){
  const {keys,op}=params
  for(const row of rows.filter(t=>keys.includes(t.key)))row.state=op==='pause'?'paused':'queued'
  return {ok:keys,processed:keys.length}
 }
 if(method==='deletion.preview'){
  window.keys=params.keys
  return {token:'selection',items:rows.filter(r=>keys.includes(r.key)).map(r=>({
   ...r,legacy:r.key==='key5' && params.includeFiles,warning:'',
   files:params.includeFiles?(r.key==='key0'?6:1):null,
   sample:params.includeFiles?(r.key==='key0'?['1.png','2.png','3.png','4.png','5.png']:['JM'+r.aid+'.zip']):[]
  }))}
 }
 if(method==='deletion.files' && params.token==='selection' && params.key==='key0' && params.offset===5)return ['6.png']
 if(method==='deletion.confirm'){
  window.deleted=params.deleteFiles
  rows=rows.filter(r=>!keys.includes(r.key))
  return {ok:keys,errors:[]}
 }
 throw Error(method)
 }}
"""
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", headless=True)
    for w, h, dpr in [
        (1200, 800, 1),
        (820, 560, 1.5),
        (960, 650, 1.25),
        (1536, 864, 2),
        (1024, 640, 1.75),
        (1920, 1080, 2),
    ]:
        page = browser.new_page(
            viewport={"width": w, "height": h},
            device_scale_factor=dpr,
            color_scheme="light",
        )
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def route(req):
            url = urlparse(req.request.url)
            if url.hostname != "tauri.localhost":
                errors.append(req.request.url)
                return req.abort()
            path = DIST / (url.path.strip("/") or "index.html")
            if not path.resolve().is_relative_to(DIST) or not path.is_file():
                return req.abort()
            req.fulfill(path=path)

        page.route("**/*", route)
        page.add_init_script(MOCK)
        page.goto("https://tauri.localhost/")

        def screenshot(name):
            page.screenshot(
                path=str(ROOT / "build" / f"screen-{w}-{name}.png"), scale="css"
            )

        def check():
            bad = page.evaluate(
                """Array.from(document.querySelectorAll('header,main,aside,.bar,.grid,.ops,.dlgfoot,dialog[open],footer')).filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>[e.tagName,e.className,e.scrollWidth-e.clientWidth])"""
            )
            assert not bad, bad
            assert not errors, errors

        def click(t):
            page.get_by_role("button", name=t, exact=True).last.click()

        try:
            page.locator(".row").first.wait_for()
            check()
            screenshot("list")
            assert not page.locator(".cover").count()
            assert page.evaluate("window.coverRequests") == []
            assert page.evaluate("window.discovery") == []
            page.locator(".create").click()
            page.fill("#ids", "JM987")
            click("取消")
            page.get_by_title("发现", exact=True).click()
            page.get_by_text("week · 山海之间").wait_for()
            assert not page.locator(".cover").count()
            assert page.evaluate("window.discovery.length") == 1
            click("显示封面")
            page.locator(".album img.cover").first.wait_for()
            click("隐藏封面")
            page.get_by_title("下一页", exact=True).click()
            page.locator(".position", has_text="9").first.wait_for()
            page.get_by_title("上一页", exact=True).click()
            click("日排行")
            page.get_by_text("该榜单暂无作品", exact=False).wait_for()
            click("月排行")
            page.wait_for_function("!!window.finishMonth")
            click("总排行")
            page.get_by_text("all · 山海之间").wait_for()
            page.evaluate("window.finishMonth()")
            page.wait_for_timeout(50)
            assert page.get_by_text("all · 山海之间").is_visible()
            click("分类排行")
            page.get_by_label("副分类", exact=True).select_option("CG")
            page.get_by_text("同人图集 · 山海之间").wait_for()
            page.get_by_label("主分类", exact=True).select_option("short")
            page.get_by_text("短篇 · 山海之间").wait_for()
            assert page.get_by_label("副分类", exact=True).input_value() == ""
            click("周排行")
            page.get_by_label("副分类", exact=True).select_option("chinese")
            page.get_by_text("短篇汉化 · 山海之间").wait_for()
            check()
            screenshot("discover")
            page.keyboard.press("Control+f")
            page.get_by_label("搜索标签").fill("旅")
            assert page.locator(".tag-list button").count() == 1
            page.locator(".tag-list button").click()
            page.get_by_text("旅行 · 山海之间").wait_for()
            click("返回热门标签")
            page.get_by_label("搜索标签").fill("任意标签")
            page.keyboard.press("Enter")
            page.get_by_text("任意标签 · 山海之间").wait_for()
            page.evaluate("window.failNext=true")
            click("随机推荐")
            page.get_by_text("模拟断网", exact=False).wait_for()
            click("重试")
            page.get_by_text("推荐1 · 山海之间").wait_for()
            click("换一批")
            page.get_by_text("推荐2 · 山海之间").wait_for()
            click("下载 JM301")
            assert page.input_value("#ids") == "JM301"
            click("取消")
            page.locator(".create").click()
            assert page.input_value("#ids") == "JM987"
            click("取消")
            page.get_by_label("选择 JM301", exact=True).check()
            page.get_by_label("选择 JM302", exact=True).check()
            page.locator(".results-head .link").click()
            assert page.input_value("#ids") == "JM301\nJM302"
            click("加入下载队列")
            page.wait_for_function("window.added?.text === 'JM301\\nJM302'")
            page.get_by_title("全部任务", exact=True).click()
            page.reload()
            page.locator(".row").first.wait_for()
            click("显示封面")
            page.wait_for_function("document.querySelector('.row img.cover')?.naturalWidth === 1")
            assert "key1" not in page.evaluate("window.coverRequests")
            check()
            page.get_by_title("下载历史").click()
            page.locator(".path", has_text="2026-01-12").first.wait_for()
            assert page.locator("img.cover").count() > 0
            click("隐藏封面")
            assert not page.locator(".cover").count()
            requests = page.evaluate("window.coverRequests")
            page.get_by_title("全部任务").click()
            page.locator(".path", has_text="Books").first.wait_for()
            assert page.evaluate("window.coverRequests") == requests
            click("显示封面")
            page.locator("img.cover").first.wait_for()
            page.reload()
            page.locator(".row").first.wait_for()
            assert not page.locator(".cover").count()
            assert page.evaluate("window.coverRequests") == []
            page.keyboard.press("Control+f")
            page.locator(".search input").fill("112")
            page.wait_for_function("document.querySelectorAll('.row').length===1")
            page.locator(".search input").fill("")
            page.wait_for_function("document.querySelectorAll('.row').length===6")
            page.emulate_media(color_scheme="dark")
            page.wait_for_function(
                "document.documentElement.classList.contains('dark')"
            )
            screenshot("dark")
            page.emulate_media(color_scheme="light")
            page.wait_for_function(
                "!document.documentElement.classList.contains('dark')"
            )
            page.locator(".create").click()
            click("粘贴")
            page.wait_for_function("document.getElementById('ids').value==='JM0001,2'")
            page.fill("#ids", "JM0001 1 2 invalid")
            assert page.get_by_role("button", name="加入下载队列").is_disabled()
            page.fill("#ids", "JM0001 1 2")
            click("浏览")
            page.locator("dialog[open] .formats input").nth(1).check()
            check()
            page.keyboard.press("Control+Enter")
            page.wait_for_function("window.added?.formats.length===2")
            assert page.evaluate("window.added.path") == "E:\\选择目录"
            page.locator(".ops [title=暂停]").first.click()
            page.locator(".ops [title=继续]").first.click()
            page.locator(".ops [title=重试]").first.click()
            page.locator(".ops .detailBtn").last.click()
            click("删除")
            page.locator("#deleteInfo").wait_for()
            assert not page.locator(".deleteChoice input").is_checked()
            local = page.locator(".deleteChoice input")
            remove = page.get_by_role("button", name="删除记录及本地文件")
            local.check()
            page.get_by_text("JM116.zip", exact=True).wait_for()
            assert page.locator('dialog[open] input[type="checkbox"]').count() == 1
            assert remove.is_enabled()
            screenshot("legacy")
            local.uncheck()
            assert not page.locator(".file-list").count()
            if w in (960, 1024, 1920):
                local.check()
                click("删除记录及本地文件")
                page.wait_for_function("window.deleted===true")
            else:
                click("仅删除记录")
                page.wait_for_function("window.deleted===false")
            page.locator(".head input").check()
            click("批量删除")
            page.locator(".deleteChoice input").check()
            page.locator(".deleteItem .link").click()
            page.get_by_text("6.png", exact=True).wait_for()
            check()
            screenshot("delete")
            page.keyboard.press("Escape")
            click("批量删除")
            assert not page.locator(".deleteChoice input").is_checked()
            if w in (960, 1024, 1920):
                click("仅删除记录")
                page.wait_for_function("window.deleted===false")
            else:
                page.locator(".deleteChoice input").check()
                click("删除记录及本地文件")
                page.wait_for_function("window.deleted===true")
            page.get_by_title("设置中心").click()
            page.locator("dialog[open] .two").wait_for()
            screenshot("settings")
            check()
            click("关于")
            page.get_by_role("heading", name=f"JMComicDownload {VERSION}", exact=True).wait_for()
            click("检查更新")
            page.get_by_text("检查失败", exact=False).wait_for()
            click("系统与缓存")
            page.locator("dialog[open] select").select_option("moon")
            click("保存设置")
            page.wait_for_function(
                "document.documentElement.classList.contains('dark')"
            )
            check()
            print(w, h, dpr, "OK")
        except Exception:
            print("JS errors", errors)
            screenshot("error")
            raise
        page.close()
    browser.close()
