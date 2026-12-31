# Bot Telegram buff TikTok

Bot nhận yêu cầu buff qua Telegram, dựa trên core `tik-pc.py` (tikfollowers.com + tikfames.com).

## Cài đặt (VPS / PC chạy 24/7)

    pip install -r requirements.txt
    python -m playwright install chromium
    python buff_bot.py

Token bot đọc từ `token.txt` (hoặc biến môi trường `BOT_TOKEN`, hoặc `.env`).

## Lệnh trong bot

- Gui thang `@username` -> buff followers
- Gui link video TikTok -> buff likes (`/buff <link> views|shares|saves` de chon dich vu)
- `/conlai` - xem so luot con lai
- `/nap 10` - nap them 10 luot (admin; admin dau tien nhan tin = admin, sua trong state.json)
- `/id` - lay chat id / user id
- `/huy` - huy yeu cau dang chay

## Cơ chế lượt

- Mỗi lần buff THÀNH CÔNG trừ 1 lượt, lưu trong `state.json`.
- Hết lượt -> bot báo "Hết lượt buff" và TỰ NGƯNG.
- Nạp lại: `python buff_bot.py --nap 10` (chạy xong rồi khởi động bot), hoặc lệnh `/nap 10`.

## Ghi chú kỹ thuật

- Bot dùng long-polling `getUpdates` (không cần webhook, không cần mở port).
- Khi rảnh bot chỉ chờ request, gần như không tốn CPU.
- Có thể đặt `BOT_HEADLESS=0` nếu muốn xem cửa sổ Chrome (khi Cloudflare chặn headless).
- Nếu Cloudflare Turnstile liên tục timeout: chạy trên VPS có GUI (Xvfb + chrome headless=new) hoặc
  dùng `xvfb-run python buff_bot.py`.
