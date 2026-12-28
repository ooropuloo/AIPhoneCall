# 架構與流程

**設計原則：日常操作與設定都由語音助理 agent（Muse 或類似的 agent）代勞，人只要用說的。**
設定網頁（:8791）是給人「看紀錄、檢查、備援」用的；號碼表、知識庫、代接開關，都應該讓 agent 透過同一組 API 幫你改。

## 1. 架構圖

圖以樹莓派版為例；ESP32 版（開發中）的元件對照見 [esp32/README.md](../esp32/README.md)，對 agent 的介面相同。

```mermaid
flowchart TB
  user(["👤 使用者<br/>用說的"])
  agent["🤖 語音助理 agent<br/>Muse／Claude Code／其他"]
  other(["☎️ 對方<br/>店家、同事、陌生來電"])

  subgraph PI["Raspberry Pi Zero 2 W"]
    direction TB
    cmd["Muse 指令<br/>phone.call／phone.result"]
    pbadmin["tools/pbadmin.sh<br/>改設定"]
    admin["phoneadmin :8791<br/>設定 API＋網頁"]
    cfg[("設定<br/>號碼表 inbound_contacts.json<br/>知識庫 inbound_faq.md<br/>config.json／allow.txt")]
    bridge["phonecall.py<br/>撥號＋即時語音橋接"]
    ans["phoneanswer.py<br/>漏接偵測"]
    audio["oFono＋PipeWire<br/>HFP／mSBC 16 kHz"]
  end

  iphone["📱 iPhone<br/>藍牙免持"]
  ai["☁️ 語音 AI<br/>Gemini Live／Grok Voice"]

  user -- "幫我打給…／以後老李打來就說…" --> agent
  agent -- "打電話、查結果" --> cmd --> bridge
  agent -- "改號碼表、知識庫、開關" --> pbadmin --> admin --> cfg
  user -. "看紀錄、備援" .-> admin
  cfg --> bridge
  cfg --> ans
  ans -- "響 N 秒沒人接" --> bridge
  bridge <--> audio
  audio <-- "藍牙 HFP" --> iphone
  iphone <-- "電信／LINE" --> other
  bridge <-- "WebSocket 即時語音" --> ai
```

## 2. 用說的完成設定（建議的主要流程）

```mermaid
sequenceDiagram
  autonumber
  actor U as 使用者
  participant A as 語音助理 agent
  participant P as Pi：pbadmin.sh → phoneadmin
  participant F as 設定檔

  U->>A: 「以後老李 0922-000-111 打來，跟他說貨明天到」
  A->>P: pbadmin.sh get（讀目前號碼表）
  P-->>A: 號碼表、知識庫、代接開關
  A->>U: 覆述：「新增老李，開場白…，交代：貨明天到。要存嗎？」
  U->>A: 「好」
  A->>P: pbadmin.sh set contacts（整份號碼表＋老李）
  P->>F: 檢查格式 → 當天第一次改先備份 → 寫入
  P-->>A: ok＋最新設定
  A->>U: 「存好了，下一通來電就生效」
```

撥號白名單 `allow.txt` 刻意**不開放 API**：新增可撥號碼要使用者自己確認（例如 agent 用 system.run 修改前，先在對話裡問過）。

## 3. 代打電話

```mermaid
sequenceDiagram
  autonumber
  actor U as 使用者
  participant A as 語音助理 agent
  participant C as phonecall.py
  participant I as iPhone（HFP）
  participant O as 對方
  participant G as 語音 AI

  U->>A: 「幫我打給餐廳訂明晚七點兩位」
  A->>U: 覆述號碼與內容，等使用者同意
  A->>C: phone.call(number, task, caller)
  C->>C: 檢查白名單（不在名單直接拒絕）
  C-->>A: 立刻回 call_id（電話在背景進行）
  C->>I: 撥號（oFono Dial）
  I->>O: 響鈴、接通
  C->>G: 開 WebSocket，送任務提示詞
  loop 通話中（延遲約 0.7～1 秒）
    O->>C: 對方聲音（SCO → PipeWire）
    C->>G: 16 kHz PCM
    G->>C: AI 回答的聲音
    C->>O: 送回電話
  end
  G->>C: end_call（任務完成）
  C->>I: 掛斷，存逐字稿＋錄音
  A->>C: phone.result(call_id)
  C-->>A: 結果、逐字稿
  A->>U: 「訂好了，明晚七點兩位，姓王」
```

## 4. 漏接代接

```mermaid
flowchart TD
  ring["📞 來電響鈴（oFono 看到 incoming）"] --> enabled{"代接有開？<br/>inbound.enabled"}
  enabled -- 否 --> s1["不處理，照常響"]
  enabled -- 是 --> wait["等 ring_sec 秒"]
  wait --> picked{"本人已接、<br/>或對方掛了？"}
  picked -- 是 --> s2["不處理"]
  picked -- 否 --> inlist{"在號碼表裡？"}
  inlist -- 是 --> ansf{"這個號碼設成<br/>answer=false？"}
  ansf -- 是 --> s3["不處理"]
  ansf -- 否 --> greet["用這個人的<br/>開場白與交代"]
  inlist -- 否 --> hidq{"隱藏號碼？<br/>（LINE 來電也是）"}
  hidq -- 是 --> hid{"hidden 有開？"}
  hidq -- 否 --> unk{"unknown 有開？"}
  hid -- 否 --> s4["不處理"]
  unk -- 否 --> s5["不處理"]
  hid -- 是 --> faq["預設開場白＋知識庫"]
  unk -- 是 --> faq
  greet --> talk["AI 接起來對話、留言<br/>不透露密碼、帳號、付款資料"]
  faq --> talk
  talk --> save["存逐字稿、錄音<br/>agent／網頁可查"]
```

## 5. 元件對照

| 元件 | 檔案 | 說明 |
|---|---|---|
| 撥號與語音橋接 | `phonebridge/phonecall.py` | 子指令 `call`、`muse-call`、`muse-result`、`status`、`cleanup` |
| 漏接偵測 | `phonebridge/phoneanswer.py` | systemd user 服務，每 3 秒查 oFono，每輪重讀設定 |
| 設定 API＋網頁 | `phonebridge/phoneadmin.py` | `GET /api/data`；`POST /api/{login,contacts,faq,inbound}`（需 `X-PB: 1` 標頭＋登入 cookie） |
| agent 改設定 | `tools/pbadmin.sh` | 包裝上面的 API，密碼從檔案讀，不經過 AI |
| 狀態頁 | `phonebridge/phonestatus.py` | 唯讀 `:8790/status` |
| Muse 指令 | `muse/commands.d/*.json` | 語音助理看得懂的工具說明 |

## 6. 還沒做的（歡迎自己接）

- **任務需求、知識庫（RAG）**：目前只是把 FAQ 純文字放進提示詞。接資料庫、行事曆、向量檢索請改 `build_inbound_instructions()` 與撥出任務的 `--task` 組法。
- **專用的 `phone.config` Muse 指令**：目前 agent 是透過 `system.run` 執行 `pbadmin.sh`。做成專用指令，可以讓 agent 不用有 shell 權限。
