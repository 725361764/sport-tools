# -*- coding: utf8 -*-
"""推送模块：邮件 / PushPlus / 企业微信 / Telegram，未配置则自动跳过"""
import smtplib
from datetime import datetime
from email.header import Header
from email.mime.text import MIMEText

import pytz
import requests


def _now_str():
    return datetime.now().astimezone(pytz.timezone("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")


def build_text(results, summary):
    lines = [summary, ""]
    for item in results:
        icon = "✅" if item.get("success") else "❌"
        target = str(item.get("target"))
        step = str(item.get("step"))
        note = "" if step == target else "（目标 %s）" % target
        lines.append("%s %s｜提交 %s 步%s｜时间 %s｜%s" % (
            icon, item.get("name"), step, note, item.get("time"), item.get("msg")))
    return "\n".join(lines)


def notify(cfg, results, summary):
    if not results:
        return
    text = build_text(results, summary)
    title = "%s 运动助手刷步通知" % _now_str()
    _email(cfg, title, text)
    _push_plus(cfg, title, text)
    _wechat(cfg, title, text)
    _telegram(cfg, title, text)


def _email(cfg, title, text):
    to_addr = (cfg.get("EMAIL_TO") or "").strip()
    host = (cfg.get("SMTP_HOST") or "").strip()
    user = (cfg.get("SMTP_USER") or "").strip()
    password = (cfg.get("SMTP_PASS") or "").strip()
    if not (to_addr and host and user and password):
        return
    port = int(cfg.get("SMTP_PORT", 465) or 465)
    message = MIMEText(text, "plain", "utf-8")
    message["Subject"] = Header(title, "utf-8")
    message["From"] = user
    message["To"] = to_addr
    try:
        if port == 587:
            server = smtplib.SMTP(host, port, timeout=20)
            server.starttls()
        else:
            server = smtplib.SMTP_SSL(host, port, timeout=20)
        server.login(user, password)
        server.sendmail(user, [x.strip() for x in to_addr.split(",") if x.strip()], message.as_string())
        server.quit()
        print("邮件推送成功：%s" % to_addr)
    except Exception as error:
        print("邮件推送失败：%s" % error)


def _push_plus(cfg, title, text):
    token = (cfg.get("PUSH_PLUS_TOKEN") or "").strip()
    if not token or token.upper() == "NO":
        return
    try:
        resp = requests.post(
            "http://www.pushplus.plus/send",
            data={"token": token, "title": title, "content": text.replace("\n", "<br>"),
                  "template": "html", "channel": "wechat"},
            timeout=15)
        print("PushPlus 推送：%s" % resp.text[:80])
    except Exception as error:
        print("PushPlus 推送异常：%s" % error)


def _wechat(cfg, title, text):
    key = (cfg.get("PUSH_WECHAT_WEBHOOK_KEY") or "").strip()
    if not key or key.upper() == "NO":
        return
    try:
        resp = requests.post(
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=%s" % key,
            json={"msgtype": "text", "text": {"content": "%s\n%s" % (title, text)}},
            timeout=15)
        print("企业微信推送：%s" % resp.text[:80])
    except Exception as error:
        print("企业微信推送异常：%s" % error)


def _telegram(cfg, title, text):
    token = (cfg.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (cfg.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return
    try:
        resp = requests.post(
            "https://api.telegram.org/bot%s/sendMessage" % token,
            json={"chat_id": chat_id, "text": "%s\n%s" % (title, text)},
            timeout=15)
        print("Telegram 推送：%s" % resp.text[:80])
    except Exception as error:
        print("Telegram 推送异常：%s" % error)
