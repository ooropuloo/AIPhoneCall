#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""phoneadmin.py — 來電代接的設定網頁（區網＋密碼）。

  http://raspberrypi.local:8791/
  可改：號碼表 inbound_contacts.json、知識庫 inbound_faq.md、config.json 的 inbound（開關、響幾秒、陌生／隱藏號碼）
  可看：最近的來電與留言（calls/*/call.json，direction=inbound）

密碼在 ~/.config/phonebridge/admin_password（第一次啟動自動產生）。登入後發 HttpOnly＋SameSite=Strict cookie，
POST 另外要求 X-PB header（擋跨站表單）。只用標準庫（Python 3.9）。不讀、不回傳任何 AI key。
用法：python3 phoneadmin.py [--port 8791] [--bind 0.0.0.0]
"""
import argparse
import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import phonecall as pc  # noqa: E402

BUILD = "phoneadmin 2026-12-18d-ui"
PW_PATH = os.path.join(pc.CONF_DIR, "admin_password")
SESS_TTL = 12 * 3600
_sessions = {}
_lock = threading.Lock()


def admin_password():
    try:
        with open(PW_PATH, "r", encoding="utf-8") as f:
            pw = f.read().strip()
        if pw:
            return pw
    except FileNotFoundError:
        pass
    pw = secrets.token_urlsafe(9)
    os.makedirs(pc.CONF_DIR, exist_ok=True)
    fd = os.open(PW_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(pw + "\n")
    return pw


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def backup_once_today(path):
    if os.path.exists(path):
        b = "%s.bak-%s-admin" % (path, time.strftime("%Y%m%d"))
        if not os.path.exists(b):
            with open(path, "rb") as s, open(b, "wb") as d:
                d.write(s.read())


def read_contacts():
    try:
        with open(pc.INBOUND_CONTACTS_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    return {k: v for k, v in d.items() if not k.startswith("_") and isinstance(v, dict)}


def save_contacts(items):
    out = {"_說明": "來電號碼 → 稱呼、開場白、交代。answer=false 表示 AI 不接。由網頁 phoneadmin 維護，下一通來電就生效。"}
    for it in items:
        n = pc.normalize_number(it.get("number"))
        if not n:
            raise ValueError("號碼格式不對：%r（只能數字、- 或 +886）" % it.get("number"))
        if n in out:
            raise ValueError("號碼重複：%s" % n)
        out[n] = {
            "name": str(it.get("name", "")).strip()[:40],
            "answer": bool(it.get("answer", True)),
            "greeting": str(it.get("greeting", "")).strip()[:200],
            "note": str(it.get("note", "")).strip()[:2000],
        }
    backup_once_today(pc.INBOUND_CONTACTS_PATH)
    write_atomic(pc.INBOUND_CONTACTS_PATH, json.dumps(out, ensure_ascii=False, indent=1) + "\n")


def read_inbound():
    c = pc.load_config().get("inbound") or {}
    return {"enabled": bool(c.get("enabled", False)), "ring_sec": c.get("ring_sec", 12),
            "unknown": bool(c.get("unknown", False)), "hidden": bool(c.get("hidden", False))}


def save_inbound(d):
    rs = float(d.get("ring_sec", 12))
    if not 3 <= rs <= 25:
        raise ValueError("響幾秒才接要在 3～25 秒之間（太長會被電信語音信箱先接走）")
    with _lock:
        cfg = pc.load_config()
        inb = dict(cfg.get("inbound") or {})
        inb.update({"enabled": bool(d.get("enabled")), "ring_sec": rs,
                    "unknown": bool(d.get("unknown")), "hidden": bool(d.get("hidden"))})
        inb["allow"] = []          # 改由號碼表決定
        cfg["inbound"] = inb
        backup_once_today(pc.CONFIG_PATH)
        write_atomic(pc.CONFIG_PATH, json.dumps(cfg, ensure_ascii=False, indent=1) + "\n")


def tail(path, n=300):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except Exception:
        return ""


def recent_inbound(n=15):
    out = []
    for cid in reversed(pc.list_calls()):
        try:
            d = pc.load_call(cid)
        except Exception:
            continue
        if d.get("direction") != "inbound" or d.get("sim"):
            continue
        out.append({"id": cid, "number": d.get("number"), "name": pc.load_contact(d.get("number")).get("name", ""),
                    "started": d.get("started"), "state": d.get("state"), "end_reason": d.get("end_reason"),
                    "results": d.get("results", []), "transcript": d.get("transcript", [])[-30:],
                    "log": tail(os.path.join(pc.CALLS_DIR, cid, "run.log"))})
        if len(out) >= n:
            break
    return out


def all_data():
    return {"build": BUILD, "contacts": [dict(number=k, **v) for k, v in read_contacts().items()],
            "faq": pc.load_inbound_faq(), "inbound": read_inbound(), "calls": recent_inbound(),
            "answer_log": tail(os.path.join(pc.HOME, "answer.log"), 80)}


class H(BaseHTTPRequestHandler):
    server_version = "phoneadmin"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _json(self, code, obj, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False), extra=extra)

    def _authed(self):
        ck = self.headers.get("Cookie", "")
        for part in ck.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "pbadmin":
                with _lock:
                    t = _sessions.get(v)
                if t and t > time.time():
                    return True
        return False

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200000:
            raise ValueError("內容太大")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE.replace("__BUILD__", BUILD), "text/html; charset=utf-8")
        if self.path == "/api/data":
            if not self._authed():
                return self._json(401, {"error": "login"})
            return self._json(200, all_data())
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("X-PB") != "1":
            return self._json(403, {"error": "bad request"})
        try:
            body = self._body()
        except Exception as e:
            return self._json(400, {"error": str(e)})
        if self.path == "/api/login":
            if hmac.compare_digest(str(body.get("password", "")), admin_password()):
                tok = secrets.token_urlsafe(24)
                with _lock:
                    now = time.time()
                    for k in [k for k, t in _sessions.items() if t < now]:
                        _sessions.pop(k, None)
                    _sessions[tok] = now + SESS_TTL
                return self._json(200, {"ok": True}, {"Set-Cookie": "pbadmin=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d" % (tok, SESS_TTL)})
            time.sleep(1.5)
            return self._json(401, {"error": "密碼不對"})
        if not self._authed():
            return self._json(401, {"error": "login"})
        try:
            if self.path == "/api/contacts":
                save_contacts(body.get("contacts") or [])
            elif self.path == "/api/faq":
                t = str(body.get("faq", ""))
                if len(t) > 20000:
                    raise ValueError("知識庫太長（上限 2 萬字）")
                backup_once_today(pc.INBOUND_FAQ_PATH)
                write_atomic(pc.INBOUND_FAQ_PATH, t.strip() + "\n")
            elif self.path == "/api/inbound":
                save_inbound(body)
            elif self.path == "/api/logout":
                return self._json(200, {"ok": True}, {"Set-Cookie": "pbadmin=; Path=/; Max-Age=0"})
            else:
                return self._json(404, {"error": "not found"})
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        self._json(200, {"ok": True, "data": all_data()})


PAGE = r"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#1e2a5a"><title>來電代接設定</title>
<style>
:root{
 --bg:#eef1f7;--card:#fff;--ink:#141a2e;--ink2:#3d4560;--mute:#6f7791;--line:#e3e7f0;--soft:#f6f8fc;
 --brand:#4f5bd5;--brand2:#2a9df4;--brand-ink:#3340b8;
 --ok:#16a36a;--ok-bg:#e3f7ee;--bad:#e0464b;--bad-bg:#fdecec;--warn:#e08a00;--warn-bg:#fff3dc;--info:#2a7de1;--info-bg:#e5f0fd;--vio:#7a4fe0;--vio-bg:#efe9fd;
 --r:16px;--sh:0 1px 2px rgba(20,26,46,.04),0 6px 20px rgba(20,26,46,.06);
 --sans:system-ui,-apple-system,"Segoe UI","Microsoft JhengHei","Noto Sans TC","PingFang TC",sans-serif;
 --mono:ui-monospace,"Cascadia Mono",Consolas,"Noto Sans Mono","Microsoft JhengHei",monospace}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;font:15px/1.6 var(--sans);background:var(--bg);color:var(--ink);-webkit-font-smoothing:antialiased}
.mono{font-family:var(--mono)}
svg{width:1em;height:1em;flex:none}
/* 頂部 */
.top{background:linear-gradient(120deg,#1e2a5a 0%,#2f3c8f 55%,#2a6fc9 100%);color:#fff;position:sticky;top:0;z-index:5;box-shadow:0 2px 12px rgba(20,30,80,.25)}
.top .in{max-width:1240px;margin:0 auto;padding:12px 22px;display:flex;align-items:center;gap:14px}
.logo{width:38px;height:38px;border-radius:11px;background:rgba(255,255,255,.16);display:grid;place-items:center;font-size:20px;border:1px solid rgba(255,255,255,.22)}
.brand{flex:1;min-width:0}.brand b{display:block;font-size:17px;letter-spacing:.5px}.brand small{opacity:.72;font-size:12.5px}
.pill{display:inline-flex;align-items:center;gap:7px;padding:5px 12px;border-radius:99px;font-size:13px;font-weight:600;background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.25);white-space:nowrap}
.pill i{width:8px;height:8px;border-radius:50%;background:#b8bfd6}
.pill.on i{background:#3ce08f;box-shadow:0 0 0 3px rgba(60,224,143,.25)}
.top .btn.out{background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.28)}
.top .btn.out:hover{background:rgba(255,255,255,.22)}
main{max-width:1240px;margin:0 auto;padding:22px}
/* 按鈕 */
.btn{font:inherit;font-size:14px;font-weight:600;border:0;border-radius:10px;padding:9px 16px;cursor:pointer;background:var(--brand);color:#fff;display:inline-flex;align-items:center;gap:6px;transition:background .15s,transform .05s;white-space:nowrap}
.btn:hover{background:var(--brand-ink)}.btn:active{transform:translateY(1px)}
.btn.ghost{background:#eef0fb;color:var(--brand-ink)}.btn.ghost:hover{background:#e1e5f8}
.btn.dg{background:none;color:var(--bad);padding-left:8px;padding-right:8px}.btn.dg:hover{background:var(--bad-bg)}
.btn.sm{padding:6px 12px;font-size:13px;border-radius:8px}
/* 總覽格子 */
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:18px}
.tile{border-radius:var(--r);padding:16px 18px;color:#fff;position:relative;overflow:hidden;box-shadow:var(--sh);min-height:104px}
.tile::after{content:"";position:absolute;right:-26px;top:-26px;width:110px;height:110px;border-radius:50%;background:rgba(255,255,255,.12)}
.tile .k{font-size:13px;opacity:.9;display:flex;align-items:center;gap:6px}
.tile .v{font-size:28px;font-weight:700;line-height:1.25;margin-top:4px;letter-spacing:.5px}
.tile .v small{font-size:15px;font-weight:600;opacity:.9;margin-left:3px}
.tile .s{font-size:12.5px;opacity:.88}
.t-en{background:linear-gradient(135deg,#17b26a,#0e8f6e)}.t-en.offt{background:linear-gradient(135deg,#8a93ad,#5f6782)}
.t-ring{background:linear-gradient(135deg,#2a9df4,#2a63d8)}
.t-con{background:linear-gradient(135deg,#8b5cf6,#6a3fd6)}
.t-call{background:linear-gradient(135deg,#f59e0b,#e86a1c)}
/* 卡片 */
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;align-items:start}
.grid.logs{grid-template-columns:1.2fr 1fr;margin-top:18px}
.col{display:grid;gap:18px;min-width:0}
.card{background:var(--card);border-radius:var(--r);box-shadow:var(--sh);border:1px solid rgba(227,231,240,.7);min-width:0}
.card-h{display:flex;align-items:flex-start;gap:12px;padding:18px 20px 4px}
.ic{width:38px;height:38px;border-radius:11px;display:grid;place-items:center;font-size:19px;flex:none}
.ic.g{background:var(--ok-bg);color:var(--ok)}.ic.b{background:var(--info-bg);color:var(--info)}.ic.v{background:var(--vio-bg);color:var(--vio)}.ic.o{background:var(--warn-bg);color:var(--warn)}.ic.d{background:#e7e9f2;color:#39405a}
.card-h h2{font-size:16.5px;margin:0;line-height:1.35}.card-h p{margin:2px 0 0;color:var(--mute);font-size:13px;line-height:1.5}
.card-h .grow{flex:1;min-width:0}
.card-b{padding:12px 20px 20px}
.foot{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding-top:14px;margin-top:14px;border-top:1px dashed var(--line)}
.msg{font-size:13px;font-weight:600}.msg.ok{color:var(--ok)}.msg.err{color:var(--bad)}
/* 表單 */
label.f{display:block;font-size:12.5px;font-weight:600;color:var(--ink2);margin:12px 0 5px}
input[type=text],input[type=password],input[type=number],textarea{width:100%;padding:9px 12px;border:1px solid #d9deea;border-radius:10px;font:inherit;font-size:14.5px;background:var(--soft);color:var(--ink);transition:border-color .15s,box-shadow .15s,background .15s}
input:focus,textarea:focus{outline:none;border-color:var(--brand);background:#fff;box-shadow:0 0 0 3px rgba(79,91,213,.15)}
textarea{min-height:76px;resize:vertical;line-height:1.6}
.row{display:flex;gap:12px;flex-wrap:wrap}.row>div{flex:1;min-width:170px}
/* 開關 */
.opt{display:flex;align-items:center;gap:14px;padding:13px 14px;border:1px solid var(--line);border-radius:12px;background:var(--soft);margin-top:10px}
.opt .tx{flex:1;min-width:0}.opt .tx b{display:block;font-size:14.5px}.opt .tx span{display:block;font-size:12.5px;color:var(--mute);line-height:1.45}
.opt.main{background:linear-gradient(90deg,#f0fbf6,#f6f8fc);border-color:#cfeedd}
.sw{position:relative;display:inline-flex;align-items:center;gap:8px;cursor:pointer;font-size:14px;font-weight:600;color:var(--ink2)}
.sw input{appearance:none;-webkit-appearance:none;margin:0;width:46px;height:26px;border-radius:99px;background:#cdd2e0;position:relative;cursor:pointer;transition:background .2s;flex:none}
.sw input::after{content:"";position:absolute;left:3px;top:3px;width:20px;height:20px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25);transition:left .2s}
.sw input:checked{background:var(--ok)}.sw input:checked::after{left:23px}
.sw input:focus-visible{box-shadow:0 0 0 3px rgba(79,91,213,.3)}
.ring{display:flex;align-items:center;gap:12px;margin-top:6px}
.ring input[type=range]{flex:1;accent-color:var(--brand2)}
.ring input[type=number]{width:84px;text-align:center;font-weight:700;font-size:16px}
.ring .u{color:var(--mute);font-size:13px}
/* 號碼表 */
.contact{border:1px solid var(--line);border-radius:14px;margin-bottom:10px;background:#fff;transition:box-shadow .15s,border-color .15s}
.contact:hover{border-color:#cfd5e6}
.contact.editing{border-color:var(--brand);box-shadow:0 0 0 3px rgba(79,91,213,.12)}
.c-head{display:flex;align-items:center;gap:12px;padding:12px 14px}
.av{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;color:#fff;font-weight:700;font-size:16px;flex:none}
.c-id{flex:1;min-width:0}.c-name{font-weight:700;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.c-num{font-size:13px;color:var(--mute)}
.contact.off .av{filter:grayscale(1);opacity:.6}.contact.off .c-name{color:var(--mute)}
.c-prev{padding:0 14px 12px 66px;font-size:13px;color:var(--ink2);line-height:1.5}
.c-prev div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.c-prev em{font-style:normal;color:var(--mute);margin-right:6px}
.c-form{padding:2px 14px 14px;border-top:1px solid var(--line)}
.c-foot{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:14px}.c-foot .sp{flex:1}
.empty{color:var(--mute);font-size:13.5px;text-align:center;padding:22px 10px;border:1px dashed #d5dae7;border-radius:12px;background:var(--soft)}
/* 徽章 */
.badge{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:700;padding:3px 10px;border-radius:99px;white-space:nowrap;line-height:1.5}
.badge.ok{background:var(--ok-bg);color:#0f8a57}.badge.bad{background:var(--bad-bg);color:#c3333a}.badge.warn{background:var(--warn-bg);color:#b06c00}
.badge.info{background:var(--info-bg);color:#1f66c1}.badge.mute{background:#eceef4;color:#5c647d}.badge.vio{background:var(--vio-bg);color:#6440c9}
/* 最近來電 */
.call{border:1px solid var(--line);border-left:4px solid var(--mute);border-radius:12px;padding:12px 14px;margin-bottom:10px;background:#fff}
.call.s-ok{border-left-color:var(--ok)}.call.s-bad{border-left-color:var(--bad)}.call.s-warn{border-left-color:var(--warn)}.call.s-info{border-left-color:var(--info)}
.call-top{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.when{display:flex;flex-direction:column;align-items:center;justify-content:center;min-width:62px;padding:4px 8px;border-radius:10px;background:#f1f3fa}
.when .d{font-size:11.5px;color:var(--mute);font-weight:600}.when .t{font-size:17px;font-weight:700;color:var(--ink);line-height:1.2}
.who{flex:1;min-width:120px}.who .nm{font-weight:700}.who .nb{font-size:13px;color:var(--mute)}
.tags{display:flex;gap:6px;flex-wrap:wrap}
.reason{font-size:12.5px;color:var(--mute);margin-top:8px}
.note{margin-top:10px;padding:10px 12px;border-radius:10px;background:#f2fbf6;border:1px solid #d3f0e1;font-size:14px;color:#14533a;display:flex;gap:8px}
.note svg{color:var(--ok);margin-top:3px}
.note.none{background:var(--soft);border-color:var(--line);color:var(--mute)}.note.none svg{color:var(--mute)}
details{margin-top:8px}
details>summary{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;color:var(--brand-ink);padding:5px 10px;border-radius:8px;background:#eef0fb;user-select:none}
details>summary::-webkit-details-marker{display:none}
details>summary::before{content:"";width:0;height:0;border-left:5px solid currentColor;border-top:4px solid transparent;border-bottom:4px solid transparent;transition:transform .15s}
details[open]>summary::before{transform:rotate(90deg)}
details>summary:hover{background:#e1e5f8}
.acts{display:flex;flex-direction:column;align-items:flex-start}.acts details{width:100%}
.chat{display:flex;flex-direction:column;gap:6px;margin-top:10px;padding:12px;border-radius:12px;background:var(--soft);max-height:380px;overflow:auto}
.bub{max-width:84%;padding:7px 11px;border-radius:14px;font-size:13.5px;line-height:1.5}
.bub b{display:block;font-size:11px;font-weight:700;opacity:.75;margin-bottom:1px}
.bub.ai{align-self:flex-start;background:#e5ecfd;color:#1d2f6a;border-bottom-left-radius:4px}
.bub.them{align-self:flex-end;background:#fff;border:1px solid var(--line);border-bottom-right-radius:4px}
/* 終端機 */
.term{border-radius:12px;overflow:hidden;background:#0f1422;border:1px solid #1d2438}
.term-h{display:flex;align-items:center;gap:8px;padding:8px 12px;background:#171e31;color:#9aa3bd;font-size:12px;font-family:var(--mono)}
.term-h i{width:10px;height:10px;border-radius:50%;background:#3a4258}.term-h i:nth-child(1){background:#ff5f57}.term-h i:nth-child(2){background:#febc2e}.term-h i:nth-child(3){background:#28c840}
.term-h span{flex:1;margin-left:6px}
pre{margin:0;background:#0f1422;color:#cfd6e6;font:12.5px/1.6 var(--mono);padding:12px 14px;max-height:380px;overflow:auto;white-space:pre-wrap;word-break:break-all}
.call pre{border-radius:12px;margin-top:10px}
.live{display:inline-flex;align-items:center;gap:6px;color:#8b93ab}.live::before{content:"";width:7px;height:7px;border-radius:50%;background:#5a6178}
.live.on{color:#3ce08f}.live.on::before{background:#3ce08f;animation:bl 1.6s infinite}
@keyframes bl{50%{opacity:.25}}
.toolbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px}
/* 登入 */
#login{max-width:400px;margin:9vh auto 0;padding:30px 28px;text-align:center}
#login .logo{width:58px;height:58px;font-size:28px;margin:0 auto 14px;background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;border:0;border-radius:16px}
#login h2{margin:0;font-size:20px}#login p{color:var(--mute);font-size:13px;margin:6px 0 20px}
#login .btn{width:100%;justify-content:center;margin-top:12px;padding:11px}
#login .msg{display:block;margin-top:10px;min-height:1.2em}
footer{text-align:center;color:#8a91a8;font-size:12px;padding:6px 0 26px}
footer .mono{background:#e2e6f0;color:#4c5470;padding:2px 8px;border-radius:6px}
/* RWD */
@media (max-width:1100px){.tiles{grid-template-columns:repeat(2,1fr)}.grid,.grid.logs{grid-template-columns:1fr}.grid .col{display:contents}.card.kb{order:3}}
@media (max-width:560px){
 main{padding:14px}.top .in{padding:10px 14px;gap:10px}.brand small{display:none}.logo{width:34px;height:34px;font-size:18px}
 .tiles{gap:10px}.tile{padding:13px 14px;min-height:92px}.tile .v{font-size:23px}.tile .s{font-size:11.5px}
 .card-h{padding:16px 16px 2px}.card-b{padding:10px 16px 16px}.c-prev{padding-left:14px}
 .pill{padding:4px 10px;font-size:12px}.top .btn.out{padding:6px 10px}
 .bub{max-width:92%}pre{font-size:11.5px;padding:10px 12px}
}
</style></head><body>
<header class="top"><div class="in">
 <div class="logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg></div>
 <div class="brand"><b>來電代接</b><small>AI 語音助理・管理後台</small></div>
 <span class="pill" id="stPill" hidden><i></i><span id="stTxt">—</span></span>
 <button class="btn sm out" id="logout" hidden>登出</button>
</div></header>
<main>
<section class="card" id="login" hidden>
 <div class="logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg></div>
 <h2>登入管理後台</h2><p>密碼在 Pi 的 ~/.config/phonebridge/admin_password</p>
 <input type="password" id="pw" placeholder="輸入密碼" autocomplete="current-password">
 <button class="btn" id="go">登入</button><span class="msg" id="lmsg"></span>
</section>

<div id="app" hidden>
<div class="tiles">
 <div class="tile t-en" id="tEn"><div class="k">代接狀態</div><div class="v" id="vEn">—</div><div class="s" id="sEn">&nbsp;</div></div>
 <div class="tile t-ring"><div class="k">響鈴多久由 AI 接</div><div class="v"><span id="vRing">—</span><small>秒</small></div><div class="s">你沒接起來才輪到 AI</div></div>
 <div class="tile t-con"><div class="k">號碼表</div><div class="v"><span id="vCon">—</span><small>支</small></div><div class="s" id="sCon">&nbsp;</div></div>
 <div class="tile t-call"><div class="k">今天的來電</div><div class="v"><span id="vCall">—</span><small>通</small></div><div class="s" id="sCall">&nbsp;</div></div>
</div>

<div class="grid">
<div class="col">
 <section class="card"><div class="card-h"><div class="ic g"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/></svg></div>
  <div class="grow"><h2>接聽開關</h2><p>響到設定秒數你還沒接，才由 AI 接。號碼表裡的號碼一律照表處理；下面兩個開關只管表上沒有的號碼。</p></div></div>
  <div class="card-b">
   <div class="opt main"><div class="tx"><b>開啟來電代接</b><span>關掉後所有來電照常響到語音信箱</span></div><label class="sw"><input type="checkbox" id="en"></label></div>
   <label class="f" for="ring">響幾秒才由 AI 接（3～25 秒）</label>
   <div class="ring"><input type="range" id="ringR" min="3" max="25" step="1"><input type="number" id="ring" min="3" max="25" step="1"><span class="u">秒</span></div>
   <div class="opt"><div class="tx"><b>號碼表以外的號碼也接</b><span>只留言，可能接到推銷電話</span></div><label class="sw"><input type="checkbox" id="unk"></label></div>
   <div class="opt"><div class="tx"><b>隱藏號碼也接</b><span>來電沒有顯示號碼時</span></div><label class="sw"><input type="checkbox" id="hid"></label></div>
   <div class="foot"><button class="btn" id="saveIn">儲存開關</button><span class="msg" id="mIn"></span></div>
  </div></section>

 <section class="card kb"><div class="card-h"><div class="ic o"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/></svg></div>
  <div class="grow"><h2>知識庫</h2><p>所有來電共用。AI 只能照這裡回答，沒寫的一律說「會請機主回電確認」。</p></div></div>
  <div class="card-b"><textarea id="faq" style="min-height:200px"></textarea>
   <div class="foot"><button class="btn" id="saveF">儲存知識庫</button><span class="msg" id="mF"></span></div></div></section>
</div>

<div class="col">
 <section class="card"><div class="card-h"><div class="ic v"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.9"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/></svg></div>
  <div class="grow"><h2>號碼表</h2><p>不同號碼，不同回答。開場白＝接起來第一句；交代＝要跟對方說什麼、不說什麼。關掉「AI 接聽」＝這支照常響到語音信箱。</p></div></div>
  <div class="card-b"><div id="list"></div>
   <div class="foot"><button class="btn ghost" id="add">＋ 新增號碼</button><button class="btn" id="saveC">儲存號碼表</button><span class="msg" id="mC"></span></div></div></section>
</div>
</div>

<div class="grid logs">
 <section class="card"><div class="card-h"><div class="ic b"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg></div>
  <div class="grow"><h2>最近的來電留言</h2><p>每通可展開逐字稿與執行紀錄（含每 10 秒的心跳：送出幾包聲音、Gemini 回了什麼）。</p></div></div>
  <div class="card-b"><div class="toolbar"><button class="btn sm ghost" id="reload">重新整理</button><label class="sw"><input type="checkbox" id="auto"> 每 5 秒自動更新紀錄</label></div><div id="calls"></div></div></section>
 <section class="card"><div class="card-h"><div class="ic d"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg></div>
  <div class="grow"><h2>接聽服務紀錄</h2><p>phoneanswer：來電判斷、AI 接聽、藍牙自癒。最新在最下面。</p></div></div>
  <div class="card-b"><div class="term"><div class="term-h"><i></i><i></i><i></i><span>answer.log</span><b class="live" id="live">未自動更新</b></div><pre id="alog"></pre></div></div></section>
</div>
</div>
</main>
<footer>來電代接管理後台・版本 <span class="mono">__BUILD__</span></footer>
<script>
const $=s=>document.querySelector(s);
const IC_NOTE='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>';
async function api(p,body){const r=await fetch(p,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-PB':'1'},body:body?JSON.stringify(body):undefined});
 const j=await r.json().catch(()=>({error:'回應格式錯誤'}));if(r.status===401&&j.error==='login'){show(false);throw new Error('請先登入')}if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j}
function show(app){$('#app').hidden=!app;$('#login').hidden=app;$('#logout').hidden=!app;$('#stPill').hidden=!app}
function msg(el,t,ok){el.textContent=t;el.className='msg '+(ok?'ok':'err');if(ok)setTimeout(()=>{if(el.textContent===t)el.textContent=''},3000)}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
const PAL=['#4f5bd5','#2a9df4','#16a36a','#8b5cf6','#e86a1c','#d6457a','#0e8f8f','#b8860b'];
function hue(s){let h=0;for(const ch of String(s))h=(h*31+ch.charCodeAt(0))>>>0;return PAL[h%PAL.length]}
let origC='';
function collectC(){return[...document.querySelectorAll('.contact')].map(d=>({number:d.querySelector('.num').value,name:d.querySelector('.name').value,greeting:d.querySelector('.greet').value,note:d.querySelector('.note').value,answer:d.querySelector('.ans').checked}))}
function isDirty(){return JSON.stringify(collectC())!==origC}
function fieldsOf(d){return{number:d.querySelector('.num').value,name:d.querySelector('.name').value,greeting:d.querySelector('.greet').value,note:d.querySelector('.note').value,answer:d.querySelector('.ans').checked}}
function paint(d){const f=fieldsOf(d);const nm=f.name.trim()||'（未填稱呼）';
 d.classList.toggle('off',!f.answer);d.querySelector('.c-name').textContent=nm;d.querySelector('.c-num').textContent=f.number.trim()||'（未填號碼）';
 const av=d.querySelector('.av');av.textContent=(f.name.trim()||'#').slice(0,1);av.style.background=hue(f.number||f.name);
 const b=d.querySelector('.c-badge');b.className='badge c-badge '+(f.answer?'ok':'mute');b.textContent=f.answer?'AI 接聽':'不接';
 d.querySelector('.c-prev').innerHTML='<div><em>開場</em>'+esc(f.greeting.trim()||'預設：您好，這裡是機主的 AI 語音助理…')+'</div>'+(f.note.trim()?'<div><em>交代</em>'+esc(f.note.trim())+'</div>':'')}
function setEdit(d,on){d.querySelector('.c-form').hidden=!on;d.querySelector('.c-prev').hidden=on;d.querySelector('.edit').hidden=on;d.classList.toggle('editing',on);if(on)d._snap=fieldsOf(d)}
function contactEl(c,isNew){const d=document.createElement('div');d.className='contact';
 d.innerHTML=`<div class="c-head"><div class="av"></div><div class="c-id"><div class="c-name"></div><div class="c-num mono"></div></div><span class="badge c-badge"></span><button type="button" class="btn sm ghost edit">編輯</button></div>
 <div class="c-prev"></div>
 <div class="c-form" hidden><div class="row"><div><label class="f">號碼</label><input type="text" class="num mono" value="${esc(c.number)}" placeholder="0912345678"></div>
 <div><label class="f">稱呼</label><input type="text" class="name" value="${esc(c.name)}" placeholder="例如 王先生、小陳"></div></div>
 <label class="f">開場白（空白＝用預設：您好，這裡是機主的 AI 語音助理…）</label><input type="text" class="greet" value="${esc(c.greeting)}">
 <label class="f">交代</label><textarea class="note">${esc(c.note)}</textarea>
 <div class="c-foot"><label class="sw"><input type="checkbox" class="ans" ${c.answer===false?'':'checked'}> AI 接聽</label><span class="sp"></span>
 <button type="button" class="btn sm dg del">刪除</button><button type="button" class="btn sm ghost cancel">取消</button><button type="button" class="btn sm done">完成</button></div></div>`;
 if(isNew)d.dataset.new='1';
 d.querySelector('.edit').onclick=()=>setEdit(d,true);
 d.querySelector('.done').onclick=()=>{delete d.dataset.new;paint(d);setEdit(d,false)};
 d.querySelector('.cancel').onclick=()=>{if(d.dataset.new){d.remove();return}const s=d._snap||{};
  d.querySelector('.num').value=s.number??'';d.querySelector('.name').value=s.name??'';d.querySelector('.greet').value=s.greeting??'';d.querySelector('.note').value=s.note??'';d.querySelector('.ans').checked=!!s.answer;paint(d);setEdit(d,false)};
 d.querySelector('.del').onclick=()=>{d.remove();emptyC()};
 d.querySelector('.ans').onchange=()=>paint(d);
 paint(d);return d}
function emptyC(){const L=$('#list');const e=L.querySelector('.empty');const has=L.querySelector('.contact');if(!has&&!e)L.insertAdjacentHTML('afterbegin','<div class="empty">號碼表是空的，按「新增號碼」加第一支。</div>');if(has&&e)e.remove()}
function todayStr(){const t=new Date();return t.getFullYear()+'-'+String(t.getMonth()+1).padStart(2,'0')+'-'+String(t.getDate()).padStart(2,'0')}
function stats(data){const i=data.inbound;
 $('#stPill').classList.toggle('on',!!i.enabled);$('#stTxt').textContent=i.enabled?'代接開啟中':'代接已關閉';
 $('#tEn').classList.toggle('offt',!i.enabled);$('#vEn').textContent=i.enabled?'開啟中':'已關閉';
 $('#sEn').textContent=(i.unknown?'陌生號碼也接':'只接號碼表')+'・'+(i.hidden?'隱藏號碼也接':'不接隱藏號碼');
 $('#vRing').textContent=i.ring_sec;
 const cs=data.contacts||[];const y=cs.filter(c=>c.answer!==false).length;$('#vCon').textContent=cs.length;$('#sCon').textContent='AI 接 '+y+' 支・不接 '+(cs.length-y)+' 支';
 statsCalls(data)}
function statsCalls(data){const t=todayStr();const n=(data.calls||[]).filter(k=>String(k.started||'').slice(0,10)===t).length;$('#vCall').textContent=n;$('#sCall').textContent='列出最近 '+(data.calls||[]).length+' 通'}
function render(data){const i=data.inbound;$('#en').checked=i.enabled;$('#ring').value=i.ring_sec;$('#ringR').value=i.ring_sec;$('#unk').checked=i.unknown;$('#hid').checked=i.hidden;
 const L=$('#list');L.innerHTML='';data.contacts.forEach(c=>L.appendChild(contactEl(c)));emptyC();$('#faq').value=data.faq||'';origC=JSON.stringify(collectC());
 stats(data);renderCalls(data)}
const ST={done:['完成','ok'],ended:['已結束','ok'],failed:['失敗','bad'],error:['錯誤','bad'],ringing:['響鈴中','warn'],dialing:['撥號中','warn'],active:['通話中','info'],answering:['接聽中','info'],talking:['通話中','info']};
function renderCalls(data){const C=$('#calls');C.innerHTML=data.calls.length?'':'<div class="empty">還沒有 AI 接過的來電。</div>';const t=todayStr();
 data.calls.forEach(k=>{const st=ST[k.state]||[k.state||'未知','mute'];const el=document.createElement('div');el.className='call s-'+st[1];
  const s=String(k.started||'');const day=s.slice(0,10);const dl=day===t?'今天':(day?day.slice(5).replace('-','/'):'—');
  const res=(k.results||[]).filter(r=>r&&r.summary).map(r=>'<div class="note">'+IC_NOTE+'<div>'+esc(r.summary)+'</div></div>').join('')||'<div class="note none">'+IC_NOTE+'<div>沒有記到留言</div></div>';
  const txs=k.transcript||[];const tx=txs.map(x=>'<div class="bub '+(x.who==='ai'?'ai':'them')+'"><b>'+(x.who==='ai'?'AI 助理':'對方')+'</b>'+esc(x.text)+'</div>').join('');
  el.innerHTML='<div class="call-top"><div class="when"><span class="d">'+esc(dl)+'</span><span class="t mono">'+esc(s.slice(11,16)||'--:--')+'</span></div>'
   +'<div class="who"><div class="nm">'+esc(k.name||'未登記號碼')+'</div><div class="nb mono">'+esc(k.number||'隱藏號碼')+'</div></div>'
   +'<div class="tags"><span class="badge vio">來電</span><span class="badge '+st[1]+'">'+esc(st[0])+'</span></div></div>'
   +(k.end_reason?'<div class="reason">結束原因：'+esc(k.end_reason)+'</div>':'')+res
   +'<div class="acts">'+(tx?'<details data-k="tx'+esc(k.id)+'"><summary>逐字稿（'+txs.length+' 句）</summary><div class="chat">'+tx+'</div></details>':'')
   +(k.log?'<details data-k="log'+esc(k.id)+'"><summary>執行紀錄</summary><pre>'+esc(k.log)+'</pre></details>':'')+'</div>';
  C.appendChild(el)});
 const A=$('#alog');A.textContent=data.answer_log||'（沒有紀錄）';A.scrollTop=A.scrollHeight}
async function load(){try{render(await api('/api/data'));show(true)}catch(e){}}
async function refreshLogs(){try{const d=await api('/api/data');const open=[...document.querySelectorAll('#calls details[open]')].map(x=>x.dataset.k);
 renderCalls(d);statsCalls(d);
 open.forEach(k=>{const el=document.querySelector('#calls details[data-k="'+k+'"]');if(el){el.open=true;const p=el.querySelector('pre');if(p)p.scrollTop=p.scrollHeight}})}catch(e){}}
setInterval(()=>{if($('#auto').checked&&!$('#app').hidden)refreshLogs()},5000);
$('#auto').onchange=e=>{const l=$('#live');l.classList.toggle('on',e.target.checked);l.textContent=e.target.checked?'每 5 秒更新':'未自動更新'};
$('#ringR').oninput=e=>{$('#ring').value=e.target.value};
$('#ring').oninput=e=>{$('#ringR').value=e.target.value};
$('#go').onclick=async()=>{try{await api('/api/login',{password:$('#pw').value});$('#pw').value='';await load()}catch(e){msg($('#lmsg'),e.message,false)}};
$('#pw').onkeydown=e=>{if(e.key==='Enter')$('#go').click()};
$('#logout').onclick=async()=>{await api('/api/logout',{}).catch(()=>{});show(false)};
$('#add').onclick=()=>{const el=contactEl({number:'',name:'',greeting:'',note:'',answer:true},true);$('#list').appendChild(el);emptyC();setEdit(el,true);el.querySelector('.num').focus()};
$('#saveC').onclick=async()=>{const cs=collectC();
 try{const j=await api('/api/contacts',{contacts:cs});render(j.data);msg($('#mC'),'已儲存，下一通來電生效',true)}catch(e){msg($('#mC'),e.message,false)}};
$('#saveF').onclick=async()=>{try{await api('/api/faq',{faq:$('#faq').value});msg($('#mF'),'已儲存',true)}catch(e){msg($('#mF'),e.message,false)}};
$('#saveIn').onclick=async()=>{try{const j=await api('/api/inbound',{enabled:$('#en').checked,ring_sec:$('#ring').value,unknown:$('#unk').checked,hidden:$('#hid').checked});if(j.data)stats(j.data);msg($('#mIn'),'已儲存',true)}catch(e){msg($('#mIn'),e.message,false)}};
$('#reload').onclick=()=>{if(isDirty()&&!confirm('號碼表有還沒儲存的修改，重新整理會不見，確定嗎？'))return;load()};
window.addEventListener('beforeunload',e=>{if(isDirty()){e.preventDefault();e.returnValue=''}});
show(false);load();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--bind", default="0.0.0.0")
    a = ap.parse_args()
    admin_password()
    srv = ThreadingHTTPServer((a.bind, a.port), H)
    print("phoneadmin %s 在 %s:%d" % (BUILD, a.bind, a.port), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
