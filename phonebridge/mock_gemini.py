# -*- coding: utf-8 -*-
"""mock_gemini.py — 模擬 Gemini Live API（BidiGenerateContent）給 phonecall.py --backend gemini --sim 測試（本機，websockets 15）。

用法：python mock_gemini.py --port 6153 [--barge] [--text] [--reject-setup]   （只綁 127.0.0.1）
  伺服器訊息預設用「二進位 frame」送（真 Gemini 也常這樣），--text 改用文字 frame。
劇本：
  1. 收 setup -> 回 setupComplete；另送一個未知欄位 mockWeird 和 usageMetadata。
  2. clientContent（開場通知）-> 開場白：24 kHz 正弦波 1.5 s + outputTranscription 分兩段 + turnComplete。
     --barge：開場白 3 s，送出 1.0 s 後改送 serverContent.interrupted=true。
  3. 上行音訊自己做能量 VAD：講 ≥0.3 s 後靜音 0.6 s -> inputTranscription（兩段）
     -> 模型回合：0.6 s 聲音 + 轉寫 + toolCall record_result（BLOCKING，等 toolResponse）
     -> 0.8 s 聲音「好的，謝謝您。」+ toolCall end_call -> 等 toolResponse -> turnComplete。
     這一句沒有「再見」，client 應該用 clientContent 補一句道別。
  4. clientContent（道別提示）-> 1.0 s 聲音「好的，謝謝您，再見。」+ turnComplete。
  --reject-setup：收到 setup 就用 close code 1007 + reason 關線（測錯誤記錄）。
"""
import argparse
import asyncio
import audioop
import base64
import json
import math
import struct
from urllib.parse import parse_qs, urlparse

from websockets.asyncio.server import serve

IN_RATE = 16000
OUT_RATE = 24000
ARGS = None


def sine(sec, freq=440.0, amp=8000, rate=OUT_RATE):
    n = int(rate * sec)
    return b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))


