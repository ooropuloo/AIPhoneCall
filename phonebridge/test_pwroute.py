# -*- coding: utf-8 -*-
"""不用 iPhone 的端到端測試：用 pw-cat 做兩條帶 iPhone 屬性的假 SCO 串流（跟 PipeWire 0.3.65
在手機為 AG 時建的一樣：Stream/Output/Audio＝iPhone 傳來、Stream/Input/Audio＝送往 iPhone），
走 phonecall.py 的實際函式：辨識 -> 建虛擬裝置 -> 改接 -> parec/pacat -> 整條鏈驗證 -> 收尾。
假 iPhone 播 440 Hz，我們播 880 Hz；最後量 parec 收到的和假 iPhone 錄到的主頻。
用法（Pi）：XDG_RUNTIME_DIR=/run/user/1000 python3 test_pwroute.py"""
import importlib.util, math, os, struct, subprocess, sys, threading, time, wave

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pc", os.path.join(here, "phonecall.py"))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
MAC = "AA:BB:CC:DD:EE:FF"
ok = True


def check(name, cond, detail=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail) if detail else ""))


def tone(freq, sec):
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / 16000)))
                    for i in range(int(16000 * sec)))


def dominant(pcm):
    """在 300–1200 Hz 掃 10 Hz 一格，回傳能量最大的頻率（Goertzel）。"""
    n = len(pcm) // 2
    x = struct.unpack("<%dh" % n, pcm[:n * 2])[-16000:]
    if not x or max(abs(v) for v in x) < 200:
        return None
    best, bf = 0, None
    for f in range(300, 1210, 10):
        w = 2 * math.cos(2 * math.pi * f / 16000)
        s1 = s2 = 0.0
        for v in x:
            s0 = v + w * s1 - s2
            s2, s1 = s1, s0
        p = s1 * s1 + s2 * s2 - w * s1 * s2
        if p > best:
            best, bf = p, f
    return bf


procs = []
g = pc.PwGraph()
check("PipeWire 可用", g.available)
try:
    pc.pw_setup_virtual()
    w = wave.open("/tmp/fake_phone_440.wav", "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(tone(440, 12)); w.close()
    props_src = '{ api.bluez5.address="%s" factory.name="api.bluez5.sco.source" api.bluez5.codec="msbc" }' % MAC
    props_snk = '{ api.bluez5.address="%s" factory.name="api.bluez5.sco.sink" api.bluez5.codec="msbc" }' % MAC
    env = pc.pulse_env()
    procs.append(subprocess.Popen(["pw-cat", "--playback", "-P", props_src, "/tmp/fake_phone_440.wav"], env=env))
    procs.append(subprocess.Popen(["pw-cat", "--record", "-P", props_snk, "--rate", "16000", "--channels", "1",
                                   "--format", "s16", "/tmp/fake_phone_heard.wav"], env=env))
    t0 = time.time()
    found = g.wait(lambda objs: (lambda f: f if len(f) == 2 else None)(pc.pw_sco_nodes(objs, MAC)), 15)
    check("辨識假 SCO 串流（屬性比對）", found, "%.2f 秒 %s" % (time.time() - t0,
          found and {k: (v["id"], v["cls"]) for k, v in found.items()}))
    src, snk, rx_id, tx_id = pc.pw_route_phone(g, found)
    check("改接到虛擬裝置", src and snk, "%s / %s" % (src, snk))

    got = bytearray()
    parec = subprocess.Popen(["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1",
                              "--device=%s" % src, "--latency-msec=40"], stdout=subprocess.PIPE, env=env)
    pacat = subprocess.Popen(["pacat", "--playback", "--raw", "--format=s16le", "--rate=16000", "--channels=1",
                              "--device=%s" % snk, "--latency-msec=60"], stdin=subprocess.PIPE, env=env)
    procs += [parec, pacat]
    threading.Thread(target=lambda: [got.extend(parec.stdout.read(640)) for _ in iter(int, 1)], daemon=True).start()
    t_play = tone(880, 8)

    def feed():
        for i in range(0, len(t_play), 640):
            try:
                pacat.stdin.write(t_play[i:i + 640]); pacat.stdin.flush()
            except Exception:
                return
            time.sleep(0.019)
    threading.Thread(target=feed, daemon=True).start()
    t1 = time.time()
    route = g.wait(lambda objs: pc.pw_chain_ok(objs, found["source"]["id"], rx_id, parec.pid, pacat.pid,
                                               tx_id, found["sink"]["id"]), 5)
    check("整條鏈路由驗證", route, "%.2f 秒，另外接到=%s" % (time.time() - t1, route and route["leak"]))
    check("iPhone 聲音沒外漏到喇叭／耳機", route is not None and not route["leak"])
    time.sleep(4)
    f_in = dominant(bytes(got))
    check("parec 收到假 iPhone 的 440 Hz", f_in and abs(f_in - 440) <= 10, "主頻 %s Hz，%d bytes" % (f_in, len(got)))
finally:
    for p in procs:
        try:
            p.terminate(); p.wait(timeout=3)
        except Exception:
            pass
    time.sleep(0.5)
    try:
        rd = wave.open("/tmp/fake_phone_heard.wav", "rb")
        heard = rd.readframes(rd.getnframes()); rd.close()
        f_out = dominant(heard)
        check("假 iPhone 錄到我們的 880 Hz", f_out and abs(f_out - 880) <= 10, "主頻 %s Hz" % f_out)
    except Exception as e:
        check("假 iPhone 錄到我們的 880 Hz", False, e)
    n = pc.pw_unload_virtual()
    gone = g.wait(lambda objs: not pc.pw_sco_nodes(objs, MAC) or None, 5)
    left = [o for o in g.snapshot() if pc._props(o).get("node.name") in (pc.VSINK_RX, pc.VSINK_TX)]
    check("收尾：虛擬裝置移除、假串流消失", n == 2 and gone and not left, "移除 %d 個，殘留 %d" % (n, len(left)))
    g.close()
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
