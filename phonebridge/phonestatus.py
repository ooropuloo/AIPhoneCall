#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""phonestatus.py — AI 代打電話的即時狀態（唯讀）HTTP 服務，給鋁盤韌體與手機看。

  GET /status  -> JSON（契約如下，欄位名不要改；鋁盤韌體照這個做）
  GET /        -> 手機可看的大字頁（每秒 fetch /status）

  {"v":1,"active":true,"idx":2,"total":3,"name":"第2家","state":"idle|dialing|ringing|talking|ended|done",
   "outcome":"booked|full|alt_rejected|no_answer|other|null",
   "history":[{"name":"第1家","outcome":"full"}],
   "lines":[{"who":"them","text":"..."},{"who":"ai","text":"..."}],
   "result":"已訂 19:30 4位","updated":1797330000}

資料來源：phonecall.py 在通話中原子寫出的 ~/phonebridge/status.json。
- state=done 保留 DONE_KEEP 秒，之後回 idle／active=false。
- 寫入者程序已不在（當掉）且不是 done -> 回 idle。
沒有寫入功能、不讀任何 key。只用標準庫（Python 3.9）。
用法：python3 phonestatus.py [--port 8790] [--bind 0.0.0.0]
"""
import argparse
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.environ.get("PHONEBRIDGE_HOME") or os.path.expanduser("~/phonebridge")
STATUS_PATH = os.path.join(HOME, "status.json")
DONE_KEEP = 120
KEYS = ("v", "active", "idx", "total", "name", "state", "outcome", "history", "lines", "result", "updated")


def idle(updated=None):
    return {"v": 1, "active": False, "idx": 0, "total": 0, "name": None, "state": "idle", "outcome": None,
            "history": [], "lines": [], "result": None, "updated": int(updated or time.time())}


def pid_alive(pid):
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.path.isdir("/proc"):
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                return b"phonecall.py" in f.read()
        except Exception:
            return False
    return True


def current():
    try:
        with open(STATUS_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return idle()
    now = time.time()
    st = d.get("state")
    if st == "done":
        if now - float(d.get("updated") or 0) > DONE_KEEP:
            return idle()
    elif st != "idle" and not pid_alive(d.get("pid")):
        return idle()
    out = {k: d.get(k) for k in KEYS}
    out["v"] = 1
    out["lines"] = [{"who": x.get("who"), "text": str(x.get("text") or "")[:40]} for x in (d.get("lines") or [])[-3:]]
    out["history"] = [{"name": h.get("name"), "outcome": h.get("outcome")} for h in (d.get("history") or [])]
    return out


PAGE = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI 代打電話</title>
<style>
body{margin:0;background:#0b0f14;color:#e8eef5;font-family:system-ui,"Noto Sans TC",sans-serif;padding:18px}
#top{font-size:20px;color:#8aa0b5}
#name{font-size:42px;font-weight:700;margin:6px 0}
#state{display:inline-block;font-size:30px;font-weight:700;padding:4px 16px;border-radius:12px;background:#24313f}
.talking{background:#1f7a46!important}.ringing,.dialing{background:#8a6d12!important}
.done{background:#2d5fa8!important}.ended{background:#4a4f57!important}
#lines{margin-top:18px}
.l{font-size:24px;margin:8px 0;padding:10px 14px;border-radius:12px;max-width:92%}
.them{background:#1c2733}.ai{background:#17384f;margin-left:auto;text-align:right}
#hist{margin-top:14px;font-size:20px;color:#b9c7d6}
#result{margin-top:18px;font-size:36px;font-weight:700;color:#ffd166}
#upd{margin-top:20px;font-size:14px;color:#5d7186}
</style></head><body>
<div id="top">AI 代打電話</div>
<div id="name">—</div>
<div id="state" class="idle">待命</div>
<div id="lines"></div>
<div id="hist"></div>
<div id="result"></div>
<div id="upd"></div>
<script>
const ST={idle:"待命",dialing:"撥號中",ringing:"響鈴中",talking:"通話中",ended:"這家結束",done:"全部完成"};
const OC={booked:"訂到了",full:"客滿",alt_rejected:"時段不合",no_answer:"沒人接",other:"其他"};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
async function tick(){
  try{
    const r=await fetch("/status",{cache:"no-store"});const d=await r.json();
    document.getElementById("top").textContent="AI 代打電話"+(d.total?"　第 "+d.idx+"／"+d.total+" 家":"");
    document.getElementById("name").textContent=d.name||"—";
    const s=document.getElementById("state");s.textContent=ST[d.state]||d.state;s.className=d.state;
    document.getElementById("lines").innerHTML=(d.lines||[]).map(x=>'<div class="l '+esc(x.who)+'">'+(x.who==="ai"?"AI：":"店家：")+esc(x.text)+"</div>").join("");
    document.getElementById("hist").innerHTML=(d.history||[]).map(h=>esc(h.name)+"："+esc(OC[h.outcome]||h.outcome)).join("　");
    document.getElementById("result").textContent=d.result||"";
    document.getElementById("upd").textContent="更新 "+new Date(d.updated*1000).toLocaleTimeString();
  }catch(e){document.getElementById("upd").textContent="連不到狀態服務"}
}
tick();setInterval(tick,1000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    server_version = "phonestatus/1"

    def _send(self, code, body, ctype):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/status":
            self._send(200, json.dumps(current(), ensure_ascii=False), "application/json; charset=utf-8")
        elif path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        else:
            self._send(404, '{"error":"not found"}', "application/json")

    def log_message(self, fmt, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--bind", default="0.0.0.0")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.bind, a.port), H)
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == "__main__":
    main()
