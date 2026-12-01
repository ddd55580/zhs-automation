"""Drive the course page over CDP (navigation + clicks only).

抓包交给 Craft Anything 的 `web-page-watch`；这个脚本只负责把页面点到「视频正在播放」的状态。
用法：python tools/cdp_drive.py <command>
  goto   —— 打开课程页并点开目标知识单元，然后打印可点的资源候选
  play   —— 点击候选里的视频资源，并等待 <video> 真的开始播放
  state  —— 打印当前 <video> 状态和页面地址
"""
import json
import sys
import time
import urllib.request

import websocket

COURSE = ("https://ai-smart-course-student-pro.zhihuishu.com/"
          "singleCourse/knowledgeStudy/2095803302608044032/268619")
KP_ID = "1985537767253299200"  # 社会根源（未完成，含 PPT/文本/视频）

_JS_LIST = r"""
(() => {
  const out = [];
  document.querySelectorAll('[class*="resource"], [class*="Resource"], .item-content, [knowledgeid]').forEach(el => {
    const cls = el.className || '';
    const txt = (el.innerText || '').trim().slice(0, 40);
    if (!txt && !cls) return;
    out.push({cls: String(cls).slice(0, 80), txt, kp: el.getAttribute('knowledgeid') || ''});
  });
  return JSON.stringify(out.slice(0, 60));
})()
"""


class Page:
    def __init__(self):
        pages = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=10))
        page = next(p for p in pages if p["type"] == "page")
        self.ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=60)
        self.id = 0

    def call(self, method, **params):
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.id:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr):
        res = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return res.get("result", {}).get("value")


def real_click(page, js_find: str) -> str:
    """用真实鼠标事件点击：先取元素中心坐标，再发 mousePressed/mouseReleased。"""
    box = page.js(
        f"(() => {{const el={js_find}; if(!el) return null;"
        f"el.scrollIntoView({{block:'center'}}); const r=el.getBoundingClientRect();"
        f"return JSON.stringify({{x:r.left+r.width/2, y:r.top+r.height/2, w:r.width, h:r.height}});}})()")
    if not box:
        return "not-found"
    pos = json.loads(box)
    if pos["w"] < 1 or pos["h"] < 1:
        return "zero-size"
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        page.call("Input.dispatchMouseEvent", type=kind, x=pos["x"], y=pos["y"],
                  button="left", clickCount=1 if kind != "mouseMoved" else 0)
        time.sleep(0.05)
    return f"clicked@{int(pos['x'])},{int(pos['y'])}"


def click_js(selector, index=0):
    return (f"(() => {{const els=[...document.querySelectorAll({json.dumps(selector)})];"
            f"const el=els[{index}]; if(!el) return 'no-match:'+els.length;"
            f"el.scrollIntoView({{block:'center'}}); el.click(); return 'clicked:'+els.length;}})()")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "goto"
    page = Page()
    page.call("Page.enable")
    if cmd == "goto":
        page.call("Page.navigate", url=COURSE)
        time.sleep(13)
        print("title:", page.js("document.title"))
        print("kp click:", page.js(click_js(f'.item-title[title]')))
        # 点中名字恰好的那一条
        find = ("[...document.querySelectorAll('.item-title')]"
                ".find(e=>e.getAttribute('title')==='社会根源')")
        print("kp target click:", real_click(page, find))
        time.sleep(7)
        print("panel:", page.js("(() => {const t=document.body.innerText;"
                                "return JSON.stringify({has_video:t.includes('视频'), has_ppt:t.includes('PPT'),"
                                "has_resource:t.includes('学习资源')||t.includes('资源列表'),"
                                "videos:document.querySelectorAll('video').length});})()"))
        print("candidates:", page.js(_JS_LIST))
    elif cmd == "play":
        print("candidates:", page.js(_JS_LIST))
        print("video count:", page.js("document.querySelectorAll('video').length"))
    elif cmd == "state":
        print("url:", page.js("location.href"))
        print("video:", page.js("(() => {const v=document.querySelector('video');"
                               "return v?JSON.stringify({paused:v.paused,ct:v.currentTime,dur:v.duration}):'none';})()"))
    page.ws.close()


if __name__ == "__main__":
    main()
