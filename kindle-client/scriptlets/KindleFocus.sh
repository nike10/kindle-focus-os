#!/bin/sh
# Name: Kindle Focus OS (Auto Loop)
# Author: Kindle Focus OS
# Icon: data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=

LOG_FILE="/mnt/us/kindle-focus/loop.log"
CFG_FILE="/mnt/us/kindle-focus/config.sh"
FBINK="/mnt/us/libkh/bin/fbink"
TMP_IMG="/tmp/board.png"

if [ "$1" != "--detached" ]; then
    if command -v setsid >/dev/null 2>&1; then
        setsid sh /mnt/us/documents/KindleFocus.sh --detached >/dev/null 2>&1 </dev/null &
    else
        nohup sh /mnt/us/documents/KindleFocus.sh --detached >/dev/null 2>&1 </dev/null &
    fi
    exit 0
fi

sleep 2
mkdir -p /mnt/us/kindle-focus
exec >>"$LOG_FILE" 2>&1
echo "=== Started Kindle Focus OS at $(date) ==="

[ -f "$CFG_FILE" ] && . "$CFG_FILE"
SLEEP_SECONDS="${SLEEP_SECONDS:-7200}"
FRONTLIGHT_LEVEL="${FRONTLIGHT_LEVEL:-0}"

# Switch UI cleanly to blank webview, hide statusbar & pause powerd (keep framework alive for instant exit!)
stop statusbar >/dev/null 2>&1 || true
lipc-set-prop com.lab126.appmgrd start app://com.lab126.webview/?url=about:blank >/dev/null 2>&1 || true
sleep 2
lipc-set-prop com.lab126.powerd flIntensity "$FRONTLIGHT_LEVEL" 2>/dev/null || true
stop powerd >/dev/null 2>&1 || true

restore_kindle_ui() {
    echo "[$(date)] Exiting Dashboard Mode -> restoring Kindle UI..."
    lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null || true
    lipc-set-prop com.lab126.wifid enable 1 2>/dev/null || true
    start powerd >/dev/null 2>&1 || true
    start statusbar >/dev/null 2>&1 || true
    lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home >/dev/null 2>&1 || true
    xrefresh >/dev/null 2>&1 || true
}

get_battery_pct() {
    b=$(gasgauge-info -s 2>/dev/null | tr -cd '0-9')
    [ -z "$b" ] && b=$(cat /sys/class/power_supply/*/capacity 2>/dev/null | head -n 1 | tr -cd '0-9')
    [ -z "$b" ] && b=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null | tr -cd '0-9')
    echo "$b"
}

fetch_and_draw() {
    BAT=$(get_battery_pct)
    FETCH_URL="$BOARD_URL"
    if [ -n "$BAT" ]; then
        case "$BOARD_URL" in
            *\?*) FETCH_URL="${BOARD_URL}&bat=${BAT}" ;;
            *)    FETCH_URL="${BOARD_URL}?bat=${BAT}" ;;
        esac
    fi

    # Fast path if Wi-Fi is already up
    if curl -fsSLk --connect-timeout 5 --max-time 20 "$FETCH_URL" -o "$TMP_IMG"; then
        "$FBINK" -c -f -g "file=$TMP_IMG" >/dev/null 2>&1
        echo "[$(date)] Screen updated (fast path, bat=${BAT:-?}%, url ok)."
        return 0
    fi

    # Otherwise bring Wi-Fi up and wait for association + DHCP
    lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null || true
    lipc-set-prop com.lab126.wifid enable 1 2>/dev/null || true
    lipc-set-prop com.lab126.cmd ensureConnection wifi >/dev/null 2>&1 || true

    attempt=0
    while [ "$attempt" -lt 8 ]; do
        sleep 3
        state=$(lipc-get-prop com.lab126.wifid cmState 2>/dev/null)
        if [ "$state" = "CONNECTED" ] && ifconfig wlan0 2>/dev/null | grep -q "inet addr:"; then
            if curl -fsSLk --connect-timeout 5 --max-time 20 "$FETCH_URL" -o "$TMP_IMG"; then
                "$FBINK" -c -f -g "file=$TMP_IMG" >/dev/null 2>&1
                echo "[$(date)] Screen updated (attempt $((attempt + 1)), bat=${BAT:-?}%)."
                return 0
            fi
        fi
        attempt=$((attempt + 1))
    done

    echo "[$(date)] curl failed after retries for $FETCH_URL"
    "$FBINK" -c -m -y 2 "Sync failed - press Power to exit" >/dev/null 2>&1
    return 1
}

while true; do
    [ -f "$CFG_FILE" ] && . "$CFG_FILE"
    echo "[$(date)] Refresh cycle starting..."
    fetch_and_draw

    sleep 2
    echo "[$(date)] Entering deep sleep for ${SLEEP_SECONDS}s on /dev/rtc1 (press Power button anytime to exit)..."
    t_before=$(date +%s)
    rtcwake -d /dev/rtc1 -m mem -s "$SLEEP_SECONDS"
    rc=$?
    t_after=$(date +%s)
    elapsed=$((t_after - t_before))
    echo "[$(date)] Woke up: rc=$rc elapsed=${elapsed}s"

    # If suspend failed (e.g. USB plugged in), stay on dashboard until user taps the screen to exit
    if [ "$rc" -ne 0 ] && [ "$elapsed" -lt 5 ]; then
        echo "[$(date)] Suspend unavailable (USB plugged in?) - tap screen to exit dashboard"
        dd if=/dev/input/event2 bs=16 count=1 >/dev/null 2>&1
        restore_kindle_ui
        exit 0
    fi

    # If woken early by Power Button, exit cleanly back to Kindle Library!
    min_alarm=$((SLEEP_SECONDS - 120))
    if [ "$elapsed" -lt "$min_alarm" ]; then
        restore_kindle_ui
        exit 0
    fi
done
