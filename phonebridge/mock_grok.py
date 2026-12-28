# -*- coding: utf-8 -*-
"""mock_grok.py — 模擬 Grok Voice Agent realtime 端點，給 phonecall.py --sim 測試用（本機跑，websockets 15）。

用法：python mock_grok.py --port 6153 [--barge]   （只綁 127.0.0.1）
劇本：
  1. 連上送 session.created；收到 session.update 回 session.updated。
  2. 收到第一個 response.create -> 開場白（3 s 正弦波 audio delta + transcript）。
     --barge：送出 1 s 聲音後插一個 speech_started（模擬對方插話），
     收到 response.cancel 就停止送聲音、回 response.done(status=cancelled)；
     沒收到也會把剩下的聲音送完（client 應該丟掉）。
  3. 開場白之後累積約 2 s 輸入音訊 -> speech_started/stopped + 輸入轉寫
     -> 回應（聲音 + record_result function call，同時也放在 response.done.output 測去重）。
  4. 收到 function_call_output + response.create -> 說一句道別 + end_call function call。
  另送一個 mock.weird_event 測未知事件計數，並送一個 error 事件測 message 原文記錄。
"""
import argparse
import asyncio
import base64
import json
import math
import struct

from websockets.asyncio.server import serve

RATE = 16000
ARGS = None


def sine(sec, freq=440.0, amp=8000):
    n = int(RATE * sec)
    return b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))


async def handler(ws):
    st = {"phase": "init", "in_bytes": 0, "resp": 0, "cancel": False, "sent_audio": {}}
    print("[mock] 連線 auth=%s" % ("有" if ws.request.headers.get("Authorization", "").startswith("Bearer ") else "無"), flush=True)

    async def send(obj):
        await ws.send(json.dumps(obj, ensure_ascii=False))

    async def respond(text, audio_sec, fn=None, freq=440.0, barge_after=None):
        st["resp"] += 1
        st["cancel"] = False
        rid = "resp_%d" % st["resp"]
        await send({"type": "response.created", "response": {"id": rid, "status": "in_progress"}})
        pcm = sine(audio_sec, freq)
        step = RATE * 2 // 5  # 200 ms
        sent = 0
        for i in range(0, len(pcm), step):
            if st["cancel"]:
                break
            await send({"type": "response.output_audio.delta", "response_id": rid,
                        "delta": base64.b64encode(pcm[i:i + step]).decode()})
            sent += len(pcm[i:i + step])
            if barge_after is not None and sent >= barge_after * RATE * 2 and not st.get("barged"):
                st["barged"] = True
                print("[mock]    插話：送 speech_started（已送 %.1f s 聲音）" % (sent / RATE / 2), flush=True)
                await send({"type": "input_audio_buffer.speech_started"})
            await asyncio.sleep(0.05)
        st["sent_audio"][rid] = sent
        if st["cancel"]:
            print("[mock]    %s 被取消，只送了 %.1f s 聲音" % (rid, sent / RATE / 2), flush=True)
            await send({"type": "response.done", "response": {"id": rid, "status": "cancelled", "output": []}})
            return
        await send({"type": "response.output_audio_transcript.done", "response_id": rid, "transcript": text})
        output = [{"type": "message", "role": "assistant"}]
        if fn:
            name, args, cid = fn
            await send({"type": "response.function_call_arguments.done", "response_id": rid,
                        "name": name, "call_id": cid, "arguments": json.dumps(args, ensure_ascii=False)})
            output.append({"type": "function_call", "name": name, "call_id": cid,
                           "arguments": json.dumps(args, ensure_ascii=False)})
        await send({"type": "response.done", "response": {"id": rid, "status": "completed", "output": output}})

    async def heard():
        await send({"type": "input_audio_buffer.speech_started"})
        await asyncio.sleep(0.4)
        await send({"type": "input_audio_buffer.speech_stopped"})
        await send({"type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "我要訂明天晚上七點兩位"})
        await asyncio.sleep(0.3)
        st["phase"] = "recorded"
        await respond("好的，明天晚上七點兩位。", 0.6, freq=550.0,
                      fn=("record_result", {"summary": "訂位：明天晚上七點兩位",
                                            "details": {"time": "19:00", "people": 2}}, "call_rec_1"))

    tasks = set()

    def spawn(coro):
        t = asyncio.ensure_future(coro)
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    await send({"type": "session.created", "session": {"id": "sess_mock"}})
    await send({"type": "mock.weird_event", "x": 1})
    await send({"type": "error", "error": {"type": "invalid_request_error", "code": "mock_code",
                                           "message": "mock：這是測試用的錯誤訊息原文"}})
    async for raw in ws:
        ev = json.loads(raw)
        t = ev.get("type")
        if t != "input_audio_buffer.append":
            print("[mock] <- %s" % t, flush=True)
        if t == "session.update":
            s = ev.get("session", {})
            print("[mock]    voice=%s tools=%s input=%s" % (s.get("voice"), [x["name"] for x in s.get("tools", [])],
                                                         json.dumps(s.get("audio", {}).get("input"), ensure_ascii=False)), flush=True)
            await send({"type": "session.updated", "session": s})
        elif t == "conversation.item.create":
            item = ev.get("item", {})
            await send({"type": "conversation.item.created", "item": item})
            if item.get("type") == "function_call_output":
                print("[mock]    fn output %s %s" % (item.get("call_id"), item.get("output")), flush=True)
        elif t == "response.cancel":
            st["cancel"] = True
        elif t == "response.create":
            if st["phase"] == "init":
                st["phase"] = "greeted"
                st["in_bytes"] = 0
                spawn(respond("您好，我是AI語音助理，代主人打來想訂位。", 3.0,
                              barge_after=1.0 if ARGS.barge else None))
            elif st["phase"] == "recorded":
                st["phase"] = "bye"
                spawn(respond("好的，已幫您記下，謝謝，再見。", 0.8, freq=660.0,
                              fn=("end_call", {"reason": "完成"}, "call_end_1")))
        elif t == "input_audio_buffer.append":
            st["in_bytes"] += len(base64.b64decode(ev.get("audio", "")))
            if st["phase"] == "greeted" and st["in_bytes"] >= RATE * 2 * 2:
                st["phase"] = "heard"
                spawn(heard())
    print("[mock] 連線結束 收到音訊 %d bytes；各回應送出聲音 %s" % (
        st["in_bytes"], {k: round(v / RATE / 2, 2) for k, v in st["sent_audio"].items()}), flush=True)


async def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--barge", action="store_true")
    ARGS = ap.parse_args()
    async with serve(handler, "127.0.0.1", ARGS.port):
        print("[mock] listening 127.0.0.1:%d barge=%s" % (ARGS.port, ARGS.barge), flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
