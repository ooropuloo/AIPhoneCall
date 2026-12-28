#!/bin/sh
# 讓 agent（Muse、Claude Code…）不開網頁就能讀改代接設定；走的是設定網頁 phoneadmin（:8791）同一組 API。
# 密碼從 ~/.config/phonebridge/admin_password 讀，經 stdin 交給 curl，不會出現在指令列、也不用交給 AI。
#
# 用法：
#   pbadmin.sh get                         讀全部（號碼表、知識庫、代接開關、最近來電）
#   pbadmin.sh set contacts <檔案|->       {"contacts":[{"number","name","answer","greeting","note"}...]}  ※整份取代
#   pbadmin.sh set faq      <檔案|->       {"faq":"知識庫全文"}                                          ※整份取代
#   pbadmin.sh set inbound  <檔案|->       {"enabled":true,"ring_sec":12,"unknown":false,"hidden":false}
set -eu
BASE="${PB_ADMIN_URL:-http://127.0.0.1:8791}"
CONF="${PHONEBRIDGE_CONF:-$HOME/.config/phonebridge}"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT INT TERM

usage() { sed -n '2,10p' "$0" >&2; exit 2; }
[ $# -ge 1 ] || usage

python3 -c 'import json,sys; print(json.dumps({"password": open(sys.argv[1], encoding="utf-8").read().strip()}))' \
    "$CONF/admin_password" |
  curl -sf -c "$JAR" -H 'X-PB: 1' -H 'Content-Type: application/json' --data-binary @- "$BASE/api/login" >/dev/null ||
  { echo "pbadmin: 登入失敗（phoneadmin 有在跑嗎？密碼檔 $CONF/admin_password）" >&2; exit 1; }

case "$1" in
  get)
    curl -sf -b "$JAR" "$BASE/api/data" ;;
  set)
    [ $# -ge 2 ] || usage
    case "$2" in contacts|faq|inbound) ;; *) usage ;; esac
    curl -sS -b "$JAR" -H 'X-PB: 1' -H 'Content-Type: application/json' --data-binary @"${3:--}" "$BASE/api/$2" ;;
  *) usage ;;
esac
echo
