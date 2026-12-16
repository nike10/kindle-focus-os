#!/bin/sh
# Kindle 10th Gen (Jailbroken) — 5-Hour Wake, Refresh & Deep-Sleep Loop
# Requires: jailbroken Kindle (e.g., WinterBreak on 5.17.1.0.3) + FBInk + curl
#
# Install FBInk via MRPI or KUAL, copy this script to /mnt/us/kindle-focus/refresh_board.sh
# Edit BOARD_URL below to point to your cloud server (or local PC while testing).

BOARD_URL="http://192.168.1.40:8080/board.png?preset=basic&landscape=1&density=glance"
SLEEP_SECONDS=18000   # 5 hours = 18000 seconds
TMP_IMG="/tmp/board.png"
FBINK_BIN="/mnt/us/extensions/MRInstaller/bin/fbink"

# Fallback if fbink is in PATH or /mnt/us/koreader
if ! [ -x "$FBINK_BIN" ]; then
    FBINK_BIN="$(command -v fbink 2>/dev/null || echo /mnt/us/koreader/fbink)"
fi

echo "Starting Kindle Focus OS 5-hour loop..."

# Stop Amazon UI & screensaver framework so it doesn't override the screen
stop lab126_gui 2>/dev/null || true

while true; do
    # Ensure Wi-Fi is up and wait briefly for DHCP
    lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null || true
    sleep 8

    if curl -fsSL --max-time 20 "$BOARD_URL" -o "$TMP_IMG"; then
        "$FBINK_BIN" -c -f -g "file=$TMP_IMG,w=800,h=600"
    else
        "$FBINK_BIN" -m -y 2 "Sync failed - retrying next cycle"
    fi

    # Turn off Wi-Fi before deep sleep to save maximum battery
    lipc-set-prop com.lab126.cmd wirelessEnable 0 2>/dev/null || true
    sleep 2

    # Suspend to RAM until hardware RTC alarm fires in 5 hours
    if command -v rtcwake >/dev/null 2>&1; then
        rtcwake -m mem -s "$SLEEP_SECONDS"
    else
        sleep "$SLEEP_SECONDS"
    fi
done
