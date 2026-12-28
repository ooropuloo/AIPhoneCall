#!/usr/bin/env python3
"""phoneanswer.py — 來電響 N 秒沒人接，交給 AI 語音助理接聽（phonecall.py call --answer）。

設定在 ~/.config/phonebridge/config.json 的 "inbound"：
  {"enabled": true,          # 總開關，預設關
   "ring_sec": 12,           # 響幾秒使用者沒接才由 AI 接（要短於電信語音信箱的轉接時間）
   "keep_connected": true,   # 平常就保持 iPhone 藍牙連線（不連就收不到來電）
   "unknown": false,         # 號碼表（inbound_contacts.json）以外的號碼要不要接；表內的照表
   "allow": [],              # 舊設定：非空時，表外只接這些號碼
   "deny": [],               # 這些號碼一律不接
   "hidden": false,          # 隱藏號碼要不要接
   "max_sec": 300}
每 0.5 秒查一次 oFono；Pi 自己在打電話時（call.lock 有人）不接。紀錄在 ~/phonebridge/answer.log。

藍牙自癒（不看 inbound.enabled，撥出也受益）：bluez 5.55 會在 iPhone 連上時當掉（12-15、12-18）。
bluetooth.service 由 drop-in Restart=on-failure 自己起來，但 oFono 不會重新上線、WirePlumber 也接不回 oFono，
所以每 10 秒看一次 bluetoothd 的 PID，換了就：重啟 ofono → 重啟 wireplumber → 重連 iPhone → 驗 oFono modem。
"""
import subprocess
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import phonecall as pc  # noqa: E402

LOG = os.path.join(pc.HOME, "answer.log")
POLL = 0.5
KEEP_EVERY = 60
BT_CHECK_EVERY = 10


def bt_state():
    r = subprocess.run(["systemctl", "show", "bluetooth", "-p", "ActiveState", "-p", "ExecMainPID"],
                       stdout=subprocess.PIPE, universal_newlines=True, timeout=10)
    d = dict(l.split("=", 1) for l in r.stdout.split() if "=" in l)
    return d.get("ActiveState", ""), d.get("ExecMainPID", "0")


def run(cmd, user=False):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    return r.returncode, r.stdout.strip()[-200:]


def heal_audio_stack(why):
    """bluetoothd 換過之後把 oFono、WirePlumber、iPhone 依序接回來。"""
    alog("藍牙自癒開始：%s" % why)
    for _ in range(60):          # 有通話在收尾就等它結束
        if not pc.lock_holder():
            break
        time.sleep(1)
    time.sleep(2)
    steps = [("重啟 ofono", ["sudo", "-n", "systemctl", "restart", "ofono"], 3),
             ("重啟 wireplumber", ["systemctl", "--user", "restart", "wireplumber"], 4)]
    for name, cmd, wait in steps:
        rc, out = run(cmd)
        alog("  %s rc=%d %s" % (name, rc, out))
        time.sleep(wait)
    ok = pc.ensure_iphone_connected(timeout=40)
    online = False
    for _ in range(10):
        try:
            pc.Ofono()
            online = True
            break
        except Exception:
            time.sleep(2)
    alog("藍牙自癒結束：iPhone 連線=%s oFono modem=%s" % (ok, online))
    return ok and online


