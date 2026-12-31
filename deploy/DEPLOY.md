# Deploy 24/7 miễn phí — không cần bật PC

Bot cần **một máy chạy liên tục** (vì core dùng Chromium để qua Cloudflare).
Dưới đây là các cách **0 đồng**, xếp theo độ khuyên dùng.

**KHÔNG THẺ QUỐC TẾ + KHÔNG ĐIỆN THOẠI CŨ → dùng Cách B (GitHub Actions). 0 đồng, 0 thẻ, 0 máy.**

| Cách | Miễn phí | Chạy 24/7 | Cần gì |
|---|---|---|---|
| **A. Điện thoại Android cũ + Termux** | vĩnh viễn | ✅ thật | 1 máy Android cũ + Wi-Fi + sạc |
| **B. GitHub Actions (repo PUBLIC)** ← DÙNG CÁI NÀY | vĩnh viễn | ⚠️ cron 5 phút, có thể trễ 5-15' | Chỉ cần tài khoản GitHub |
| C. Oracle Cloud Always Free | vĩnh viễn | ✅ | Cần thẻ Visa/MC để xác minh |
| D. VPS VN rẻ (~40k/tháng) | ❌ | ✅ | Trả tiền |

---

## Cách A — Điện thoại Android cũ + Termux (khuyên dùng khi không có thẻ)

1. Cài **F-Droid** → trong đó cài `Termux` và `Termux:Boot`.
2. Mở Termux, chép thư mục `tiktok_buff_bot` vào (cách dễ nhất: `termux-setup-storage` rồi `cp -r /sdcard/Download/tiktok_buff_bot ~/`).
3. Chạy 1 lệnh:
   ```bash
   cd ~/tiktok_buff_bot && bash deploy/termux_setup.sh
   ```
   Script tự cài python + chromium, tạo `run_termux.sh`, và tạo hook tự chạy khi reboot.
4. Chạy thử: `bash ~/tiktok_buff_bot/run_termux.sh`
   Log đúng: `Bot chạy: @Bufftiktokksbot | còn 5 lượt`
5. Giữ sống: `termux-wake-lock`, và vào **Cài đặt → Pin → Termux → Không hạn chế**.
6. Mở `Termux:Boot` 1 lần để nó nhận hook → reboot điện thoại là bot tự lên.

⚠️ Cắm sạc 24/7, dùng Wi-Fi nhà (IP dân cư → Cloudflare Turnstile dễ qua hơn VPS).

---

## Cách B — GitHub Actions, repo PUBLIC (không cần máy nào) — ĐANG DÙNG

### Các bước (làm trên web github.com, không cần git)
1. Tạo repo **Public** (New repository → Public → Create).
2. Giải nén `tiktok_buff_bot.zip`, kéo **toàn bộ nội dung thư mục** (gồm cả thư mục ẩn `.github`)
   thả vào trang "uploading an existing file" → Commit.
   (Nếu web không nhận thư mục ẩn `.github`: vào Actions → New workflow → set up a workflow yourself,
    dán nội dung `deploy/github-actions-bot.yml`, đổi tên file thành `.github/workflows/bot.yml`.)
3. Settings → Secrets and variables → Actions → New repository secret:
   Name = `BOT_TOKEN`, Value = token bot (BotFather /token).
4. Actions → workflow `buffbot` → Run workflow (chạy ngay lần đầu).
5. Xem log: thấy `Bot chạy: @Bufftiktokksbot | còn 5 lượt` là sống.

### Vận hành
- Mỗi job chạy tối đa ~5h30 rồi tự thoát; cron 5 phút lại dựng job mới → gần như 24/7.
- Số lượt lưu trong cache của Actions (restore/save tự động), không mất giữa các lần chạy.
- ⚠️ 60 ngày repo không có commit thì GitHub tự TẮT workflow → vào Actions bật lại (1 click).
- ⚠️ Muốn giữ workflow luôn bật: thỉnh thoảng vào repo sửa README 1 chữ rồi commit.
- ⚠️ Tin nhắn user gửi lúc bot ngủ sẽ được Telegram xếp hàng (24h) → xử lý ở nhịp sau.
  Job bị cắt giữa lúc đang buff thì lệnh đó fail → user gửi lại.

- Repo **private** chỉ được 2000 phút/tháng (≈ 33 giờ) → không đủ 24/7.
- Repo **public** → số phút Actions **không giới hạn** (runner chuẩn). Token vẫn nằm trong Secrets, không lộ.

