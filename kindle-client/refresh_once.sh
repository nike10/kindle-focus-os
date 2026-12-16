#!/bin/sh
# One-shot refresh for testing from KUAL
BOARD_URL="http://192.168.1.40:8080/board.png?preset=basic&landscape=1&density=glance"
TMP_IMG="/tmp/board.png"
FBINK_BIN="/mnt/us/extensions/MRInstaller/bin/fbink"

if ! [ -x "$FBINK_BIN" ]; then
    FBINK_BIN="$(command -v fbink 2>/dev/null || echo /mnt/us/koreader/fbink)"
fi

lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null || true
sleep 6

if curl -fsSL --max-time 20 "$BOARD_URL" -o "$TMP_IMG"; then
    "$FBINK_BIN" -c -f -g "file=$TMP_IMG,w=800,h=600"
else
    "$FBINK_BIN" -m -y 2 "Refresh failed - check URL or Wi-Fi"
fi
