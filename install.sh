#!/bin/bash
# 把 phonebridge 裝到目前帳號：~/phonebridge（程式）、~/.config/phonebridge（設定與金鑰）、systemd user 服務。
# 已存在的設定檔不會覆蓋。需要 sudo（D-Bus 權限檔、linger、hcitool）。
# 用法：bash install.sh [--with-muse]
set -eu
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/phonebridge"
CONF="$HOME/.config/phonebridge"
U="$(id -un)"
log() { echo "[install] $*"; }

log "1/6 套件（oFono、bluez、python3-dbus、websocket-client）"
sudo apt-get install -y ofono bluez python3 python3-dbus python3-websocket >/dev/null

log "2/6 程式 → $APP"
mkdir -p "$APP" "$APP/calls"
cp "$SRC"/phonebridge/*.py "$APP/"
mkdir -p "$APP/systemd" && cp "$SRC"/systemd/* "$APP/systemd/"
mkdir -p "$APP/tools" && cp "$SRC"/tools/pbadmin.sh "$APP/tools/" && chmod 755 "$APP/tools/pbadmin.sh"
[ -e "$APP/inbound_contacts.json" ] || cp "$SRC/examples/inbound_contacts.example.json" "$APP/inbound_contacts.json"
[ -e "$APP/inbound_faq.md" ] || cp "$SRC/examples/inbound_faq.example.md" "$APP/inbound_faq.md"

log "3/6 設定 → $CONF（金鑰請自己填，見 README）"
mkdir -p "$CONF" && chmod 700 "$CONF"
[ -e "$CONF/config.json" ] || cp "$SRC/examples/config.example.json" "$CONF/config.json"
[ -e "$CONF/allow.txt" ] || cp "$SRC/examples/allow.example.txt" "$CONF/allow.txt"

log "4/6 D-Bus：讓 $U 開機後就能呼叫 oFono"
sed "s/@USER@/$U/" "$SRC/examples/phonebridge-ofono.conf" | sudo tee /etc/dbus-1/system.d/phonebridge-ofono.conf >/dev/null
sudo systemctl reload dbus

log "5/6 systemd user 服務（沒登入也要跑 → linger）"
sudo loginctl enable-linger "$U"
mkdir -p "$HOME/.config/systemd/user"
for f in phoneanswer.service phoneadmin.service phonestatus.service phonebridge-cleanup.service phonebridge-cleanup.timer; do
  cp "$SRC/systemd/$f" "$HOME/.config/systemd/user/"
done
systemctl --user daemon-reload
systemctl --user enable --now phoneanswer.service phoneadmin.service phonestatus.service phonebridge-cleanup.timer

log "6/6 Muse 指令（選配）"
if [ "${1:-}" = "--with-muse" ]; then
  mkdir -p "$APP/muse/commands.d"
  sed "s#@HOME@#$HOME#g" "$SRC/muse/run.sh" > "$APP/muse/run.sh" && chmod 755 "$APP/muse/run.sh"
  for j in phone.call.json phone.result.json; do
    sed "s#@HOME@#$HOME#g" "$SRC/muse/commands.d/$j" > "$APP/muse/commands.d/$j"
  done
  if [ -d /etc/musegadget/commands.d ]; then
    sudo install -o root -g root -m 0644 "$APP"/muse/commands.d/*.json /etc/musegadget/commands.d/
    sudo systemctl restart musegadget
  else
    log "找不到 /etc/musegadget：先裝 Muse gadget SDK，再重跑 bash install.sh --with-muse"
  fi
else
  log "略過（要裝請加 --with-muse）"
fi

log "完成。下一步：填金鑰、設定 iphone_mac、改 allow.txt；音訊走 PipeWire 請看 audio_switch/。"
