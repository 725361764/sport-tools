"""根据 CONFIG 里每个账号的 TIME，自动生成 .github/workflows/sport.yml 的 cron 时间表

思路：Actions 的 cron 只能是工作流文件里的固定表达式，
所以把「每个账号的北京时间」换算成 UTC，写成一条条 cron（北京时间 = UTC+8），
这样每个账号到点触发一次，不做轮询。

用法（工作流里自动跑）：
    CONFIG='{"ACCOUNTS":[...]}' python3 sync_cron.py
"""
import json
import os
import re
import sys

WORKFLOW = os.path.join(".github", "workflows", "sport.yml")
MARK_START = "    # >>> cron-managed"
MARK_END = "    # <<< cron-managed"


def die(message):
    print("❌ " + message)
    raise SystemExit(1)


def load_config():
    raw = os.environ.get("CONFIG")
    if not raw:
        die("缺少 CONFIG 环境变量（应来自 secrets.CONFIG）")
    try:
        cfg = json.loads(raw)
        if isinstance(cfg, str):
            cfg = json.loads(cfg)
        if not isinstance(cfg, dict):
            raise ValueError("CONFIG 必须是 JSON 对象")
    except Exception as error:
        die("CONFIG 不是合法 JSON：%s" % error)
    return cfg


def collect_times(cfg):
    """从 ACCOUNTS（或旧写法 USER/PWD + DEFAULT_TIME）里收集所有 HH:MM"""
    slots = []
    raw = cfg.get("ACCOUNTS")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = [piece for piece in re.split(r"[\n;；]+", raw) if piece.strip()]

    if isinstance(raw, list) and raw:
        for item in raw:
            if isinstance(item, str):
                parts = [piece.strip() for piece in item.split("#")]
                item = {"TIME": parts[3] if len(parts) > 3 else ""}
            if not isinstance(item, dict):
                continue
            slots.append(item.get("TIME") or item.get("time") or cfg.get("DEFAULT_TIME") or "08:00")
    else:
        count = max(1, len([x for x in str(cfg.get("USER", "")).split("#") if x.strip()]))
        slots = [cfg.get("DEFAULT_TIME") or "08:00"] * count

    times = set()
    for text in slots:
        for hour, minute in re.findall(r"(\d{1,2}):(\d{2})", str(text)):
            hour, minute = int(hour), int(minute)
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                die("时间超出范围：%02d:%02d" % (hour, minute))
            times.add((hour, minute))
    return sorted(times)


def to_utc(slots):
    """北京时间 -> UTC：小时减 8，跨天则加 24（cron 按天循环，跨日不影响）"""
    cron_times = set()
    for hour, minute in slots:
        cron_times.add((minute, (hour - 8) % 24))
    return sorted(cron_times)


def build_block(cron_times):
    lines = [MARK_START]
    for minute, hour in cron_times:
        lines.append("    - cron: '%d %d * * *'  # 北京时间 %02d:%02d" % (minute, hour, (hour + 8) % 24, minute))
    if not cron_times:
        lines.append("    - cron: '0 0 * * *'  # 占位：CONFIG 里还没有账号时间")
    lines.append(MARK_END)
    return "\n".join(lines)


def rewrite(text, block):
    start = text.find(MARK_START)
    end = text.find(MARK_END)
    if start < 0 or end < 0:
        die("sport.yml 里找不到 cron-managed 标记，无法自动改写")
    return text[:start] + block + text[end + len(MARK_END):]


def main():
    cfg = load_config()
    slots = collect_times(cfg)
    if not slots:
        die("CONFIG 里没有解析到任何时间点")

    with open(WORKFLOW, "r", encoding="utf-8") as file:
        old_text = file.read()

    cron_times = to_utc(slots)
    new_text = rewrite(old_text, build_block(cron_times))

    if new_text == old_text:
        print("✅ cron 时间表已是最新，无需改动（共 %d 个时间点）" % len(cron_times))
        return 0

    with open(WORKFLOW, "w", encoding="utf-8") as file:
        file.write(new_text)
    print("✅ 已更新 cron 时间表，共 %d 个触发点：" % len(cron_times))
    for minute, hour in cron_times:
        print("   UTC %02d:%02d  →  北京时间 %02d:%02d" % (hour, minute, (hour + 8) % 24, minute))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
