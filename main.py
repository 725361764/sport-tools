# -*- coding: utf8 -*-
"""sport-tools · Zepp Life 多账号独立定时刷步

核心规则：
1. 每个账号独立的固定步数（STEP），互不影响
2. 每个账号独立的运行时间（TIME，北京时间），到点只跑该账号
3. 每个账号独立登录 / 独立提交 / 独立异常捕获
4. 每 10 分钟巡检一次，状态落盘去重，同一时间点只执行一次
"""
import argparse
import base64
import json
import os
import random
import re
import time
import traceback
import uuid
from datetime import datetime, timedelta

import pytz
import requests

from util.aes_help import decrypt_data, encrypt_data
import util.zepp_helper as zeppHelper
import util.notifier as notifier


BJ_TZ = pytz.timezone("Asia/Shanghai")
STATE_DIR = "state"
STATE_FILE = os.path.join(STATE_DIR, "run_state.json")
TOKEN_FILE = "encrypted_tokens.data"
STATE_KEEP_DAYS = 3


def now_bj() -> datetime:
    return datetime.now().astimezone(BJ_TZ)


def fmt_now() -> str:
    return now_bj().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return now_bj().strftime("%Y-%m-%d")


def ts_ms() -> str:
    return "%.0f" % (now_bj().timestamp() * 1000)


def mask_user(user) -> str:
    user = str(user)
    if len(user) <= 6:
        return user[:2] + "***"
    if len(user) <= 12:
        return user[:3] + "***" + user[-3:]
    return user[:3] + "***" + user[-4:]


def to_bool(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on")


# ---------------- 账号解析 ----------------

class Account:
    """单个账号：独立固定步数 + 独立运行时间"""

    def __init__(self, user, pwd, step_min, step_max, times, name):
        self.user = str(user).strip()
        self.pwd = str(pwd).strip()
        self.step_min = int(step_min)
        self.step_max = int(step_max)
        self.times = times
        self.name = name or mask_user(self.user)

    @property
    def is_fixed(self) -> bool:
        return self.step_min == self.step_max

    @property
    def step_desc(self) -> str:
        return str(self.step_min) if self.is_fixed else "%d-%d" % (self.step_min, self.step_max)

    def pick_step(self) -> int:
        return random.randint(self.step_min, self.step_max)


def parse_step(value, cfg):
    if value is None or str(value).strip() == "":
        low = int(cfg.get("MIN_STEP", 18000) or 18000)
        high = int(cfg.get("MAX_STEP", 25000) or 25000)
        return min(low, high), max(low, high)
    if isinstance(value, (int, float)):
        return int(value), int(value)
    text = str(value).strip().replace("～", "-").replace("~", "-").replace("－", "-")
    if text.isdigit():
        return int(text), int(text)
    match = re.match(r"^(\d+)\s*-\s*(\d+)$", text)
    if not match:
        raise ValueError("步数格式错误：%s（应为 20000 或 18000-20000）" % value)
    low, high = int(match.group(1)), int(match.group(2))
    return (low, high) if low <= high else (high, low)


def parse_times(value, default="08:00"):
    raw = default if value is None or str(value).strip() == "" else value
    items = [x for x in re.split(r"[,，、;；\s]+", str(raw).strip()) if x]
    times = []
    for item in items:
        match = re.match(r"^(\d{1,2}):(\d{2})", item)
        if not match:
            raise ValueError("时间格式错误：%s（应为 08:30）" % item)
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("时间超出范围：%s" % item)
        slot = "%02d:%02d" % (hour, minute)
        if slot not in times:
            times.append(slot)
    return times or [default]


def build_account(item, cfg):
    user = item.get("USER") or item.get("user") or item.get("EMAIL") or item.get("email")
    pwd = item.get("PWD") or item.get("pwd") or item.get("PASSWORD") or item.get("password")
    if not user or not pwd:
        print("⚠️ 账号条目缺少 USER 或 PWD，已跳过：%s" % json.dumps(item, ensure_ascii=False))
        return None
    step_min, step_max = parse_step(item.get("STEP", item.get("step")), cfg)
    times = parse_times(item.get("TIME", item.get("time")), cfg.get("DEFAULT_TIME", "08:00"))
    return Account(user, pwd, step_min, step_max, times, item.get("NAME") or item.get("name"))


def load_accounts(cfg):
    raw = cfg.get("ACCOUNTS")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = [piece for piece in re.split(r"[\n;；]+", raw) if piece.strip()]

    accounts, seen = [], set()

    if isinstance(raw, list) and raw:
        for item in raw:
            if isinstance(item, str):
                parts = [piece.strip() for piece in item.split("#")]
                item = {"USER": parts[0], "PWD": parts[1] if len(parts) > 1 else ""}
                if len(parts) > 2:
                    item["STEP"] = parts[2]
                if len(parts) > 3:
                    item["TIME"] = parts[3]
            if not isinstance(item, dict):
                continue
            account = build_account(item, cfg)
            if account is None:
                continue
            if account.user in seen:
                print("⚠️ 重复账号已跳过：%s" % mask_user(account.user))
                continue
            seen.add(account.user)
            accounts.append(account)
        return accounts

    users = [x.strip() for x in str(cfg.get("USER", "")).split("#") if x.strip()]
    pwds = [x.strip() for x in str(cfg.get("PWD", "")).split("#") if x.strip()]
    if len(users) != len(pwds):
        print("❌ 账号数(%d)与密码数(%d)不一致，请检查 CONFIG" % (len(users), len(pwds)))
        return []
    for user, pwd in zip(users, pwds):
        account = build_account({"USER": user, "PWD": pwd}, cfg)
        if account is not None and account.user not in seen:
            seen.add(account.user)
            accounts.append(account)
    return accounts


# ---------------- 运行状态 ----------------

def load_state():
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except Exception as error:
        print("⚠️ 读取运行状态失败，按空状态处理：%s" % error)
        return {}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    cutoff = (now_bj() - timedelta(days=STATE_KEEP_DAYS)).strftime("%Y-%m-%d")
    for key in list(state.keys()):
        if key.split("#")[0] < cutoff:
            state.pop(key, None)
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2, sort_keys=True)


