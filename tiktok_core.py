import os
import sys
import re
import time
import queue
import threading
from datetime import datetime, timezone

chars = " ➤ [«/»] >>>"

SITES = {
    "Luồng 1": {
        "followers": "https://tikfollowers.com/free-tiktok-followers",
        "likes": "https://tikfollowers.com/free-tiktok-like",
        "shares": "https://tikfollowers.com/free-tiktok-video-shares",
        "views": "https://tikfollowers.com/free-tiktok-video-views",
        "saves": "https://tikfollowers.com/free-tiktok-video-saves",
    },
    "Luồng 2": {
        "followers": "https://tikfames.com/free-tiktok-fans",
        "likes": "https://tikfames.com/free-tiktok-likes",
        "shares": "https://tikfames.com/free-tiktok-video-shares",
        "views": "https://tikfames.com/free-tiktok-video-views",
        "saves": "https://tikfames.com/free-tiktok-favorites",
    },
}

SERVICES = {
    "followers": {
        "label": "Followers", "mode": "username", "tool": "followers",
        "search_type": "getUserDetails", "process_type": "followers",
        "unit": "followers", "counter_title": "FOLLOWERS NHẬN ĐƯỢC",
    },
    "likes": {
        "label": "Likes", "mode": "video", "tool": "likes",
        "search_type": "videoDetails", "process_type": "like",
        "unit": "likes", "counter_title": "LIKES NHẬN ĐƯỢC",
    },
    "shares": {
        "label": "Shares", "mode": "video", "tool": "shares",
        "search_type": "videoDetails", "process_type": "video_shares",
        "unit": "shares", "counter_title": "SHARES NHẬN ĐƯỢC",
    },
    "views": {
        "label": "Views", "mode": "video", "tool": "views",
        "search_type": "videoDetails", "process_type": "video_views",
        "unit": "views", "counter_title": "VIEWS NHẬN ĐƯỢC",
    },
    "saves": {
        "label": "Saves", "mode": "video", "tool": "saves",
        "search_type": "videoDetails", "process_type": "video_saves",
        "unit": "saves", "counter_title": "SAVES NHẬN ĐƯỢC",
    },
}

TOOL_SCOPE = "tools"

try:
    from playwright.sync_api import sync_playwright
    PW_IMPORT_ERROR = None
except Exception as exc:
    sync_playwright = None
    PW_IMPORT_ERROR = exc


class StopRequested(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, wait=900, detail="HTTP 429"):
        super().__init__(detail)
        self.wait = max(60, min(7200, int(wait)))
        self.detail = detail


# Shared across both flow workers: the sites rate-limit by IP.
RATE_STATE = {"until": 0.0, "last_token": 0.0}
RATE_LOCK = threading.Lock()
TOKEN_MIN_GAP = 15.0

CHROME_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--mute-audio",
    "--disable-extensions",
    "--disable-default-apps",
    "--disable-sync",
    "--disable-translate",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--disable-client-side-phishing-detection",
    "--disable-features=Translate,BackForwardCache,AcceptCHFrame,"
    "MediaRouter,OptimizationHints,InterestFeedContentSuggestions,"
    "CalculateNativeWinOcclusion",
    "--metrics-recording-only",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-dev-shm-usage",
    "--renderer-process-limit=1",
    "--js-flags=--max-old-space-size=512",
    "--disk-cache-size=1",
    "--media-cache-size=1",
    "--aggressive-cache-discard",
    "--force-device-scale-factor=1",
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--window-size=1000,700",
]

# UA mặc định của Playwright có chữ "HeadlessChrome" -> Turnstile rất hay bắt bẻ.
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)

BLOCK_RESOURCE_TYPES = {"image", "media", "font", "imageset"}
BLOCK_HOST_TOKENS = (
    "googlesyndication", "googletagmanager", "google-analytics",
    "doubleclick.net", "fundingchoicesmessages", "googleadservices",
    "pagead2.googlesyndication", "clarity.ms", "hotjar.com",
    "facebook.net", "connect.facebook",
)


def parse_time_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or (
        isinstance(value, str) and value.strip().replace(".", "", 1).isdigit()
    ):
        try:
            number = float(value)
        except Exception:
            return None
        # Server may send: duration seconds, unix seconds, ms, or us.
        if number < 100000:
            return time.time() + number
        if number > 1e14:
            return number / 1e6
        if number > 1e11:
            return number / 1000.0
        return number
    try:
        text = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            # Server timestamps without offset are local wall time.
            dt = dt.astimezone()
        return dt.timestamp()
    except Exception:
        return None