async def handler(ws):
    q = parse_qs(urlparse(ws.request.path).query)
    print("[gmock] 連線 path=%s key=%s" % (urlparse(ws.request.path).path, "有" if q.get("key") else "無"), flush=True)
    st = {"phase": "init", "speech": 0.0, "silence": 0.0, "interrupted": False, "sent_audio": []}
    waits = {}
    tasks = set()

    async def send(obj):
        data = json.dumps(obj, ensure_ascii=False)
        await ws.send(data if ARGS.text else data.encode("utf-8"))

    def spawn(coro):
        t = asyncio.ensure_future(coro)
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    async def speak(sec, text, freq=440.0, interrupt_after=None):
        pcm = sine(sec, freq)
        step = OUT_RATE * 2 // 5  # 200 ms
        half = len(text) // 2
        await send({"serverContent": {"outputTranscription": {"text": text[:half]}}})
        sent = 0
        for i in range(0, len(pcm), step):
            if interrupt_after is not None and sent >= interrupt_after * OUT_RATE * 2:
                print("[gmock]    送出 %.1f s 後 interrupted" % (sent / OUT_RATE / 2), flush=True)
                await send({"serverContent": {"interrupted": True}})
                st["sent_audio"].append(round(sent / OUT_RATE / 2, 2))
                return False
            await send({"serverContent": {"modelTurn": {"parts": [{"inlineData": {
                "mimeType": "audio/pcm;rate=24000", "data": base64.b64encode(pcm[i:i + step]).decode()}}]}}})
            sent += len(pcm[i:i + step])
            await asyncio.sleep(0.05)
        await send({"serverContent": {"outputTranscription": {"text": text[half:]}}})
        st["sent_audio"].append(round(sent / OUT_RATE / 2, 2))
        return True

    async def tool(fid, name, args):
        ev = asyncio.Event()
        waits[fid] = ev
        await send({"toolCall": {"functionCalls": [{"id": fid, "name": name, "args": args}]}})
        try:
            await asyncio.wait_for(ev.wait(), 5)
        except asyncio.TimeoutError:
            print("[gmock]    !! 等不到 %s 的 toolResponse" % fid, flush=True)

    async def turn_done():
        await send({"serverContent": {"generationComplete": True}})
        await send({"serverContent": {"turnComplete": True}})
        await send({"usageMetadata": {"totalTokenCount": 123}})

    async def greeting():
        if ARGS.barge:
            await speak(3.0, "您好，我是AI語音助理，代主人打來想訂位。")
        else:
            await speak(1.5, "您好，我是AI語音助理，代主人打來想訂位。")
            await turn_done()

    async def greeting_barge():
        await speak(3.0, "您好，我是AI語音助理，代主人打來想訂位。", interrupt_after=1.0)

    async def user_turn():
        await send({"serverContent": {"inputTranscription": {"text": "我要訂明天"}}})
        await asyncio.sleep(0.15)
        await send({"serverContent": {"inputTranscription": {"text": "晚上七點兩位"}}})
        await asyncio.sleep(0.15)
        await speak(0.6, "好的，明天晚上七點兩位。", freq=550.0)
        await tool("fc_rec_1", "record_result", {"summary": "訂位：明天晚上七點兩位",
                                                 "details": json.dumps({"time": "19:00", "people": 2})})
        await speak(0.8, "好的，謝謝您。", freq=600.0)
        await tool("fc_end_1", "end_call", {"reason": "完成"})
        await turn_done()

    async def bye():
        await speak(1.0, "好的，謝謝您，再見。", freq=660.0)
        await turn_done()

    async for raw in ws:
        msg = json.loads(raw)
        if "setup" in msg:
            s = msg["setup"]
            print("[gmock] <- setup model=%s modalities=%s speech=%s" % (
                s.get("model"), s.get("generationConfig", {}).get("responseModalities"),
                json.dumps(s.get("generationConfig", {}).get("speechConfig"), ensure_ascii=False)), flush=True)
            print("[gmock]    tools=%s" % [(f["name"], f.get("behavior"), list(f["parameters"]["properties"]))
                                          for f in s["tools"][0]["functionDeclarations"]], flush=True)
            print("[gmock]    inTx=%s outTx=%s rtic=%s sysInstr=%d 字" % (
                "inputAudioTranscription" in s, "outputAudioTranscription" in s,
                json.dumps(s.get("realtimeInputConfig"), ensure_ascii=False),
                len(s["systemInstruction"]["parts"][0]["text"])), flush=True)
            if ARGS.reject_setup:
                await ws.close(1007, "mock: Request contains an invalid argument.")
                return
            await send({"setupComplete": {}})
            await send({"mockWeird": {"x": 1}})
            continue
        if "clientContent" in msg:
            cc = msg["clientContent"]
            text = "".join(p.get("text", "") for t in cc.get("turns", []) for p in t.get("parts", []))
            print("[gmock] <- clientContent turnComplete=%s：%s" % (cc.get("turnComplete"), text), flush=True)
            if "接起" in text and st["phase"] == "init":
                st["phase"] = "greeted"
                spawn(greeting_barge() if ARGS.barge else greeting())
            elif "道別" in text:
                st["phase"] = "bye"
                spawn(bye())
            continue
        if "toolResponse" in msg:
            for fr in msg["toolResponse"].get("functionResponses", []):
                print("[gmock] <- toolResponse id=%s name=%s response=%s" % (
                    fr.get("id"), fr.get("name"), json.dumps(fr.get("response"), ensure_ascii=False)), flush=True)
                if fr.get("id") in waits:
                    waits[fr["id"]].set()
            continue
        if "realtimeInput" in msg:
            au = msg["realtimeInput"].get("audio") or {}
            if au.get("mimeType") != "audio/pcm;rate=16000":
                print("[gmock]    !! mimeType=%s" % au.get("mimeType"), flush=True)
            pcm = base64.b64decode(au.get("data", ""))
            dur = len(pcm) / 2 / IN_RATE
            if audioop.rms(pcm, 2) > 300:
                st["speech"] += dur
                st["silence"] = 0.0
            else:
                st["silence"] += dur
                if st["phase"] == "greeted" and st["speech"] >= 0.3 and st["silence"] >= 0.6:
                    st["phase"] = "heard"
                    print("[gmock]    偵測到對方講完（講了 %.1f s）" % st["speech"], flush=True)
                    spawn(user_turn())
            continue
        print("[gmock] <- 未知訊息 %s" % list(msg), flush=True)
    print("[gmock] 連線結束；各段送出聲音（秒）%s" % st["sent_audio"], flush=True)


async def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--barge", action="store_true")
    ap.add_argument("--text", action="store_true")
    ap.add_argument("--reject-setup", action="store_true")
    ARGS = ap.parse_args()
    async with serve(handler, "127.0.0.1", ARGS.port, max_size=None):
        print("[gmock] listening 127.0.0.1:%d barge=%s text=%s reject=%s" % (
            ARGS.port, ARGS.barge, ARGS.text, ARGS.reject_setup), flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