Cách làm: tạo repo public → đẩy `tiktok_buff_bot` lên → chép `deploy/github-actions-bot.yml`
thành `.github/workflows/bot.yml` → Settings → Secrets → `BOT_TOKEN` = token bot → bật workflow.

Hạn chế: cron chạy trễ 5-10 phút, mỗi lần thức cài lại Chromium (~1 phút), job bị cắt giữa lúc
đang buff thì lệnh đó fail → user gửi lại.

---


## Cách C — Oracle Cloud Always Free (nếu sau này có thẻ)
1. Đăng ký tại cloud.oracle.com (chọn **Always Free**).
2. Create Instance → Image: **Ubuntu 24.04 (aarch64)** → Shape: **VM.Standard.A1.Flex**
   (4 OCPU / 24GB là hạn mức free) → tải về khoá SSH → Create.
3. SSH vào: `ssh -i khoa.key ubuntu@IP_CUA_MAY`

### b) Đưa code lên
Từ PC, chép thư mục bot:
```bash
scp -i khoa.key -r tiktok_buff_bot ubuntu@IP_CUA_MAY:~/
```
Nhớ dán token mới (sau khi `/revoke`) vào `tiktok_buff_bot/token.txt`.

### c) Cài 1 lệnh
```bash
cd ~/tiktok_buff_bot
sudo bash deploy/setup_oracle.sh
```
Script tự: cài thư viện Chromium → tạo venv → tải Chromium → tạo user `bot` →
cài systemd service (`Restart=always`) → bật chạy ngay và **tự chạy khi reboot**.

### d) Kiểm tra
```bash
journalctl -u buffbot -f          # xem log
systemctl status buffbot          # trạng thái
sudo systemctl stop buffbot       # tắt hẳn
```
Log đúng: `Bot chạy: @Bufftiktokksbot | còn 5 lượt`.

⚠️ Nhớ mở port 443/80 ở Security List chỉ khi cần; bot dùng long-polling nên **không cần mở port nào**.

---

## Cách 2 — Docker (VPS bất kỳ, hoặc Oracle)

```bash
cd tiktok_buff_bot
echo "BOT_TOKEN=9188647805:AAn..." > token.env
cd deploy
docker compose up -d --build
docker compose logs -f
```
`restart: unless-stopped` → tự bật lại khi crash/reboot. `state.json` nằm ở `deploy/data/`.

---

## Cách 3 — GitHub Actions (không cần server)

⚠️ Repo **private** chỉ có 2000 phút/tháng (~33 giờ) → không đủ 24/7.
Dùng repo **public** → số phút Actions không giới hạn (token vẫn để trong Secrets, an toàn).

1. Đẩy thư mục `tiktok_buff_bot` lên một repo **public**.
2. Chép `deploy/github-actions-bot.yml` → `.github/workflows/bot.yml`.
3. Repo → Settings → Secrets and variables → Actions → New secret:
   `BOT_TOKEN` = token bot.
4. Actions → bật workflow. Cứ 10 phút bot thức ~1 lần, chạy tối đa ~5 tiếng 30 rồi tự thoát,
   vòng sau lại chạy tiếp.

Hạn chế: tin nhắn gửi lúc bot ngủ sẽ được Telegram xếp hàng và xử lý ở nhịp sau;
nếu job bị cắt giữa lúc đang buff thì lệnh đó fail → bảo user gửi lại.

---

## Cách 4 — Termux (bản ngắn)

Xem **Cách A** ở trên — đã có script `deploy/termux_setup.sh` làm hết.

```bash
pkg install python chromium x11-repo -y
pip install requests playwright
bash deploy/termux_setup.sh
termux-wake-lock
```

---

## Sau khi deploy

- Token đã lộ trong chat → BotFather → `/revoke` → dán token mới vào `token.txt`
  (hoặc secret `BOT_TOKEN`), rồi `sudo systemctl restart buffbot`.
- Hết lượt: bot **ngưng nhận buff**, vẫn trả lời "hết lượt" và chờ admin.
  Nạp thêm: nhắn `/nap 10` cho bot (admin), hoặc
  `sudo -u bot /opt/tiktok_buff_bot/.venv/bin/python /opt/tiktok_buff_bot/buff_bot.py --nap 10`
  rồi `sudo systemctl restart buffbot`.
- Nếu Cloudflare Turnstile liên tục timeout trên VPS: thử
  `Environment=BOT_HEADLESS=0` + `xvfb-run` trong service, hoặc dùng proxy dân cư
  (`Environment=BOT_PROXY=http://user:pass@ip:port`).
