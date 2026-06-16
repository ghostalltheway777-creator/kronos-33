#!/usr/bin/env bash
# Kronos — opsætning på Oracle Cloud (Ubuntu 22.04/24.04, ARM eller x86).
# Køres som din almindelige bruger (ubuntu) på serveren:
#   bash setup-server.sh
set -euo pipefail

APP_DIR=/opt/kronos
USER_NAME=$(whoami)

echo "── 1/5: Systempakker ──────────────────────────────────"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip curl

echo "── 2/5: Appen til $APP_DIR ────────────────────────────"
sudo mkdir -p "$APP_DIR"
sudo chown "$USER_NAME" "$APP_DIR"
# Filerne forventes allerede uploadet til ~/kronos-upload (se README)
cp -r ~/kronos-upload/. "$APP_DIR/"

echo "── 3/5: Python-miljø ──────────────────────────────────"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

echo "── 4/5: cloudflared ───────────────────────────────────"
ARCH=$(dpkg --print-architecture)   # arm64 eller amd64
curl -fsSL -o /tmp/cloudflared.deb \
  "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}.deb"
sudo dpkg -i /tmp/cloudflared.deb
# Tunnel-filer forventes uploadet til ~/.cloudflared (se README)
sed -i "s|C:\\\\Users\\\\ghost\\\\.cloudflared|/home/$USER_NAME/.cloudflared|g" ~/.cloudflared/config.yml

echo "── 5/5: systemd-services ──────────────────────────────"
sudo cp "$APP_DIR/deploy/kronos.service" /etc/systemd/system/
sudo sed -i "s|__USER__|$USER_NAME|g" /etc/systemd/system/kronos.service
sudo cloudflared --config "/home/$USER_NAME/.cloudflared/config.yml" service install || true
sudo systemctl daemon-reload
sudo systemctl enable --now kronos cloudflared

echo ""
echo "✅ Færdig! Tjek status med:"
echo "   systemctl status kronos cloudflared"
echo "   og åbn https://project-stargate.uk"
