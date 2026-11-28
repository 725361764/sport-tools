"""Zepp Life / 小米运动 接口封装（sport-tools 自包含版）

与 QD-sport-pro 的区别：不再依赖抓包得到的固定报文，
改为按「目标步数」自动生成报文，因此每个账号可以安全使用不同的固定步数。

报文结构（与 App 上报同构）：
    [{data_hr, date, data:[{start,stop,value,tz,did,src}], summary, source, type}]
    - data_hr：1440 字节心率（每分钟 1 字节，255 表示无数据）
    - value  ：1440 * 3 字节，每 3 字节 = uint16 小端(每分钟步数 * 16) + 1 字节保留位
    - summary：JSON 字符串，总步数以 stp.ttl 为准（服务端只认这个值）
"""
import base64
import json
import random
import re
import traceback
import urllib.parse
import uuid
from datetime import datetime

import pytz
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from util.aes_help import HM_AES_KEY, HM_AES_IV

UA = "MiFit6.14.0 (M2012K11C; Android 12; Density/2.75)"
BJ_TZ = pytz.timezone("Asia/Shanghai")


def get_beijing_time():
    return datetime.now().astimezone(BJ_TZ)


def get_time():
    """毫秒时间戳"""
    return "%.0f" % (get_beijing_time().timestamp() * 1000)


def get_access_token(text):
    result = re.compile("(?<=access=).*?(?=&)").findall(text or "")
    return result[0] if result else None


def encrypt_raw(plaintext, key=HM_AES_KEY, iv=HM_AES_IV):
    """登录接口要求提交原始密文字节，不能是 base64"""
    if isinstance(plaintext, str):
        plaintext = plaintext.encode("utf-8")
    return AES.new(key, AES.MODE_CBC, iv=iv).encrypt(pad(plaintext, AES.block_size))


# ---------------- 登录链路 ----------------

def login_access_token(user, password):
    """账号密码 -> access_token"""
    headers = {
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "app_name": "com.xiaomi.hm.health",
        "appname": "com.xiaomi.hm.health",
        "appplatform": "android_phone",
        "x-hm-ekv": "1",
        "hm-privacy-ceip": "false",
    }
    login_data = {
        "emailOrPhone": user,
        "password": password,
        "state": "REDIRECTION",
        "client_id": "HuaMi",
        "country_code": "CN",
        "token": "access",
        "redirect_uri": "https://s3-us-west-2.amazonaws.com/hm-registration/successsignin.html",
    }
    plaintext = urllib.parse.urlencode(login_data).encode("utf-8")
    resp = requests.post("https://api-user.zepp.com/v2/registrations/tokens",
                         data=encrypt_raw(plaintext), headers=headers, timeout=15)
    code = get_access_token(resp.url) or get_access_token(resp.headers.get("Location", ""))
    if code is None:
        return None, "登录失败（账号或密码错误），status: %d" % resp.status_code
    return code, None


def grant_login_tokens(access_token, device_id, is_phone=False):
    """access_token -> login_token / app_token / user_id"""
    headers = {
        "User-Agent": UA,
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "app_name": "com.xiaomi.hm.health",
        "appname": "com.xiaomi.hm.health",
        "appplatform": "android_phone",
        "x-request-id": str(uuid.uuid4()).upper(),
        "accept-language": "zh-CN",
        "cv": "50818_6.14.0",
        "v": "2.0",
    }
    if is_phone:
        data = {
            "app_name": "com.xiaomi.hm.health",
            "app_version": "6.14.0",
            "code": access_token,
            "country_code": "CN",
            "device_id": device_id,
            "device_model": "phone",
            "grant_type": "access_token",
            "third_name": "huami_phone",
        }
    else:
        data = {
            "app_name": "com.xiaomi.hm.health",
            "app_version": "6.14.0",
            "code": access_token,
            "country_code": "CN",
            "device_id": device_id,
            "device_model": "android_phone",
            "dn": "account.zepp.com,api-user.zepp.com,api-mifit.zepp.com,api-watch.zepp.com,"
                  "app-analytics.zepp.com,api-analytics.huami.com,auth.zepp.com",
            "grant_type": "access_token",
            "lang": "zh_CN",
            "os_version": "1.5.0",
            "source": "com.xiaomi.hm.health:6.14.0:50818",
            "third_name": "email",
        }
    resp = requests.post("https://account.huami.com/v2/client/login",
                         data=data, headers=headers, timeout=20).json()
    try:
        if resp.get("result") != "ok":
            return None, None, None, "客户端登录失败：%s" % resp.get("result")
        info = resp["token_info"]
        return info["login_token"], info["app_token"], info["user_id"], None
    except Exception:
        return None, None, None, "提取 token 失败：%s" % json.dumps(resp, ensure_ascii=False)[:120]


