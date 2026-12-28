# ESP32 版（開發中）

目標：用一顆 ESP32 取代樹莓派，做到同樣的「AI 代打電話、漏接代接、agent 用說的改設定」，成本更低、插電就能用。

> 🚧 這個資料夾目前只有設計說明，程式還沒放上來。完成後會在主 README 的「支援平台」表標成可用。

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

想一起做、或需要客製硬體版本，歡迎聯絡（見主 README「需要幫忙安裝？」）。
