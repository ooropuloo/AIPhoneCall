# -*- coding: utf-8 -*-
"""不撥號驗證 PwGraph：事件監看、屬性辨識、路由驗證、釋放偵測。
用法（Pi）：XDG_RUNTIME_DIR=/run/user/1000 python3 test_pwgraph.py"""
import importlib.util, subprocess, time, os, sys

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pc", os.path.join(here, "phonecall.py"))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
ok = True


def check(name, cond, detail=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail) if detail else ""))


# 1. 屬性辨識（用通話時實際出現的屬性組合做假物件；名稱／ID 刻意亂取，證明沒寫死）
fake = [
    {"id": 901, "type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {
        "api.bluez5.address": "AA:BB:CC:DD:EE:FF", "factory.name": "api.bluez5.sco.source",
        "media.class": "Audio/Source", "node.name": "whatever_in", "api.bluez5.codec": "msbc"}}},
    {"id": 902, "type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {
        "api.bluez5.address": "90:4c:c5:c8:46:bd", "factory.name": "api.bluez5.sco.sink",
        "media.class": "Audio/Sink", "node.name": "whatever_out", "api.bluez5.codec": "msbc"}}},
    {"id": 903, "type": "PipeWire:Interface:Node", "info": {"props": {   # A2DP 同一支手機：要排除
        "api.bluez5.address": "AA:BB:CC:DD:EE:FF", "factory.name": "api.bluez5.a2dp.source",
        "media.class": "Audio/Source", "node.name": "a2dp_in"}}},
    {"id": 904, "type": "PipeWire:Interface:Node", "info": {"props": {   # 別台裝置的 SCO：要排除
        "api.bluez5.address": "00:16:94:44:A3:47", "factory.name": "api.bluez5.sco.sink",
        "media.class": "Audio/Sink", "node.name": "other_out"}}},
    {"id": 911, "type": "PipeWire:Interface:Node", "info": {"props": {"application.process.id": "111"}}},
    {"id": 912, "type": "PipeWire:Interface:Node", "info": {"props": {"application.process.id": "222"}}},
    {"id": 921, "type": "PipeWire:Interface:Link", "info": {"output-node-id": 901, "input-node-id": 911, "state": "active"}},
    {"id": 922, "type": "PipeWire:Interface:Link", "info": {"output-node-id": 912, "input-node-id": 902, "state": "active"}},
]
f = pc.pw_sco_nodes(fake, "AA:BB:CC:DD:EE:FF")
check("辨識 SCO 收音", f.get("source", {}).get("id") == 901, f.get("source"))
check("辨識 SCO 播放", f.get("sink", {}).get("id") == 902, f.get("sink"))
check("路由驗證：兩條都在", pc.pw_route_ok(fake, 901, 902, 111, 222) is not None)
check("路由驗證：PID 不符就不過", pc.pw_route_ok(fake, 901, 902, 111, 999) is None)
check("路由驗證：少一條就不過", pc.pw_route_ok(fake[:-1], 901, 902, 111, 222) is None)

# 2. 真的 PipeWire：事件監看 + 路由（用 Pi 上現有的藍牙輸出節點，播靜音）
g = pc.PwGraph()
check("pw-dump 可用", g.available)
time.sleep(1.5)
check("pw-dump -m 監看中", g.monitoring())
sinks = [o for o in g.snapshot() if str(o.get("type", "")).endswith("Node")
         and pc._props(o).get("device.api") == "bluez5" and pc._props(o).get("media.class") == "Audio/Sink"]
tmp_mod = None
if not sinks:  # 沒有藍牙輸出時，建臨時虛擬輸出測真連線，測完移除
    r = subprocess.run(["pactl", "load-module", "module-null-sink", "sink_name=pwgraph_test"],
                       stdout=subprocess.PIPE, universal_newlines=True, env=pc.pulse_env())
    tmp_mod = r.stdout.strip()
    sinks = g.wait(lambda objs: [o for o in objs if pc._props(o).get("node.name") == "pwgraph_test"] or None, 5) or []
    print("沒有藍牙輸出，改用臨時虛擬輸出（module %s）" % tmp_mod)
if not sinks:
    print("SKIP 真節點測試")
else:
    snk = sinks[0]
    name = pc._props(snk)["node.name"]
    print("用 %s (id %s) 測" % (name, snk["id"]))
    t0 = time.time()
    p = subprocess.Popen(["pacat", "--playback", "--raw", "--format=s16le", "--rate=16000", "--channels=1",
                          "--device=%s" % name], stdin=subprocess.PIPE, env=pc.pulse_env())

    def feed():
        try:
            while p.poll() is None:
                p.stdin.write(b"\x00" * 640)
                p.stdin.flush()
                time.sleep(0.02)
        except Exception:
            pass
    import threading
    threading.Thread(target=feed, daemon=True).start()

    def linked(objs):
        nodes = {o["id"]: o for o in objs if str(o.get("type", "")).endswith("Node")}
        for o in objs:
            i = o.get("info") or {}
            if str(o.get("type", "")).endswith("Link") and i.get("input-node-id") == snk["id"] \
                    and str(pc._props(nodes.get(i.get("output-node-id"), {})).get("application.process.id")) == str(p.pid):
                return True
    r = g.wait(linked, 5)
    check("路由驗證（真連線、比對 pacat PID）", r, "%.2f 秒" % (time.time() - t0))
    check("仍是事件監看（不是輪詢）", g.monitoring())
    p.kill()
    p.wait()
    t1 = time.time()
    gone = g.wait(lambda objs: not linked(objs) or None, 5)
    check("pacat 結束後連線消失（釋放偵測）", gone, "%.2f 秒" % (time.time() - t1))
if tmp_mod:
    subprocess.run(["pactl", "unload-module", tmp_mod], env=pc.pulse_env())
g.close()
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