def grant_app_token(login_token):
    """用 login_token 续期 app_token"""
    url = ("https://account-cn.huami.com/v1/client/app_tokens?app_name=com.xiaomi.hm.health"
           "&dn=api-user.huami.com%2Capi-mifit.huami.com%2Capp-analytics.huami.com"
           "&login_token=%s" % login_token)
    resp = requests.get(url, headers={"User-Agent": "MiFit/5.3.0 (iPhone; iOS 14.7.1; Scale/3.00)"}, timeout=20)
    if resp.status_code != 200:
        return None, "请求异常：%d" % resp.status_code
    body = resp.json()
    if body.get("result") != "ok":
        return None, "请求失败：%s" % body.get("error_code")
    return body["token_info"]["app_token"], None


def check_app_token(app_token):
    """校验 app_token 是否仍然有效"""
    params = {
        "r": str(uuid.uuid4()),
        "userid": "1188760659",
        "appid": "428135909242707968",
        "channel": "Normal",
        "country": "CN",
        "cv": "50818_6.14.0",
        "device": "android_31",
        "device_type": "android_phone",
        "lang": "zh_CN",
        "timezone": "Asia/Shanghai",
        "v": "2.0",
    }
    headers = {"User-Agent": UA, "apptoken": app_token, "country": "CN",
               "channel": "Normal", "v": "2.0", "appname": "com.xiaomi.hm.health"}
    try:
        resp = requests.get("https://api-mifit-cn3.zepp.com/huami.health.getUserInfo.json",
                            params=params, headers=headers, timeout=10)
        if resp.status_code != 200:
            return False, "请求异常：%d" % resp.status_code
        body = resp.json()
        return body.get("message") == "success", body.get("message")
    except Exception:
        return False, "校验异常"


def get_bind_devices(app_token, userid):
    """查询账号已绑定设备列表"""
    try:
        body = requests.get(
            "https://api-mifit-cn.huami.com/v1/device/binds.json?userid=%s&t=%s&r=%s"
            % (userid, get_time(), uuid.uuid4()),
            headers={"apptoken": app_token, "User-Agent": UA}, timeout=10).json()
        return body.get("items") or []
    except Exception as error:
        print("查询绑定设备异常：%s" % error)
        return []


def get_user_device_id(app_token, userid):
    """取已绑定设备的 deviceId（优先手环）"""
    items = get_bind_devices(app_token, userid)
    for item in items:
        if item.get("deviceType") == 0:
            did = item.get("deviceId") or item.get("mac")
            if did:
                return str(did).replace(":", "").upper()
    for item in items:
        name = str(item.get("productName", "")).lower()
        if any(word in name for word in ("band", "watch", "手环", "手表")):
            did = item.get("deviceId") or item.get("mac")
            if did:
                return str(did).replace(":", "").upper()
    return None


def get_today_steps(app_token, userid):
    """查询今日已记录总步数（失败返回 None）"""
    try:
        day = get_beijing_time().strftime("%Y-%m-%d")
        body = requests.get(
            "https://api-mifit-cn.huami.com/v1/data/band_data.json",
            params={"userid": userid, "from_date": day, "to_date": day,
                    "query_type": "summary", "byteLength": 8, "device_type": 0},
            headers={"apptoken": app_token, "User-Agent": UA}, timeout=10).json()
        rows = body.get("data") or []
        if not rows:
            return None
        summary = json.loads(base64.b64decode(rows[0]["summary"]).decode("utf-8", "ignore"))
        ttl = summary.get("stp", {}).get("ttl")
        return int(ttl) if ttl is not None else None
    except Exception:
        return None


# ---------------- 报文生成 ----------------

def _b64(data):
    return base64.b64encode(bytes(data)).decode("utf-8")


