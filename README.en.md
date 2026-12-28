[繁體中文](README.md) | **English**

# AIPhoneCall — Let AI make and answer phone calls for you

A small device pairs with your phone as a Bluetooth hands-free unit (HFP) and streams call audio to a real-time cloud voice AI, so the AI can:

- **Make calls for you**: say "call XXX and ask what time they open tomorrow"; the AI dials, talks, hangs up and reports back.
- **Answer missed calls**: if you don't pick up within N seconds, the AI answers, asks what the call is about and takes a message. Greetings and tone can be set per caller.
- **Web settings**: edit the contact list and knowledge base and view call logs at `http://<pi>:8791/` on your LAN.
- **Let a voice assistant run it (recommended)**: with a Muse gadget or any agent that can run commands, you dial, check results and update contacts and the knowledge base just by talking. No settings page needed.

Uses your own phone and phone number. No telephony provider (Twilio etc.), no app on the phone, no jailbreak.

![How it works](docs/img/overview_how.jpg)

![Set it up by talking](docs/img/overview_setup.jpg)

<sub>Illustrations are AI-generated, with labels added separately (in Chinese). They do not show the actual hardware.</sub>

## Videos (Chinese)

| Video | Facebook | YouTube |
|---|---|---|
| Making calls with AI (full tutorial) | [Watch](https://www.facebook.com/reel/1481852697403808) | [Watch](https://youtu.be/NLdgxuJdbPs) |
| AI books a table using my phone | [Watch](https://www.facebook.com/reel/1154149787212103) | [Watch](https://youtube.com/shorts/vPo3Fql3XyE) |
| I missed a call, the AI answered it | [Watch](https://www.facebook.com/reel/2755002134972299) | [Watch](https://youtube.com/shorts/T87evBKlBg8) |

> [!CAUTION]
> This project is provided "as is". **How anyone uses this repository, and any consequences, are solely the user's responsibility and have nothing to do with the author or MF AI 開搞.** Follow your local laws.

## Platforms

| Platform | Status | Location |
|---|---|---|
| **Raspberry Pi** (tested on Zero 2 W) | ✅ Working, used daily by the author | `phonebridge/`, `install.sh` (all instructions below are for this version) |
| **ESP32** (original ESP32; needs Bluetooth Classic) | 🙋 Wanted: the author has no board. Implement it with the skill and Claude Code or Codex, then send a PR | [`esp32/`](esp32/README.md) |

All platforms share one design: dial allowlist, contact list, knowledge base, AI prompts, and an API that lets an agent change settings.

📐 **Architecture and flow diagrams**: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)  📖 **Case study (how we use Muse to run it)**: [docs/CASE_STUDY.md](docs/CASE_STUDY.md) (both in Chinese)

```mermaid
flowchart LR
  user(["👤 You: just talk"]) --> agent["🤖 Muse / other agent"]
  agent -- "phone.call / phone.result" --> pi["Pi Zero 2 W<br/>phonebridge"]
  agent -- "pbadmin.sh settings" --> pi
  pi <-- "Bluetooth HFP mSBC" --> iphone["📱 iPhone"] <-- "phone / LINE" --> other(["☎️ Other party"])
  pi <-- "WebSocket real-time voice" --> ai["☁️ Cloud voice AI"]
```

Measured (Dec 2026): AI response latency about 0.65–0.97 s. LINE calls can be answered too (they show up as hidden numbers).

> ⚠ **Task requirements and knowledge retrieval (RAG) are not really implemented.** There is just a plain-text FAQ (`inbound_faq.md`) and a contact list (`inbound_contacts.json`) inserted into the prompt. For databases, calendars or vector search, build your own (entry points: `build_inbound_instructions()` in `phonecall.py`, and `--task` for outgoing calls).

## Hardware and software (Raspberry Pi version)

| Item | Tested version |
|---|---|
| Raspberry Pi Zero 2 W | Raspberry Pi OS 11 (bullseye) armhf, Python 3.9 |
| Bluetooth stack | BlueZ 5.55, oFono 1.31 |
| Audio | PipeWire 0.3.65 + WirePlumber (bullseye-backports), HFP via the oFono backend, mSBC |
| Phone | iPhone (Android should work but is untested) |
| AI | A real-time cloud voice AI (bring your own API key; let your agent pick and configure it, see the skill) |

The AI prompts are written in Traditional Chinese for Taiwanese Mandarin. For other languages, ask your agent to translate the prompts in `phonecall.py`.

## Install with your Claude Code (fastest)

Copy `skill/ai-phone-call/` into `~/.claude/skills/`, then tell Claude Code "install AIPhoneCall on my Raspberry Pi". The skill walks it through installing and verifying, helps with day-to-day settings and explains usage. If you have an ESP32, it can also guide an ESP32 implementation and PR. The skill is in Chinese, which agents read fine.

## Manual install (Raspberry Pi version)

```bash
git clone https://github.com/ooropuloo/AIPhoneCall.git && cd AIPhoneCall
bash audio_switch/switch_to_pipewire.sh   # one-time: PulseAudio → PipeWire + mSBC (back up first)
bash install.sh                            # add --with-muse to install the Muse commands too
```

Then:

1. **Choose a voice AI and enter the key**: let your agent do it, following section A-4 of the [skill](skill/ai-phone-call/SKILL.md). You type the key yourself; it stays on the device and never goes through the AI.
2. **Web settings password**: `~/.config/phonebridge/admin_password`.
3. **Pair the iPhone**: pair with `bluetoothctl`, then put the iPhone's Bluetooth MAC in `iphone_mac` in `~/.config/phonebridge/config.json`. Set `default_caller` to your name (the AI says "I'm the AI assistant of ...").
4. **Dial allowlist**: `~/.config/phonebridge/allow.txt`, one number per line. **If the file doesn't exist, all dialing is refused.**
5. **Missed-call answering**: set `inbound.enabled` to `true` in `config.json`. `unknown` / `hidden` decide whether to answer unknown and hidden numbers (LINE calls count as hidden). Settings are re-read on every poll, no restart needed.

## Let an agent manage settings (recommended)

```bash
~/phonebridge/tools/pbadmin.sh get                                   # contacts, knowledge base, answering switch, recent calls
echo '{"enabled":true,"ring_sec":12,"unknown":true,"hidden":false}' | ~/phonebridge/tools/pbadmin.sh set inbound -
```

Muse runs it with its built-in `system.run`; other agents can run it over ssh. The script reads the password from a file, so it is never given to the AI. See section 2 of [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and section B of the skill.

## Command line

```bash
cd ~/phonebridge
python3 phonecall.py call --number 0900000000 --task "Ask about opening hours tomorrow" --caller "Mr. Wang"
python3 phonecall.py call --sim calls/<some call>/in.wav  # no dialing, simulate with a recording
python3 phonecall.py call --sim x.wav --inbound           # simulate answering an incoming call
python3 test_pwroute.py                                   # self-test the whole audio chain without dialing
```

Each call is logged in `~/phonebridge/calls/<id>/` (`call.json` transcript, `run.log`, `in.wav` / `out.wav` recordings).

## Pitfalls we hit (BlueZ 5.55 + iOS)

- **iPhone refuses HFP reconnects initiated by the Pi** (Connection refused). After the Pi reboots, tap the Pi in iPhone Settings → Bluetooth.
- **Start PipeWire before the iPhone connects**, so mSBC is negotiated at connect time. In the wrong order you fall back to CVSD 8 kHz.
- When the phone is the AG, the SCO nodes are `Stream/Output/Audio` / `Stream/Input/Audio` and don't appear in `pactl list sources/sinks`. The program creates null-sinks and routes both streams there.
- **AccessDenied from oFono when the user service starts at boot**: oFono only allows root and the console user by default. `install.sh` installs `/etc/dbus-1/system.d/phonebridge-ofono.conf` to allow the current account.
- `sudo -n hcitool` sets SCO routing, so the account needs passwordless sudo for that one command.
- **Don't use `btmgmt unpair`**: it can delete the whole device folder (including the HFP LinkKey), forcing a re-pair.

## Disclaimer

This software is provided "AS IS" without any warranty (see sections 7 and 8 of [Apache-2.0](LICENSE)). **How it is used and all consequences are solely the user's responsibility and have nothing to do with the author or MF AI 開搞.** Anything the AI says during a call does not represent the author. The author will never use AI to call you to sell anything or ask for your information.

## Safety tips

- Only dial allowlisted numbers, and have a person confirm each outgoing task.
- The prompts tell the AI not to commit to prices or contracts and not to ask for or give payment details, accounts, verification codes or passwords. In testing, callers who tried to extract a Gmail password and an IP address were refused. Test again for your own use.
- **Calls are recorded.** Recording and disclosure laws vary; check yours. Have the greeting say it's an AI assistant.
- Keep the web settings page on your LAN; don't expose it to the internet.

## Muse gadget (optional)

`muse/` holds command definitions for the Muse gadget SDK (`phone.call`, `phone.result`). The SDK is not included; install it per Muse's instructions, then run `bash install.sh --with-muse`.

## Need help installing?

Don't want to wrestle with Bluetooth, audio and API keys? **MF AI 開搞 offers paid installation and setup**:

- Remote or on-site installation on your Raspberry Pi, with iPhone pairing, AI key and answering rules
- A knowledge base and greetings written for your business, connected to Muse or your existing agent
- **Prompt tuning and testing**: we adjust the AI's rules for your use case and run real attack calls (fishing for info, asking for personal data, trying to override the AI's instructions) to make sure it doesn't get fooled
- Custom features: calendar, customer data (RAG), multiple phones, LINE official account flows, and more

Contact (either one):

- 📝 Sign-up form (in Chinese): <https://docs.google.com/forms/d/e/1FAIpQLSd6itwsGu2fmOihcIRnjeHVGWdS93Bda6WOnyp62FvCvR2IWA/viewform>
- 💬 Message the Facebook page "MF AI 開搞"

## Follow MF AI 開搞

We share hands-on AI projects (AI phone calls, hardware, video automation, ...):

- Facebook: <https://www.facebook.com/61594628407625>
- YouTube: <https://www.youtube.com/@MFAIKaigao>

## License

[Apache License 2.0](LICENSE): free for personal, company and commercial use, modification and distribution. Keep the copyright and license notices.
To save time on installation and tuning, or for custom features, [contact us via the form](https://docs.google.com/forms/d/e/1FAIpQLSd6itwsGu2fmOihcIRnjeHVGWdS93Bda6WOnyp62FvCvR2IWA/viewform).

Copyright 2026 MF AI 開搞
