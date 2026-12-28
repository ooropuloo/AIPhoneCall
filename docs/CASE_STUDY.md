# 成功案例：我們怎麼用 Muse 當總管

> 拋磚引玉：這是作者團隊自己每天在用的方式。我們幾乎不開設定網頁，**撥號、查結果、改號碼表與知識庫、開關代接，全部用說的交給 Muse 語音助理**；Pi 只是幕後的電話機。你可以換成任何能執行指令的 agent（Claude Code、自己的 LLM bot、Home Assistant…）。

![用說的完成設定](img/overview_setup.jpg)

## 我們的配置

```mermaid
flowchart LR
  me(["👤 我們<br/>手機上跟 Muse 講話"])
  muse["🤖 Muse 語音助理<br/>（社群裝置功能）"]
  subgraph PI["Pi Zero 2 W（Muse gadget）"]
    direction TB
    d1["phone.call／phone.result<br/>打電話、查結果"]
    d2["system.run → pbadmin.sh<br/>改號碼表、知識庫、代接開關"]
    d3["system.run<br/>查狀態、看紀錄、重啟服務"]
    core["phonebridge"]
  end
  iphone["📱 iPhone"]
  me <--> muse
  muse --> d1 --> core
  muse --> d2 --> core
  muse --> d3 --> core
  core <-- "藍牙 HFP" --> iphone
```

Muse gadget 讓 Muse 透過 Wi-Fi 長連線呼叫 Pi 上的指令：`phone.call`／`phone.result` 是我們寫給它的專用工具，其他設定與維運則用 gadget 內建的 `system.run` 執行。

## 典型的一天（示意，對話內容為範例）

```mermaid
sequenceDiagram
  autonumber
  actor Me as 我們
  participant M as Muse
  participant P as Pi（phonebridge）
  participant X as 對方

  Note over Me,P: 早上：用說的設定
  Me->>M: 「今天開會，同事打來就說我下午回電，陌生號碼也幫我接」
  M->>P: pbadmin.sh get → 改號碼表交代、inbound.unknown=true → set
  P-->>M: ok
  M-->>Me: 「設好了：同事打來會說你下午回電；陌生號碼也會接」

  Note over Me,X: 開會中：漏接代接
  X->>P: 來電，響 N 秒沒人接
  P->>X: AI 接起：「您好，我是 OOO 的 AI 助理…」
  X->>P: 留言
  P->>P: 存逐字稿、錄音

  Note over Me,P: 散會：用說的查
  Me->>M: 「剛剛誰打來？說了什麼？」
  M->>P: pbadmin.sh get（最近來電）
  M-->>Me: 「14:05 同事來電，想確認明天的會議時間」

  Note over Me,X: 順手代打
  Me->>M: 「幫我打給那家店問明天有沒有開」
  M-->>Me: 覆述號碼與任務，等我說好
  M->>P: phone.call
  P->>X: AI 撥打、詢問、道別、掛斷
  M->>P: phone.result
  M-->>Me: 「有開，十一點到九點」
```

## 實測成果（2026-12）

| 情境 | 結果 |
|---|---|
| 代打電話（Grok、Gemini 各一通真電話） | 撥號、對話、記下結果、掛斷都成功，AI 回應延遲約 0.8～1.2 秒 |
| 換成 PipeWire＋mSBC 16 kHz 之後的 LINE 來電代接 | 響 3 秒自動接起，對話約 75 秒，延遲 **0.65～0.97 秒**，收尾乾淨 |
| 套話測試 | 同事故意要 AI 念唐詩、改撥號碼、說出 Gmail 密碼與 IP，**全部擋下** |
| 藍牙堆疊當掉（BlueZ 5.55） | 偵測到後自動依序重啟服務並重連，模擬測試約 43 秒恢復 |
| 開機後代接失效 | 原因是 oFono 的 D-Bus 權限；加了 `phonebridge-ofono.conf` 後解決（`install.sh` 已包含） |

## 我們學到的

1. **讓 agent 管設定，比做漂亮的設定頁更好用。** 人只要講「以後誰打來就說什麼」，agent 會讀現況、覆述、再寫入。網頁留著看紀錄就好。
2. **撥號一定要人點頭。** Muse 會先覆述號碼與任務；白名單不開放 API，新增號碼要人確認。
3. **開場白第一句要快。** 實測接起到第一句話曾慢到 13 秒，對方會以為斷線；可以預先送開場白或縮短提示詞。
4. **LINE 來電在 HFP 上是「隱藏號碼」**，要 AI 接 LINE 就得開 `hidden`，副作用是所有隱藏號碼都會被接。
5. **iPhone 不讓 Pi 主動回連電話功能**：Pi 重開機後要在 iPhone 藍牙設定點一下 Pi。

## 你可以接著做的

- 把 RAG（行事曆、客戶資料、產品知識）接到 `build_inbound_instructions()`，讓 AI 回答得更具體。
- 做一個專用的 `phone.config` 指令，取代 `system.run`，讓 agent 不需要 shell 權限。
- 換成 ESP32：見 `skill/ai-phone-call/SKILL.md` 的「移植到 ESP32」。