def _minute_steps(total):
    """把总步数按活跃时段（07:00-22:00）分配成 1440 个每分钟值"""
    total = max(0, int(total))
    start_min, end_min = 420, 1320
    span = end_min - start_min
    weights = [random.uniform(0.6, 1.4) for _ in range(span)]
    weight_sum = sum(weights)
    alloc = [int(total * weight / weight_sum) for weight in weights]
    alloc[-1] += total - sum(alloc)
    result = [0] * 1440
    result[start_min:end_min] = alloc
    return result


def _heart_rate():
    series = [255] * 1440
    for index in range(420, 1320):
        if random.random() < 0.75:
            series[index] = random.randint(70, 100)
    return series


def _stage_segments(total):
    """把总步数拆成几段运动记录，保证加起来等于总步数"""
    total = max(0, int(total))
    windows = [(420, 500), (560, 640), (700, 760), (900, 980), (1100, 1180)]
    picks = random.sample(windows, k=random.randint(3, len(windows)))
    ratios = [random.uniform(0.5, 1.5) for _ in picks]
    ratio_sum = sum(ratios)
    segments, used = [], 0
    for position, (window, ratio) in enumerate(zip(picks, ratios)):
        steps = total - used if position == len(picks) - 1 else int(total * ratio / ratio_sum)
        used += steps
        segments.append({
            "start": window[0],
            "stop": window[1],
            "mode": random.choice([1, 3, 4]),
            "dis": int(steps * 0.58),
            "cal": int(steps * 0.028),
            "step": steps,
        })
    return segments


def build_summary(step):
    return {
        "v": 6,
        "slp": {"st": 1628296479, "ed": 1628296479, "dp": 0, "lt": 0, "wk": 0, "usrSt": -1440,
                "usrEd": -1440, "wc": 0, "is": 0, "lb": 0, "to": 0, "dt": 0, "rhr": 0, "ss": 0},
        "stp": {
            "ttl": int(step),
            "dis": int(step * 0.58),
            "cal": int(step * 0.028),
            "wk": random.randint(35, 60),
            "rn": 50,
            "runDist": int(step * 0.42),
            "runCal": int(step * 0.022),
            "stage": _stage_segments(step),
        },
        "goal": 8000,
        "tz": 28800,
    }


def build_payload(step, date_str, device_id):
    """生成 data_json（与 App 抓包同构，步数曲线按目标值自动生成）"""
    raw_steps = bytearray()
    for value in _minute_steps(step):
        raw_steps += min(value * 16, 0xFFFF).to_bytes(2, "little") + b"\x00"

    item = [{
        "data_hr": _b64(bytes(_heart_rate())),
        "date": date_str,
        "data": [{
            "start": 0,
            "stop": 1439,
            "value": _b64(bytes(raw_steps)),
            "tz": 32,
            "did": device_id,
            "src": 24,
        }],
        "summary": json.dumps(build_summary(step), separators=(",", ":")),
        "source": 24,
        "type": 0,
    }]
    text = json.dumps(item, separators=(",", ":"), ensure_ascii=False).replace("/", "\\/")
    return urllib.parse.quote(text, safe="")


def post_fake_brand_data(step, app_token, userid, device_id=None):
    """提交步数（device_id 为空时用默认设备号，兼容未绑定手环的账号）"""
    target_dev_id = str(device_id) if device_id else "DA932FFFFE8816E7"
    data_json = build_payload(int(step), get_beijing_time().strftime("%Y-%m-%d"), target_dev_id)
    url = "https://api-mifit-cn.huami.com/v1/data/band_data.json?&t=%s&r=%s" % (get_time(), uuid.uuid4())
    body = ("userid=%s&last_sync_data_time=1597306380&device_type=0&last_deviceid=%s&data_json=%s"
            % (userid, target_dev_id, data_json))
    try:
        resp = requests.post(url, data=body,
                             headers={"apptoken": app_token, "User-Agent": UA,
                                      "Content-Type": "application/x-www-form-urlencoded"},
                             timeout=25)
    except Exception:
        return False, "提交异常：%s" % traceback.format_exc().strip().splitlines()[-1]
    if resp.status_code != 200:
        return False, "提交步数异常：%d" % resp.status_code
    try:
        message = resp.json().get("message", "")
    except Exception:
        return False, "返回内容异常：%s" % resp.text[:120]
    return (message == "success"), message
