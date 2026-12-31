#!/data/data/com.termux/files/usr/bin/bash
# Cài bot lên điện thoại Android cũ bằng Termux (0 đồng, không cần thẻ).
# Cách dùng:  bash termux_setup.sh
set -e

echo "== 1/5 Cập nhật gói =="
pkg update -y || true
pkg install -y python git x11-repo termux-services

echo "== 2/5 Cài Chromium của Termux =="
pkg install -y chromium

echo "== 3/5 Cài thư viện Python =="
pip install --upgrade pip
pip install requests playwright

echo "== 4/5 Tìm Chromium =="
CHROME_BIN="$(command -v chromium || command -v chromium-browser || true)"
if [ -z "$CHROME_BIN" ]; then
  echo "KHONG tim thay chromium. Thu: pkg install chromium"
  exit 1
fi
echo "Chromium: $CHROME_BIN"

echo "== 5/5 Tạo file chạy + tự khởi động =="
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cat > "$DIR/run_termux.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$DIR"
export BOT_HEADLESS=1
export BOT_CHROME_PATH="$CHROME_BIN"
export BOT_BLOCK_IMAGES=1
exec python buff_bot.py
EOF
chmod +x "$DIR/run_termux.sh"

# Tự chạy khi điện thoại khởi động lại (cần cài app Termux:Boot từ F-Droid)
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/buffbot.sh <<EOF
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
bash "$DIR/run_termux.sh" >> "$DIR/bot.log" 2>&1
EOF
chmod +x ~/.termux/boot/buffbot.sh

echo
echo "XONG. Chạy thử:  bash $DIR/run_termux.sh"
echo "Tự chạy khi reboot: cài thêm app Termux:Boot (F-Droid), mở 1 lần rồi cấp quyền."
echo "Nhớ: tắt tối ưu pin cho Termux (Settings > Battery > Unrestricted)."
