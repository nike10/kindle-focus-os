#!/bin/sh
# Name: Refresh Dashboard Now
# Author: Kindle Focus OS
# Icon: data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=

CFG_FILE="/mnt/us/kindle-focus/config.sh"
FBINK="/mnt/us/libkh/bin/fbink"
TMP_IMG="/tmp/board.png"

if [ "$1" != "--detached" ]; then
    if command -v setsid >/dev/null 2>&1; then
        setsid sh /mnt/us/documents/KindleFocus_Once.sh --detached >/dev/null 2>&1 </dev/null &
    else
        nohup sh /mnt/us/documents/KindleFocus_Once.sh --detached >/dev/null 2>&1 </dev/null &
    fi
    exit 0
fi

sleep 2
[ -f "$CFG_FILE" ] && . "$CFG_FILE"
stop statusbar >/dev/null 2>&1 || true
lipc-set-prop com.lab126.appmgrd start app://com.lab126.webview/?url=about:blank >/dev/null 2>&1 || true
sleep 2

ok=0
if curl -fsSLk --connect-timeout 5 --max-time 20 "$BOARD_URL" -o "$TMP_IMG"; then
    ok=1
else
    lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null || true
    lipc-set-prop com.lab126.wifid enable 1 2>/dev/null || true
    lipc-set-prop com.lab126.cmd ensureConnection wifi >/dev/null 2>&1 || true
    i=0
    while [ "$i" -lt 6 ]; do
        sleep 3
        if curl -fsSLk --connect-timeout 5 --max-time 20 "$BOARD_URL" -o "$TMP_IMG"; then
            ok=1
            break
        fi
        i=$((i + 1))
    done
fi

if [ "$ok" -eq 1 ]; then
    "$FBINK" -c -f -g "file=$TMP_IMG" >/dev/null 2>&1
    dd if=/dev/input/event2 bs=16 count=1 >/dev/null 2>&1
else
    "$FBINK" -c -m -y 2 "Sync failed - tap screen to return" >/dev/null 2>&1
    dd if=/dev/input/event2 bs=16 count=1 >/dev/null 2>&1
fi

lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home >/dev/null 2>&1 || true
start statusbar >/dev/null 2>&1 || true
xrefresh >/dev/null 2>&1 || true