def alog(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def inbound_cfg():
    c = pc.load_config().get("inbound") or {}
    return {
        "enabled": bool(c.get("enabled", False)),
        "ring_sec": float(c.get("ring_sec", 12)),
        "keep_connected": bool(c.get("keep_connected", True)),
        "allow": [pc.normalize_number(x) for x in c.get("allow", []) if pc.normalize_number(x)],
        "deny": [pc.normalize_number(x) for x in c.get("deny", []) if pc.normalize_number(x)],
        "hidden": bool(c.get("hidden", False)),
        "unknown": bool(c.get("unknown", False)),
        "max_sec": int(c.get("max_sec", 300)),
    }


def decide(number, cfg):
    """回傳 (要不要接, 原因)。"""
    n = pc.normalize_number(number)
    if not n:
        return (cfg["hidden"], "隱藏號碼" + ("，設定為接" if cfg["hidden"] else "，設定為不接"))
    if n in cfg["deny"]:
        return (False, "在 deny 名單")
    who = pc.load_contact(n)
    if who:
        if who.get("answer") is False:
            return (False, "號碼表設定不接（%s）" % who.get("name", ""))
        return (True, "號碼表：%s" % who.get("name", ""))
    if cfg["allow"]:
        return (n in cfg["allow"], "allow 名單" + ("內" if n in cfg["allow"] else "外"))
    return (cfg["unknown"], "號碼表以外" + ("，設定為接" if cfg["unknown"] else "，設定為不接"))


def answer(path, number, cfg):
    call_id = time.strftime("%Y%m%d-%H%M%S-in-") + os.urandom(2).hex()
    cdir = os.path.join(pc.CALLS_DIR, call_id)
    os.makedirs(cdir, exist_ok=True)
    backend, berr = pc.resolve_backend(None, pc.load_config())
    if not backend:
        alog("不接：%s" % berr)
        return
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "phonecall.py"), "call",
           "--answer=%s" % path, "--number=%s" % (pc.normalize_number(number) or "hidden"),
           "--call-id=%s" % call_id, "--max-sec=%d" % max(pc.MAX_SEC_MIN, min(pc.MAX_SEC_MAX, cfg["max_sec"])),
           "--backend=%s" % backend]
    how, _ = pc.spawn_background(cmd, call_id, os.path.join(cdir, "stderr.log"), backend)
    alog("AI 接聽 %s（%s）call_id=%s 啟動方式=%s" % (path, number or "隱藏", call_id, how))


def main():
    alog("phoneanswer 啟動")
    first_seen = {}   # path -> (時間, 號碼)
    handled = set()
    last_keep = 0.0
    last_err = None
    last_bt = 0.0
    _, bt_pid = bt_state()
    alog("bluetoothd PID=%s" % bt_pid)
    while True:
        if time.monotonic() - last_bt > BT_CHECK_EVERY:
            last_bt = time.monotonic()
            try:
                st, pid = bt_state()
                if st in ("failed", "inactive"):
                    alog("bluetooth 狀態=%s，嘗試啟動" % st)
                    alog("  start rc=%d %s" % run(["sudo", "-n", "systemctl", "--no-block", "start", "bluetooth"]))
                elif pid != bt_pid and pid != "0":
                    old, bt_pid = bt_pid, pid
                    heal_audio_stack("bluetoothd PID %s -> %s" % (old, pid))
                    last_keep = time.monotonic()
            except Exception as e:
                alog("藍牙檢查失敗：%s" % e)
        cfg = inbound_cfg()
        if not cfg["enabled"]:
            first_seen.clear()
            time.sleep(5)
            continue
        if cfg["keep_connected"] and time.monotonic() - last_keep > KEEP_EVERY and not pc.lock_holder():
            last_keep = time.monotonic()
            try:
                pc.ensure_iphone_connected(timeout=20)
            except Exception as e:
                alog("保持連線失敗：%s" % e)
        try:
            calls = pc.Ofono().calls_full()
            last_err = None
        except Exception as e:
            if str(e) != last_err:
                alog("查 oFono 失敗：%s" % e)
                last_err = str(e)
            time.sleep(3)
            continue
        now = time.monotonic()
        for p in list(first_seen):
            if calls.get(p, {}).get("State") != "incoming":
                t0, num = first_seen.pop(p)
                if p not in handled:
                    alog("來電 %s（%s）%.1f 秒後不再響（使用者接起或對方掛斷）" % (p, num or "隱藏", now - t0))
        handled &= set(calls)
        for p, v in calls.items():
            if v["State"] != "incoming" or p in handled:
                continue
            num = v.get("LineIdentification", "")
            if p not in first_seen:
                first_seen[p] = (now, num)
                ok, why = decide(num, cfg)
                alog("來電 %s 號碼=%s：%s" % (p, num or "隱藏", why))
                if not ok:
                    handled.add(p)
                continue
            if now - first_seen[p][0] < cfg["ring_sec"]:
                continue
            handled.add(p)
            if pc.lock_holder():
                alog("來電 %s：Pi 正在通話中，不接" % p)
                continue
            others = [q for q, w in calls.items() if q != p and w["State"] in pc.LIVE_STATES + ("held",)]
            if others:
                alog("來電 %s：iPhone 有其他通話 %s，不接" % (p, others))
                continue
            answer(p, num, cfg)
        time.sleep(POLL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