def load_tokens(aes_key):
    if not aes_key or not os.path.exists(TOKEN_FILE):
        return {}
    try:
        with open(TOKEN_FILE, "rb") as file:
            data = file.read()
        return json.loads(decrypt_data(data, aes_key, None).decode("utf-8"))
    except Exception:
        print("⚠️ token 缓存损坏或 AES_KEY 不匹配，忽略缓存)")
        return {}


def save_tokens(tokens, aes_key):
    if not aes_key:
        return
    payload = encrypt_data(json.dumps(tokens, ensure_ascii=False).encode("utf-8"), aes_key, None)
    with open(TOKEN_FILE, "wb") as file:
        file.write(payload)


# ---------------- 时间匹配 / 步数查询 ----------------

def hhmm_to_min(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def in_window(hhmm: str, now: datetime, window: int) -> bool:
    """当前时间是否落在 HH:MM 的 ±window 分钟窗口内（容忍 GitHub 定时延迟）"""
    diff = (now.hour * 60 + now.minute - hhmm_to_min(hhmm)) % 1440
    if diff > 720:
        diff = 1440 - diff
    return diff <= window


def get_today_steps(app_token, userid):
    """查询今日已记录步数，用于回避服务端「只增不减」导致的无效提交"""
    try:
        headers = {
            "User-Agent": "MiFit6.14.0 (M2007J1SC; Android 12; Density/2.75)",
            "apptoken": app_token,
            "Content-Type": "application/x-www-form-urlencoded",
        }
        day = today_str()
        resp = requests.get(
            "https://api-mifit-cn.huami.com/v1/data/band_data.json",
            params={"userid": userid, "from_date": day, "to_date": day,
                    "query_type": "summary", "byteLength": 8, "device_type": 0},
            headers=headers, timeout=8,
        )
        data = resp.json()
        if data.get("code") != 200 or not data.get("data"):
            return None
        raw = data["data"][0].get("summary") or ""
        if not raw:
            return None
        summary = json.loads(base64.b64decode(raw))
        ttl = summary.get("stp", {}).get("ttl")
        return int(ttl) if ttl is not None else None
    except Exception:
        return None


# ---------------- 单账号执行 ----------------

class SportRunner:
    """单账号：登录 -> 定位已绑定设备 -> 提交固定步数"""

    def __init__(self, account: Account, tokens: dict):
        self.acc = account
        self.tokens = tokens
        self.log_str = ""
        self.user_id = None
        self.device_id = str(uuid.uuid4())
        self.password = account.pwd
        self.user = account.user
        self.is_phone = "@" not in account.user
        if self.is_phone and not self.user.startswith("+86"):
            self.user = "+86" + self.user

    def login(self):
        info = self.tokens.get(self.user)
        if info:
            app_token = info.get("app_token")
            login_token = info.get("login_token")
            self.device_id = info.get("device_id") or str(uuid.uuid4())
            info["device_id"] = self.device_id
            self.user_id = info.get("user_id")
            valid = False
            if app_token:
                try:
                    valid, _ = zeppHelper.check_app_token(app_token)
                except Exception:
                    valid = False
            if valid:
                self.log_str += "复用缓存的 app_token\n"
                self.tokens[self.user] = info
                return app_token
            self.log_str += "app_token 失效，尝试用 login_token 续期\n"
            if login_token:
                new_token, _msg = zeppHelper.grant_app_token(login_token)
                if new_token:
                    info["app_token"] = new_token
                    info["app_token_time"] = ts_ms()
                    self.tokens[self.user] = info
                    self.log_str += "app_token 续期成功\n"
                    return new_token
            self.log_str += "续期失败，改为账号密码重新登录\n"

        access_token, message = zeppHelper.login_access_token(self.user, self.password)
        if access_token is None:
            self.log_str += "登录失败：%s\n" % message
            return None
        login_token, app_token, user_id, message = zeppHelper.grant_login_tokens(
            access_token, self.device_id, self.is_phone)
        if login_token is None:
            self.log_str += "换取 token 失败：%s\n" % message
            return None
        self.user_id = user_id
        self.tokens[self.user] = {
            "access_token": access_token,
            "login_token": login_token,
            "app_token": app_token,
            "user_id": user_id,
            "device_id": self.device_id,
            "access_token_time": ts_ms(),
            "login_token_time": ts_ms(),
            "app_token_time": ts_ms(),
        }
        self.log_str += "账号密码登录成功\n"
        return app_token

    def submit(self, step: int):
        app_token = self.login()
        if app_token is None:
            return False, "登录失败"

        info = self.tokens.get(self.user, {})
        device_id = info.get("bound_device_id")
        if not device_id and self.user_id:
            try:
                device_id = zeppHelper.get_user_device_id(app_token, self.user_id)
            except Exception:
                device_id = None
            if device_id:
                info["bound_device_id"] = device_id
                self.tokens[self.user] = info
                self.log_str += "匹配到已绑定设备：%s\n" % device_id

        current = get_today_steps(app_token, self.user_id)
        if current is not None:
            self.log_str += "今日当前步数：%s\n" % current
            if current >= step:
                return True, "今日已有 %d 步（≥ 目标 %d），跳过提交" % (current, step)

        return zeppHelper.post_fake_brand_data(str(step), app_token, self.user_id, device_id=device_id)


def run_account(account: Account, slot: str, tokens: dict):
    step = account.pick_step()
    started = time.time()
    log_text = ""
    try:
        runner = SportRunner(account, tokens)
        ok, message = runner.submit(step)
        log_text = runner.log_str
    except Exception:
        ok, message = False, "执行异常：" + traceback.format_exc().strip().splitlines()[-1]
        log_text = traceback.format_exc()

    print("[%s] %s 目标=%s 提交=%d 用时%.1fs -> %s：%s" % (
        fmt_now(), account.name, account.step_desc, step, time.time() - started,
        "成功" if ok else "失败", message))
    if log_text:
        print("  " + log_text.replace("\n", "\n  ").strip())

    return {
        "user": account.user,
        "name": account.name,
        "target": account.step_desc,
        "step": step,
        "time": slot,
        "success": bool(ok),
        "msg": str(message),
    }


# ---------------- 配置 ----------------

def load_config():
    raw = os.environ.get("CONFIG")
    if raw:
        try:
            cfg = json.loads(raw)
            if isinstance(cfg, str):
                cfg = json.loads(cfg)
            if not isinstance(cfg, dict):
                raise ValueError("CONFIG 必须是 JSON 对象")
            return cfg
        except Exception:
            print("❌ CONFIG 不是合法 JSON（字段和值要用双引号，逗号不能多）")
            traceback.print_exc()
            raise SystemExit(1)

    try:
        from dotenv import load_dotenv
        load_dotenv(override=False)
    except ImportError:
        pass

    keys = ["USER", "PWD", "ACCOUNTS", "MIN_STEP", "MAX_STEP", "DEFAULT_TIME", "WINDOW_MINUTES",
            "SLEEP_GAP", "RETRY_MAX", "USE_CONCURRENT", "AES_KEY", "PUSH_PLUS_TOKEN",
            "PUSH_WECHAT_WEBHOOK_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
            "EMAIL_TO", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS"]
    cfg = {key: os.environ.get(key) for key in keys if os.environ.get(key) is not None}
    if cfg.get("USER") or cfg.get("ACCOUNTS"):
        return cfg

    print("❌ 未找到 CONFIG（或 USER/PWD），请在 Secrets / .env 中配置")
    raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description="sport-tools 多账号独立定时刷步")
    parser.add_argument("--force", action="store_true", help="忽略时间与去重，立即执行")
    parser.add_argument("--only", default="", help="只执行指定账号（邮箱 / 手机号 / 备注名）")
    parser.add_argument("--dry-run", action="store_true", help="只打印到期账号，不提交")
    args = parser.parse_args()

    force = args.force or to_bool(os.environ.get("FORCE", ""))
    only = (args.only or os.environ.get("ONLY", "")).strip()

    cfg = load_config()
    window = int(cfg.get("WINDOW_MINUTES", 10) or 10)
    gap = float(cfg.get("SLEEP_GAP", 5) or 0)
    retry_max = int(cfg.get("RETRY_MAX", 2) or 0)
    concurrent = to_bool(cfg.get("USE_CONCURRENT", "False"))

    aes_key = (os.environ.get("AES_KEY") or cfg.get("AES_KEY") or "").encode("utf-8") or None
    if aes_key is not None and len(aes_key) != 16:
        print("⚠️ AES_KEY 不是 16 位，本次不保存 token 缓存")
        aes_key = None

    accounts = load_accounts(cfg)
    if not accounts:
        print("❌ 没有可用账号，退出")
        return 1
    print("[%s] 已加载 %d 个账号（北京时间），窗口 %d 分钟" % (fmt_now(), len(accounts), window))

    state = load_state()
    now = now_bj()
    today = today_str()
    due = []

    for account in accounts:
        if only and only.lower() not in (account.user.lower(), account.name.lower()):
            continue
        if force:
            due.append((account, account.times[0] if account.times else "手动"))
            continue
        for slot in account.times:
            key = "%s#%s#%s" % (today, account.user, slot)
            record = state.get(key) or {}
            finished = record.get("ok") is True or int(record.get("attempts", 0)) >= retry_max > 0
            if finished:
                continue
            if in_window(slot, now, window):
                due.append((account, slot))
                break

    if not due:
        print("[%s] 当前没有到期账号，本次跳过" % fmt_now())
        return 0

    print("[%s] 到期账号 %d 个：%s" % (
        fmt_now(), len(due), "、".join("%s(%s)" % (item[0].name, item[1]) for item in due)))

    if args.dry_run:
        return 0

    tokens = load_tokens(aes_key)
    results = []
    if concurrent:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(due), 4)) as pool:
            results = list(pool.map(lambda item: run_account(item[0], item[1], tokens), due))
    else:
        for index, (account, slot) in enumerate(due):
            results.append(run_account(account, slot, tokens))
            if index < len(due) - 1 and gap > 0:
                time.sleep(gap)

    for (account, slot), result in zip(due, results):
        key = "%s#%s#%s" % (today, account.user, slot)
        record = state.get(key) or {}
        attempts = 1 if result["success"] else int(record.get("attempts", 0)) + 1
        state[key] = {
            "at": fmt_now(),
            "ok": result["success"],
            "step": result["step"],
            "attempts": attempts,
        }

    save_state(state)
    save_tokens(tokens, aes_key)

    success_count = sum(1 for item in results if item["success"])
    summary = "本次执行 %d 个账号，成功 %d 个，失败 %d 个（%s 北京时间）" % (
        len(results), success_count, len(results) - success_count, fmt_now())
    print(summary)

    try:
        notifier.notify(cfg, results, summary)
    except Exception:
        print("⚠️ 通知发送异常：%s" % traceback.format_exc())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
