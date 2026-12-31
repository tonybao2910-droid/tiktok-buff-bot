#!/usr/bin/env bash
# Cài đặt bot chạy vĩnh viễn trên Ubuntu/Debian (Oracle Cloud Always Free, VPS, máy nhà).
# Cách dùng:
#   sudo bash deploy/setup_oracle.sh
# Yêu cầu: đã copy thư mục tiktok_buff_bot lên máy, trong đó có token.txt hợp lệ.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/tiktok_buff_bot}"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="buffbot"

echo "==> 1/7 Cài gói hệ thống"
apt-get update -y
apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip ca-certificates curl fonts-liberation \
  fonts-noto-color-emoji libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
  libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 \
  libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 libatspi2.0-0 xvfb

echo "==> 2/7 Tạo user hệ thống 'bot'"
id -u bot >/dev/null 2>&1 || useradd -r -m -s /bin/bash bot

echo "==> 3/7 Copy code vào $APP_DIR"
mkdir -p "$APP_DIR"
if [ "$SRC_DIR" != "$APP_DIR" ]; then
  cp -r "$SRC_DIR"/. "$APP_DIR"/
fi
rm -rf "$APP_DIR/deploy" "$APP_DIR/__pycache__"
chown -R bot:bot "$APP_DIR"

echo "==> 4/7 Tạo venv + cài Python deps"
cd "$APP_DIR"
sudo -u bot python3 -m venv .venv
sudo -u bot ./.venv/bin/pip install --upgrade pip
sudo -u bot ./.venv/bin/pip install -r requirements.txt playwright

echo "==> 5/7 Tải Chromium cho Playwright (của user bot)"
sudo -u bot env PLAYWRIGHT_BROWSERS_PATH="$APP_DIR/.pw-browsers" \
  ./.venv/bin/playwright install chromium

echo "==> 6/7 Cài systemd service (tự chạy khi reboot + tự restart khi crash)"
install -m 644 "$SRC_DIR/deploy/buffbot.service" /etc/systemd/system/${SERVICE_NAME}.service
systemctl daemon-reload
systemctl enable ${SERVICE_NAME}.service
systemctl restart ${SERVICE_NAME}.service

echo "==> 7/7 Kiểm tra"
sleep 5
systemctl --no-pager --full status ${SERVICE_NAME}.service || true
grep -q "^\s*BOT_TOKEN" "$APP_DIR/token.txt" 2>/dev/null || echo "Nhắc: nhớ dán token vào $APP_DIR/token.txt"
echo
echo "Xong. Xem log:  journalctl -u ${SERVICE_NAME} -f"
echo "Dừng bot:       systemctl stop ${SERVICE_NAME}"
echo "Nạp thêm lượt:  cd $APP_DIR && sudo -u bot ./.venv/bin/python buff_bot.py --nap 10 (rồi systemctl restart ${SERVICE_NAME})"
