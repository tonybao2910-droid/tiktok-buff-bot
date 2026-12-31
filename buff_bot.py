#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bot Telegram buff TikTok (followers / likes / views / shares / saves)
dựa trên core của tik-pc.py (tikfollowers.com + tikfames.com).

Cách chạy:
    pip install -r requirements.txt
    playwright install chromium
    BOT_TOKEN=... python buff_bot.py            # chạy bot
    python buff_bot.py --nap 10                 # nạp 10 lượt buff rồi chạy

Cơ chế:
  * Bot chỉ "thức" khi có tin nhắn (long-poll getUpdates, không tốn CPU khi rảnh).
  * Mỗi lần buff THÀNH CÔNG trừ 1 lượt (lưu trong state.json, không mất khi restart).
  * Hết lượt -> bot ngưng nhận buff, vẫn online trả lời + chờ admin /nap.

Deploy 24/7 miễn phí: xem `deploy/DEPLOY.md` (Oracle Always Free / Docker / GitHub Actions).
"""
import os
import sys
import json
import re
import time
import threading
import traceback

os.environ.setdefault("BOT_HEADLESS", "1")  # server không có màn hình

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Chromium của Playwright: dùng bộ tải sẵn trong thư mục .pw-browsers nếu có,
# để không phụ thuộc cache tạm của máy chủ.
_LOCAL_PW = os.path.join(BASE_DIR, ".pw-browsers")
if os.path.isdir(_LOCAL_PW):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", _LOCAL_PW)

# Thư viện hệ thống cho Chromium (nếu máy thiếu) đặt trong ./pwlibs
_LOCAL_LIBS = os.path.join(BASE_DIR, "pwlibs", "usr", "lib", "x86_64-linux-gnu")
if os.path.isdir(_LOCAL_LIBS):
    _old = os.environ.get("LD_LIBRARY_PATH", "")
    os.environ["LD_LIBRARY_PATH"] = _LOCAL_LIBS + ((":" + _old) if _old else "")

import requests

from tiktok_core import SiteClient, SERVICES, SITES, StopRequested, RateLimited

TOKEN = (os.environ.get("BOT_TOKEN") or "").strip()
if not TOKEN:
    for _f in (os.path.join(BASE_DIR, "token.txt"), os.path.join(BASE_DIR, ".env")):
        try:
            with open(_f, "r", encoding="utf-8") as _fh:
                _raw = _fh.read()
            _m = re.search(r"(\d{5,}:[A-Za-z0-9_-]{20,})", _raw)
            if _m:
                TOKEN = _m.group(1)
                break
        except Exception:
            pass
API = "https://api.telegram.org/bot%s" % TOKEN
STATE_PATH = os.path.join(BASE_DIR, "state.json")
DEFAULT_QUOTA = 5
FLOW_ORDER = list(SITES.keys())  # ["Luồng 1", "Luồng 2"]

SERVICE_ALIASES = {
    "follow": "followers", "follower": "followers", "fl": "followers",
    "followers": "followers", "sub": "followers", "theo": "followers",
    "like": "likes", "likes": "likes", "tym": "likes",
    "view": "views", "views": "views", "luotxem": "views",
    "share": "shares", "shares": "shares", "chiase": "shares",
    "save": "saves", "saves": "saves", "favorite": "saves", "luu": "saves",
}

HELP_TEXT = (
    "🤖 <b>Bot buff TikTok</b>\n\n"
    "• <code>/buff @username</code> — buff followers\n"
    "• <code>/buff &lt;link video&gt; likes</code> — buff like/view/share/save\n"
    "• <code>/conlai</code> — xem số lượt còn lại\n"
    "• <code>/nap 10</code> — nạp thêm lượt (admin)\n"
    "• <code>/huy</code> — huỷ yêu cầu đang chạy\n\n"
    "Gửi thẳng @username hoặc link video TikTok cũng được nhé."
)

# ---------------------------------------------------------------- state
_lock = threading.Lock()
_state = {"remaining": DEFAULT_QUOTA, "admins": [], "done": 0}
_busy = False
_stop_event = None
_shutdown = threading.Event()


def load_state():
    global _state
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _state.update({k: data[k] for k in _state if k in data})
    except Exception:
        pass
    try:
        _state["remaining"] = int(_state.get("remaining", DEFAULT_QUOTA))
    except Exception:
        _state["remaining"] = DEFAULT_QUOTA
    if not isinstance(_state.get("admins"), list):
        _state["admins"] = []


def save_state():
    try:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_PATH)
    except Exception as exc:
        log("Lỗi lưu state: %s" % exc)


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


# ---------------------------------------------------------------- telegram
def api(method, http_timeout=70, **params):
    try:
        r = requests.post("%s/%s" % (API, method), json=params, timeout=http_timeout)
        return r.json()
    except Exception as exc:
        log("API %s lỗi: %s" % (method, exc))
        return {"ok": False, "description": str(exc)}


def send(chat_id, text, reply_to=None):
    params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": True}
    if reply_to:
        params["reply_to_message_id"] = reply_to
    return api("sendMessage", **params)


def edit(chat_id, message_id, text):
    return api("editMessageText", chat_id=chat_id, message_id=message_id,
               text=text, parse_mode="HTML", disable_web_page_preview=True)


# ---------------------------------------------------------------- helpers
def extract_username(text):
    """Lấy username từ @user hoặc link profile/video TikTok."""
    text = (text or "").strip()
    m = re.search(r"tiktok\.com/@([A-Za-z0-9._]+)", text)
    if m:
        return m.group(1)
    m = re.search(r"(?:^|\s)@([A-Za-z0-9._]+)", text)
    if m:
        return m.group(1)
    m = re.search(r"^(?:www\.)?tiktok\.com/([A-Za-z0-9._]+)", text)
    if m and m.group(1) not in ("t", "video"):
        return m.group(1)
    return None


def is_video_link(text):
    return bool(re.search(r"tiktok\.com/(?:@[^/\s]+/video/\d+|t/\w+)", text or ""))


def parse_service(text):
    for tok in re.split(r"[^A-Za-z0-9]+", text or ""):
        key = tok.lower()
        if key in SERVICE_ALIASES:
            return SERVICE_ALIASES[key]
    return None


def is_admin(uid):
    admins = _state.get("admins") or []
    return (not admins) or (uid in admins)


def friendly_err(exc):
    """Đổi lỗi kỹ thuật thành câu dễ hiểu cho người dùng."""
    t = str(exc)
    low = t.lower()
    if "connection closed" in low or "target closed" in low or "has been closed" in low:
        return "Trình duyệt bị ngắt giữa chừng (máy chủ thiếu RAM) — thử lại giúp nhé"
    if "turnstile" in low or "cloudflare" in low:
        return "Cloudflare không xác minh kịp — thử lại sau ít phút"
    if "timeout" in low:
        return "Máy chủ phản hồi chậm (timeout) — thử lại sau"
    return t


# ---------------------------------------------------------------- job
def do_buff(chat_id, service, target, status_msg_id):
    global _busy, _stop_event
    info = SERVICES[service]
    label = info["label"]
    display = "@%s" % target if info["mode"] == "username" else target
    try:
        edit(chat_id, status_msg_id,
             "⏳ Đang buff <b>%s</b> cho %s..." % (label, display))
        result = None
        last_err = None
        max_try = max(1, int(os.environ.get("BOT_ATTEMPTS", "2") or 2))
        for site_name in FLOW_ORDER:
            url = SITES[site_name].get(service)
            if not url:
                continue
            for attempt in range(1, max_try + 1):
                client = None
                try:
                    tail = "" if attempt == 1 else " · thử lại %d/%d" % (attempt, max_try)
                    edit(chat_id, status_msg_id,
                         "⏳ Đang buff <b>%s</b> cho %s... (%s%s)"
                         % (label, display, site_name, tail))
                    client = SiteClient(_stop_event, url)
                    result = client.process_once(service, target)
                except StopRequested:
                    edit(chat_id, status_msg_id, "⛔ Đã huỷ.")
                    return
                except Exception as exc:
                    last_err = exc
                    log("Lỗi flow %s (lần %d): %s" % (site_name, attempt, exc))
                    result = None
                finally:
                    if client is not None:
                        try:
                            client.close()
                        except Exception:
                            pass
                if result is not None:
                    # Có kết quả (thành công / bị giới hạn / từ chối) -> không thử lại
                    break
            if result and result.get("kind") == "success":
                break

        if result is None:
            msg = "❌ Lỗi khi buff %s cho %s: %s" % (label, display, friendly_err(last_err))
            edit(chat_id, status_msg_id, msg)
            return

        kind = result.get("kind")
        if kind == "success":
            amount = result.get("amount")
            unit = result.get("unit") or info["unit"]
            extra = " (+%s %s)" % (amount, unit) if amount is not None else ""
            with _lock:
                _state["remaining"] = max(0, int(_state["remaining"]) - 1)
                _state["done"] = int(_state.get("done", 0)) + 1
                left = _state["remaining"]
                save_state()
            edit(chat_id, status_msg_id,
                 "✅ <b>Thành công %s</b> cho %s%s\n🎟 Còn lại: <b>%d</b> lượt"
                 % (label, result.get("target") or display, extra, left))
            if left <= 0:
                send(chat_id, "🛑 <b>Hết lượt buff!</b> Bot ngưng nhận yêu cầu mới.\n"
                              "Nhờ admin nạp thêm bằng /nap &lt;số&gt; để bật lại.")
                _shutdown.set()
        elif kind == "cooldown":
            edit(chat_id, status_msg_id,
                 "⏳ %s bị giới hạn tần suất, thử lại sau ~%s giây.\n(%s)"
                 % (display, result.get("wait"), result.get("message", "")))
        else:
            edit(chat_id, status_msg_id,
                 "❌ %s" % result.get("message", "Không buff được"))
    except Exception:
        log(traceback.format_exc())
        edit(chat_id, status_msg_id, "❌ Lỗi không xác định, xem log.")
    finally:
        _busy = False


def handle_buff_request(chat_id, uid, text, reply_to):
    global _busy, _stop_event
    if _state["remaining"] <= 0:
        send(chat_id,
             "🛑 Đã hết lượt buff. Bot ngưng nhận yêu cầu.\n"
             "Nhờ admin nạp thêm nhé.", reply_to)
        return

    service = parse_service(text) or "followers"
    username = extract_username(text)

    if SERVICES[service]["mode"] == "username":
        target = username
    else:
        m = re.search(r"https?://\S+", text)
        target = m.group(0).strip() if (m and is_video_link(text)) else None
        if target is None and is_video_link(text):
            target = text.strip()

    if not target and SERVICES[service]["mode"] == "username":
        words = [
            w for w in re.split(r"[\s,]+", text)
            if w and not w.startswith("/") and parse_service(w) is None
        ]
        if len(words) == 1:
            target = words[0].lstrip("@").strip()

    if not target:
        send(chat_id,
             "⚠️ Không nhận ra mục tiêu. Ví dụ:\n"
             "<code>/buff @username</code>\n"
             "<code>/buff https://www.tiktok.com/@user/video/123456 likes</code>",
             reply_to)
        return

    if _busy:
        send(chat_id, "⏳ Đang có 1 yêu cầu chạy, đợi tí nhé.", reply_to)
        return

    _busy = True
    _stop_event = threading.Event()
    m = send(chat_id, "⏳ Đang xử lý...")
    msg_id = (m.get("result") or {}).get("message_id") if m.get("ok") else None
    if msg_id is None:
        _busy = False
        send(chat_id, "❌ Không gửi được tin nhắn.", reply_to)
        return
    threading.Thread(target=do_buff, args=(chat_id, service, target, msg_id),
                     daemon=True).start()


# ---------------------------------------------------------------- router
def handle_message(msg):
    chat_id = msg["chat"]["id"]
    uid = msg.get("from", {}).get("id")
    text = (msg.get("text") or "").strip()
    mid = msg.get("message_id")
    if not text:
        return

    if chat_id < 0 and not text.startswith("/"):
        return  # trong group chỉ nghe lệnh

    lower = text.lower()

    if lower.startswith("/start") or lower.startswith("/help"):
        if uid and uid not in _state["admins"]:
            if not _state["admins"]:
                _state["admins"].append(uid)
                save_state()
                log("Admin đầu tiên: %s" % uid)
        send(chat_id, HELP_TEXT)
        send(chat_id, "🎟 Còn lại: <b>%d</b> lượt" % _state["remaining"])
        return

    if lower.startswith("/conlai") or lower.startswith("/soluot"):
        send(chat_id, "🎟 Còn lại: <b>%d</b> lượt\n✅ Đã buff thành công: <b>%d</b>"
             % (_state["remaining"], int(_state.get("done", 0))))
        return

    if lower.startswith("/nap"):
        if not is_admin(uid):
            send(chat_id, "⛔ Chỉ admin mới nạp được lượt.", mid)
            return
        parts = text.split()
        n = 10
        if len(parts) > 1:
            try:
                n = int(parts[1])
            except Exception:
                send(chat_id, "Cú pháp: /nap 10", mid)
                return
        if n <= 0:
            send(chat_id, "Số lượt phải > 0.", mid)
            return
        with _lock:
            _state["remaining"] = int(_state["remaining"]) + n
            save_state()
            left = _state["remaining"]
        _shutdown.clear()
        send(chat_id, "✅ Đã nạp %d lượt. Còn lại: <b>%d</b>." % (n, left))
        return

    if lower.startswith("/huy"):
        if _stop_event is not None:
            _stop_event.set()
        send(chat_id, "⛔ Đã yêu cầu huỷ.", mid)
        return

    if lower.startswith("/id"):
        send(chat_id, "Chat ID: <code>%s</code>\nUser ID: <code>%s</code>"
             % (chat_id, uid))
        return

    if lower.startswith("/buff"):
        handle_buff_request(chat_id, uid, text[len("/buff"):].strip() or "", mid)
        return

    if re.match(r"^(/|\.)", lower):
        send(chat_id, HELP_TEXT, mid)
        return

    # Không có lệnh -> đoán theo nội dung
    if extract_username(text) or is_video_link(text):
        handle_buff_request(chat_id, uid, text, mid)
    else:
        send(chat_id, HELP_TEXT, mid)


# ---------------------------------------------------------------- main
def main():
    if not TOKEN:
        print("Thiếu BOT_TOKEN (env BOT_TOKEN=...).")
        sys.exit(1)

    load_state()
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg in ("--nap", "-n") and i + 1 < len(sys.argv):
            try:
                _state["remaining"] += int(sys.argv[i + 1])
            except Exception:
                pass
            save_state()

    me = api("getMe", http_timeout=20)
    if not me.get("ok"):
        print("Token sai hoặc API lỗi:", me)
        sys.exit(1)
    log("Bot chạy: @%s | còn %d lượt"
        % (me["result"].get("username"), _state["remaining"]))

    if _state["remaining"] <= 0:
        log("Hết lượt buff → ngưng nhận buff, vẫn trả lời tin nhắn và chờ admin /nap")

    offset = None
    while True:
        try:
            params = {"timeout": 50}
            if offset is not None:
                params["offset"] = offset
            data = api("getUpdates", http_timeout=70, **params)
            if not data.get("ok"):
                time.sleep(3)
                continue
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or upd.get("edited_message")
                if msg:
                    try:
                        handle_message(msg)
                    except Exception:
                        log(traceback.format_exc())
            if _shutdown.is_set():
                log("Đã hết lượt → ngưng nhận buff, chờ admin /nap.")
                _shutdown.clear()
                time.sleep(20)
        except KeyboardInterrupt:
            log("Tắt bằng Ctrl+C.")
            return
        except Exception:
            log(traceback.format_exc())
            time.sleep(3)


if __name__ == "__main__":
    main()
