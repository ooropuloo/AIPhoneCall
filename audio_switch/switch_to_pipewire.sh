#!/bin/bash
# 切到 PipeWire 0.3.65（bullseye-backports）＋WirePlumber，藍牙通話走 oFono 後端並開 mSBC。
# 切換前請自行備份 /etc/pulse、/etc/bluetooth、~/.config/pulse 與已安裝套件清單（dpkg -l）。
set -eu
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
log() { echo "[switch] $*"; }

log "1/4 安裝 PipeWire 0.3.65＋WirePlumber（來源：archive.debian.org bullseye-backports）"
sudo apt-get -o Acquire::Check-Valid-Until=false update -qq 2>/dev/null || true
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -t bullseye-backports \
  pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth >/dev/null

log "2/4 WirePlumber 藍牙設定：oFono 後端＋mSBC"
mkdir -p "$HOME/.config/wireplumber/bluetooth.lua.d"
cat > "$HOME/.config/wireplumber/bluetooth.lua.d/51-phonebridge.lua" <<EOF
bluez_monitor.properties["bluez5.enable-msbc"] = true
bluez_monitor.properties["bluez5.enable-sbc-xq"] = true
bluez_monitor.properties["bluez5.hfphsp-backend"] = "ofono"
EOF

log "3/4 停 PulseAudio、啟用 PipeWire"
systemctl --user mask --now pulseaudio.socket pulseaudio.service >/dev/null 2>&1 || true
systemctl --user unmask pipewire-pulse.socket pipewire-pulse.service wireplumber.service >/dev/null 2>&1 || true
systemctl --user daemon-reload
systemctl --user enable --now pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service
systemctl --user restart pipewire pipewire-pulse wireplumber
sleep 4

log "4/4 檢查"
pactl info | grep -E "Server Name"
for u in pulseaudio pipewire pipewire-pulse wireplumber; do echo "$u $(systemctl --user is-active $u)"; done
log "iPhone 要在 PipeWire 起來之後才（重）連，mSBC 才會在連線時協商"