def _ipv4_resolver_rule():
    """Force buff sites onto IPv4; their IPv6 path answers HTTP 429."""
    import socket
    hosts = []
    for urls in SITES.values():
        for url in urls.values():
            host = url.split("://", 1)[-1].split("/", 1)[0]
            if host and host not in hosts:
                hosts.append(host)
    for host in ("www.tikfollowers.com", "www.tikfames.com"):
        if host not in hosts:
            hosts.append(host)
    rules = []
    for host in hosts:
        try:
            ips = sorted({
                info[4][0] for info in socket.getaddrinfo(
                    host, 443, socket.AF_INET, socket.SOCK_STREAM
                )
            })
        except Exception:
            ips = []
        if ips:
            rules.append(f"MAP {host} {ips[0]}")
    return ", ".join(rules)


class SiteClient:
    """One Chromium page per flow, reused for every selected service."""

    def __init__(self, stop_event, base_url):
        self.stop_event = stop_event
        self.base_url = base_url
        self._pw = sync_playwright().start()
        self.browser = None
        self.context = None
        self.page = None
        try:
            headless = os.environ.get("BOT_HEADLESS", "0") != "0"
            launch_args = list(CHROME_ARGS)
            resolver = _ipv4_resolver_rule()
            if resolver:
                launch_args.append("--host-resolver-rules=" + resolver)
                launch_args.append("--disable-features=DnsOverHttps")
            launch_kwargs = {"headless": headless, "args": launch_args}
            chrome_path = (os.environ.get("BOT_CHROME_PATH") or "").strip()
            channel = (os.environ.get("BOT_CHROME_CHANNEL") or "").strip()
            if chrome_path:
                launch_kwargs["executable_path"] = chrome_path
            elif channel:
                launch_kwargs["channel"] = channel
            proxy = (os.environ.get("BOT_PROXY") or "").strip()
            if proxy:
                launch_kwargs["proxy"] = {"server": proxy}
            self.browser = self._pw.chromium.launch(**launch_kwargs)
            self.context = self.browser.new_context(
                viewport={"width": 900, "height": 640},
                locale="en-US",
                device_scale_factor=1,
                java_script_enabled=True,
                user_agent=CHROME_UA,
            )

            block_types = (
                BLOCK_RESOURCE_TYPES
                if os.environ.get("BOT_BLOCK_IMAGES", "1") == "1"
                else set()
            )

            def _route(route):
                try:
                    url = route.request.url.lower()
                    # Challenge của Cloudflare phải được tải đủ (kể cả ảnh/iframe),
                    # chặn bớt là widget Turnstile không bao giờ giải xong.
                    if "challenges.cloudflare.com" in url or "turnstile" in url:
                        route.continue_()
                        return
                    if route.request.resource_type in block_types or any(
                        token in url for token in BLOCK_HOST_TOKENS
                    ):
                        route.abort()
                    else:
                        route.continue_()
                except Exception:
                    pass

            self.context.route("**/*", _route)
            self.context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            self.page = self.context.new_page()
            if os.environ.get("BOT_DEBUG", "0") == "1":
                self.page.on(
                    "console",
                    lambda m: self._dbg(f"console[{m.type}] {str(m.text)[:200]}"),
                )
                self.page.on(
                    "requestfailed",
                    lambda r: self._dbg(f"reqfail {r.url[:120]} {r.failure}"),
                )
            self.page.goto(self.base_url, wait_until="domcontentloaded", timeout=60000)
            self.page.wait_for_timeout(800)

            if self.stop_event.is_set():
                raise StopRequested()

            self.page.evaluate(
                """() => {
                    if (!window.__tsScriptLoaded) {
                        window.__tsScriptLoaded = true;
                        const s = document.createElement('script');
                        s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
                        document.head.append(s);
                    }
                }"""
            )
            self.page.wait_for_function(
                "() => window.turnstile && window.turnstile.render",
                timeout=30000,
            )
        except Exception:
            self.close()
            raise

    def close(self):
        for obj in (self.context, self.browser):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
        self.context = None
        self.browser = None
        self.page = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def _check_stop(self):
        if self.stop_event.is_set():
            raise StopRequested()

    def _request_token(self):
        self._check_stop()
        # One token request at a time across every flow; site limits by IP.
        with RATE_LOCK:
            now = time.monotonic()
            if now < RATE_STATE["until"]:
                wait = int(RATE_STATE["until"] - now)
                raise RateLimited(
                    wait=max(60, wait),
                    detail="Tạm nghỉ do bị giới hạn tần suất",
                )
            gap = TOKEN_MIN_GAP - (now - RATE_STATE["last_token"])
        if gap > 0:
            self.stop_event.wait(gap)
            self._check_stop()
        with RATE_LOCK:
            RATE_STATE["last_token"] = time.monotonic()
        try:
            data = self._fetch_token()
        except RateLimited as exc:
            with RATE_LOCK:
                RATE_STATE["until"] = time.monotonic() + exc.wait
            raise
        return data

    def _fetch_token(self):
        data = self.page.evaluate(
            """async (scope) => {
                const r = await fetch('/api/token?scope=' + encodeURIComponent(scope), {
                    credentials: 'same-origin', cache: 'no-store'
                });
                const j = await r.json().catch(() => ({}));
                return {ok: r.ok, status: r.status, token: j.token || null,
                        retry: r.headers.get('Retry-After'),
                        ra: r.headers.get('X-RateLimit-Reset'),
                        hc: r.headers.get('X-Human-Check'), data: j};
            }""",
            TOOL_SCOPE,
        )
        if data.get("status") in (429, 403):
            retry = data.get("retry") or data.get("ra")
            try:
                wait = float(retry) if retry else 900
            except Exception:
                wait = 900
            if wait < 100000 and wait > 7200:
                wait = 7200
            raise RateLimited(
                wait=wait,
                detail=f"Không lấy được request token (HTTP {data.get('status')})",
            )
        if not data["ok"] or not data["token"]:
            raise RuntimeError(f"Không lấy được request token (HTTP {data['status']})")
        if not data["hc"]:
            raise RuntimeError("Máy chủ không trả sitekey kiểm tra người dùng")
        return data["token"], data["hc"]

    def _dbg(self, msg):
        if os.environ.get("BOT_DEBUG", "0") == "1":
            print(f"[core] {msg}", file=sys.stderr, flush=True)

    def _ts_screenshot(self, tag):
        try:
            name = f"turnstile_fail_{int(time.time())}_{tag}.png"
            self.page.screenshot(path=name)
            self._dbg(f"đã lưu ảnh chụp widget: {name}")
        except Exception:
            pass

    def _ts_frames(self):
        """Widget Turnstile nằm trong iframe ở shadow DOM kín → CSS locator
        `iframe[src*=challenges]` KHÔNG thấy được, phải lấy qua page.frames."""
        return [
            f for f in self.page.frames
            if "challenges.cloudflare.com" in (f.url or "")
        ]

    def _click_ts(self):
        """Bấm vào checkbox của widget Turnstile (nếu có) như người thật."""
        # Cách 1: bấm trực tiếp vào phần tử bên trong frame của Cloudflare
        for fr in self._ts_frames():
            for sel in ("input[type=checkbox]", "label", "body"):
                try:
                    loc = fr.locator(sel).first
                    if loc.count() == 0:
                        continue
                    bb = loc.bounding_box()
                    if bb:
                        self.page.mouse.move(bb["x"] - 60, bb["y"] + 40)
                        self.page.mouse.move(
                            bb["x"] + bb["width"] / 2,
                            bb["y"] + bb["height"] / 2,
                            steps=10,
                        )
                    loc.click(timeout=2500)
                    self._dbg(f"đã click Turnstile trong frame ({sel})")
                    return
                except Exception as exc:
                    self._dbg(f"click frame {sel} lỗi: {exc}")
            # Cách 1b: bấm bằng JS trong frame (khi iframe bị che)
            try:
                done = fr.evaluate(
                    """() => {
                        const cb = document.querySelector('input[type=checkbox]');
                        if (cb) { cb.click(); return 'checkbox'; }
                        const l = document.querySelector('label') || document.body;
                        if (l) { l.click(); return 'label'; }
                        return null;
                    }"""
                )
                if done:
                    self._dbg(f"đã click Turnstile bằng JS ({done})")
                    return
            except Exception as exc:
                self._dbg(f"click JS trong frame lỗi: {exc}")
        # Cách 2: bấm theo toạ độ
        try:
            frames = self.page.locator("#ts-widget iframe")
            if frames.count():
                box = frames.first.bounding_box()
                if box and box["width"] > 5:
                    x = box["x"] + min(28, box["width"] / 2)
                    y = box["y"] + box["height"] / 2
                    self.page.mouse.move(box["x"] + 2, box["y"] + 2)
                    self.page.mouse.move(x, y, steps=8)
                    self.page.mouse.click(x, y)
                    return
            self.page.locator("#ts-widget").click(
                position={"x": 30, "y": 45}, timeout=1500
            )
        except Exception as exc:
            self._dbg(f"click widget lỗi: {exc}")

    def _render_ts_widget(self, sitekey, action="api"):
        self.page.evaluate(
            """([sitekey, action]) => {
                const old = document.querySelector('#ts-widget');
                if (old) old.remove();
                document.body.insertAdjacentHTML(
                    'beforeend',
                    '<div id="ts-widget" style="position:fixed;bottom:10px;right:10px;z-index:99999"></div>'
                );
                window.__tsToken = null;
                window.__tsError = null;
                const cfg = {
                    sitekey: sitekey,
                    appearance: 'always',
                    retry: 'never',
                    'refresh-expired': 'never',
                    callback: (t) => { window.__tsToken = t; },
                    'error-callback': (e) => { window.__tsError = String(e); },
                    'timeout-callback': () => { window.__tsError = 'timeout'; },
                    'expired-callback': () => { window.__tsToken = null; }
                };
                if (action) cfg.action = action;
                window.__tsWidget = window.turnstile.render('#ts-widget', cfg);
            }""",
            [sitekey, action],
        )

    def _solve_turnstile(self, sitekey):
        self._check_stop()
        timeout = float(os.environ.get("BOT_TURNSTILE_TIMEOUT", "90") or 90)
        tries = max(1, int(os.environ.get("BOT_TURNSTILE_RETRIES", "3") or 3))
        per_try = max(25.0, timeout / tries)
        last_err = ""
        for attempt in range(1, tries + 1):
            self._check_stop()
            # lần 1: action='api' (đúng như script gốc); lần sau thử không action
            act = "api" if attempt == 1 else ("" if attempt == 2 else None)
            self._render_ts_widget(sitekey, act if act is not None else "api")
            deadline = time.time() + per_try
            last_click = 0.0
            saw_frame = False
            while time.time() < deadline:
                self._check_stop()
                self.page.wait_for_timeout(400)
                state = self.page.evaluate(
                    """() => ({token: window.__tsToken || null,
                              error: window.__tsError || null,
                              frames: document.querySelectorAll('iframe').length})"""
                )
                if state["token"]:
                    return state["token"]
                if self._ts_frames():
                    saw_frame = True
                if state["error"]:
                    last_err = f"Cloudflare báo lỗi: {state['error']}"
                    self._dbg(f"turnstile error={state['error']} lần {attempt}")
                    self.page.evaluate("() => { window.__tsError = null; }")
                    if state["error"] == "timeout":
                        last_err = "Hết thời gian chờ xác minh Cloudflare Turnstile"
                        break
                    # Lỗi 600010 / lỗi cấu hình: widget vẫn có thể hiện checkbox
                    # → không bỏ cuộc, cứ tiếp tục bấm cho tới hết deadline.
                if time.time() - last_click > 6:
                    last_click = time.time()
                    self._click_ts()
            else:
                last_err = "Hết thời gian chờ xác minh Cloudflare Turnstile"
                if not saw_frame:
                    last_err += (" (widget không tải được — kiểm tra mạng tới "
                                 "challenges.cloudflare.com)")
                self._dbg(f"turnstile timeout lần {attempt} saw_frame={saw_frame}")
            if attempt < tries:
                self._ts_screenshot(attempt)
                self.page.wait_for_timeout(1500)
        if not last_err:
            last_err = "Hết thời gian chờ xác minh Cloudflare Turnstile"
        raise RuntimeError(last_err)

    def _api(self, path, body, progress=None):
        progress = progress or (lambda _msg: None)
        progress("Đang lấy request token...")
        request_token, sitekey = self._request_token()
        progress("Đang xác minh Cloudflare Turnstile...")
        human_token = self._solve_turnstile(sitekey)
        progress("Đang gửi yêu cầu tới máy chủ...")
        result = self.page.evaluate(
            """async ({path, body, requestToken, humanToken}) => {
                const r = await fetch(path, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {
                        'content-type': 'application/json',
                        'x-requested-with': 'XMLHttpRequest',
                        'X-Request-Token': requestToken,
                        'X-Human-Check': humanToken
                    },
                    body: JSON.stringify(body)
                });
                const text = await r.text();
                let data = null;
                try { data = text ? JSON.parse(text) : null; } catch (_) { data = null; }
                return {status: r.status, data: data, raw: text.slice(0, 1000),
                        retry: r.headers.get('Retry-After')};
            }""",
            {
                "path": path,
                "body": body,
                "requestToken": request_token,
                "humanToken": human_token,
            },
        )
        if result["status"] == 429:
            try:
                wait = float(result.get("retry") or 900)
            except Exception:
                wait = 900
            exc = RateLimited(
                wait=wait, detail="Máy chủ giới hạn tần suất (HTTP 429)"
            )
            with RATE_LOCK:
                RATE_STATE["until"] = max(
                    RATE_STATE["until"], time.monotonic() + exc.wait
                )
            raise exc
        return result["status"], result["data"], result["raw"]

    @staticmethod
    def _error_text(status, data, raw):
        if isinstance(data, dict):
            msg = data.get("message") or data.get("code") or ""
            code = data.get("code")
            if code and code not in msg:
                return f"HTTP {status} [{code}] {msg}".strip()
            if msg:
                return f"HTTP {status}: {msg}"
        return f"HTTP {status}: {raw or 'không có phản hồi'}"

    def _api_hard(self, path, payload, progress=None):
        """Gọi _api, tự làm lại nếu máy chủ bảo mã xác thực không hợp lệ."""
        status, data, raw = self._api(path, payload, progress=progress)
        for _ in range(2):
            blob = (str(data) + str(raw)).lower()
            bad_human = status != 200 and any(
                k in blob for k in ("captcha", "human", "turnstile", "verify")
            )
            if not bad_human:
                break
            self._dbg(f"mã xác thực bị từ chối ({status}) -> xin mã mới")
            status, data, raw = self._api(path, payload, progress=progress)
        return status, data, raw

    def process_once(self, service_key, target, progress=None):
        try:
            return self._process_once(service_key, target, progress)
        except RateLimited as exc:
            return {
                "kind": "cooldown",
                "wait": exc.wait,
                "message": f"{exc.detail}; nghỉ {exc.wait}s để tránh bị chặn",
            }

    def _process_once(self, service_key, target, progress=None):
        progress = progress or (lambda _msg: None)
        info = SERVICES[service_key]
        label = info["label"]
        mode = info["mode"]
        tool = info["tool"]
        search_type = info["search_type"]
        process_type = info["process_type"]
        unit = info["unit"]
        display = f"@{target}" if mode == "username" else target

        progress(f"Đang tìm kiếm {display}...")
        status, data, raw = self._api_hard(
            "/api/search",
            {"input": target, "type": search_type, "tool": tool},
            progress=progress,
        )
        required = "user_id" if mode == "username" else "aweme_id"
        if (
            status != 200
            or not isinstance(data, dict)
            or not data.get(required)
        ):
            noun = "tài khoản" if mode == "username" else "video"
            code = data.get("code") if isinstance(data, dict) else None
            not_found = (
                (status == 200 and isinstance(data, dict) and not data.get(required))
                or status in (400, 404)
                or code in ("not_found", "invalid_input")
            )
            if not_found:
                message = (
                    f"Không tìm thấy {noun} {display} "
                    f"({self._error_text(status, data, raw)})"
                )
            else:
                message = (
                    f"Lỗi {label} cho {display}: "
                    f"{self._error_text(status, data, raw)}"
                )
            return {"kind": "error", "message": message}

        payload = {"type": process_type}
        if data.get("username"):
            payload["username"] = str(data["username"])
        if data.get("user_id"):
            payload["user_id"] = str(data["user_id"])
        if data.get("aweme_id"):
            payload["aweme_id"] = str(data["aweme_id"])

        progress(f"Đã tìm thấy {display}, đang gửi yêu cầu buff...")
        status, done, raw = self._api_hard("/api/process", payload, progress=progress)

        if status == 200 and isinstance(done, dict) and done.get("status") == "success":
            delivery = done.get("delivery") or {}
            server_target = delivery.get("target") or ""
            if mode == "username":
                default_target = f"@{data.get('username') or target}"
                final_target = (
                    server_target
                    if server_target.startswith("@") and len(server_target) > 1
                    else default_target
                )
            else:
                final_target = display
            return {
                "kind": "success",
                "target": final_target,
                "amount": delivery.get("amount"),
                "unit": delivery.get("unit") or unit,
                "next_at": parse_time_value(done.get("next_at")),
            }

        code = done.get("code") if isinstance(done, dict) else None
        if status == 429 or code == "cooldown":
            retry_at = parse_time_value(done.get("retry_at")) if isinstance(done, dict) else None
            if retry_at is None and isinstance(done, dict):
                retry_at = parse_time_value(done.get("next_at"))
            wait = max(1, int(retry_at - time.time())) if retry_at else 900
            daily = done.get("daily_limit") if isinstance(done, dict) else None
            if daily is not None and retry_at is None:
                wait = 3600
            return {
                "kind": "cooldown",
                "wait": min(wait, 3600),
                "message": self._error_text(status, done, raw),
            }

        return {
            "kind": "error",
            "message": f"Lỗi cho {display}: "
                       f"{self._error_text(status, done, raw)}",
        }

