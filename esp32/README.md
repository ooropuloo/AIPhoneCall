# ESP32 版（徵求實作）

目標：用一顆 ESP32 取代樹莓派，做到同樣的「AI 代打電話、漏接代接、agent 用說的改設定」，成本更低、插電就能用。

> 🙋 **作者目前手邊沒有 ESP32 板子**，這裡只有設計說明。
> 有興趣的人歡迎接手：把 [`skill/ai-phone-call/`](../skill/ai-phone-call/SKILL.md) 交給你的 Claude Code 或 Codex，跟它說「照 skill 的 C 節實作 ESP32 版」，在真板子上打通後提 PR。

## 提 PR 前請確認

1. 程式放在 `esp32/`（ESP-IDF 專案），附燒錄與設定步驟。
2. 在真板子上實測：真的撥出一通、接起一通，附上逐字稿或 log 片段（號碼、金鑰請遮掉）。
3. 設定 API 沿用 `/api/data`、`/api/contacts`、`/api/faq`、`/api/inbound` 的格式，讓 `tools/pbadmin.sh` 與 agent 不用改。
4. 撥號白名單照 Pi 版「檔案不存在就拒絕撥號」的原則。
5. PR 說明寫板子型號、ESP-IDF 版本、手機型號、用的語音 AI。

## 選對晶片

通話要走藍牙 HFP，需要**傳統藍牙（BR/EDR）**：

| 晶片 | 能不能用 |
|---|---|
| **ESP32**（原版，例如 ESP32-WROVER，建議帶 PSRAM） | ✅ 有傳統藍牙 |
| ESP32-S3／C3／C6／H2 | ❌ 只有 BLE，做不到 HFP |

## 跟樹莓派版的對照

| 樹莓派版 | ESP32 版 |
|---|---|
| oFono（HFP Hands-Free 角色） | ESP-IDF Bluedroid `esp_hf_client`（範例 `examples/bluetooth/bluedroid/classic_bt/hfp_hf`），開 `CONFIG_BT_HFP_WBS_ENABLE` 取得 mSBC 16 kHz |
| PipeWire SCO 路由 | HFP 音訊走 HCI（`esp_hf_client_register_data_callback`），在程式裡直接拿到／送出 PCM |
| `phonecall.py` 的 WebSocket 橋接 | `esp_websocket_client`＋TLS 連 Gemini Live；上行 16 kHz PCM，下行 24 kHz 要降到 16 kHz |
| 撥號、接聽、掛斷 | `esp_hf_client_dial()`、`esp_hf_client_answer_call()`、`esp_hf_client_reject_call()`；來電事件 `ESP_HF_CLIENT_RING_IND_EVT`、來電號碼 CLIP |
| `config.json`、`allow.txt`、號碼表、知識庫 | NVS 或 SPIFFS |
| `phoneadmin`（:8791）＋`tools/pbadmin.sh` | 小型 HTTP API，沿用同樣的路徑與 JSON 格式（`/api/data`、`/api/contacts`、`/api/faq`、`/api/inbound`），agent 不用改 |
| Muse gadget（`phone.call`／`phone.result`） | Muse 的 ESP32 gadget SDK，註冊同名指令 |

## 已知要注意的

- Wi-Fi 和傳統藍牙共用天線，要開 coexistence；通話中 Wi-Fi 頻寬會變小。
- TLS＋WebSocket＋音訊緩衝在沒有 PSRAM 的板子上 RAM 很緊。
- 提示詞與流程建議先在樹莓派版調好，再搬過來。

需要客製硬體版本，也歡迎[填表找我們](https://docs.google.com/forms/d/e/1FAIpQLSd6itwsGu2fmOihcIRnjeHVGWdS93Bda6WOnyp62FvCvR2IWA/viewform)。
