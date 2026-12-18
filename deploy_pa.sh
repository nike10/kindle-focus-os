#!/bin/sh
set -e

APP_DIR="${APP_DIR:-$HOME/kindle-focus}"
PA_USER="${PA_USER:-nike1302}"
WSGI_FILE="/var/www/${PA_USER}_pythonanywhere_com_wsgi.py"
APP_URL="https://${PA_USER}.pythonanywhere.com"

cd "$APP_DIR"
git pull --ff-only
touch "$WSGI_FILE"
sleep 2
curl -fsS "${APP_URL}/healthz"
echo ""
tail -n 8 "/var/log/${PA_USER}.pythonanywhere.com.server.log" 2>/dev/null || true
