import json, urllib.request
import websocket  # websocket-client

COOKIES = "C:/Users/Steve/Documents/ChatGPT/hackthon/zhs-automation/.zhs/cookies.json"
rows = json.load(open(COOKIES, encoding="utf-8"))

ver = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=10))
ws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=20)

params = []
for r in rows:
    domain = r.get("domain") or ".zhihuishu.com"
    params.append({
        "name": r["name"], "value": r["value"], "domain": domain,
        "path": r.get("path") or "/", "secure": True,
        "httpOnly": False, "sameSite": "None",
    })
ws.send(json.dumps({"id": 1, "method": "Storage.setCookies", "params": {"cookies": params}}))
print("setCookies ->", json.loads(ws.recv()))
ws.send(json.dumps({"id": 2, "method": "Storage.getCookies", "params": {}}))
res = json.loads(ws.recv())
got = [(c["name"], c["domain"]) for c in res["result"]["cookies"]]
print("stored:", got)
ws.close()
