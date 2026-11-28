<p align="center">
  <img src="assets/banner.svg" alt="sport-tools banner" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/GitHub%20Actions-cron-2088FF?logo=githubactions&logoColor=white" alt="Actions">
  <img src="https://img.shields.io/badge/Zepp%20Life-steps-f97316" alt="Zepp Life">
  <img src="https://img.shields.io/badge/Secret-1%20only-2ea44f" alt="Secret">
  <img src="https://img.shields.io/badge/License-MIT-8b5cf6" alt="License">
</p>

<h1 align="center">sport-tools</h1>

<p align="center">
  Zepp Life（原小米运动）多账号自动刷步 · <b>每个账号固定步数</b> · <b>按各自时间点触发</b> · 账号之间互不影响
</p>

---

## 🎯 它解决什么

`QD-sport-pro` 是所有账号共用一段随机步数、到点一次性全跑。如果你有多个账号，就会出现三个问题：步数不可控、时间不可控、一个账号失败或变慢会拖累其他账号。

**sport-tools 的做法**：把「步数」和「时间」都下放到每个账号自己身上，再由工作流的 cron 精确触发。

| 对比项 | QD-sport-pro | **sport-tools** |
|---|---|---|
| 步数 | 全局随机区间 | 每个账号写死的固定步数（不随机） |
| 触发 | 统一整点，一次跑全部账号 | 每个账号的 `TIME` 换算成 cron，到点只触发它 |
| 隔离 | 前一个失败会影响后面 | 独立登录 / 提交 / 异常捕获 |
| 重复执行 | 只靠 crontab 时间点 | 状态落盘去重，同一时间点当天只跑一次 |
| 依赖 | 需要 PAT | **只需要 1 个 Secret** |

## ✨ 特性一览

| | 能力 | 说明 |
|---|---|---|
| ⏰ | **按点触发** | cron 由各账号 `TIME` 生成，不做 10 分钟轮询 |
| 🔢 | **固定步数** | `STEP` 只接受单个整数，写区间会直接报错 |
| 🧩 | **账号隔离** | 单账号异常只影响自己，其余照常执行 |
| 🔁 | **状态去重** | `state/run_state.json` 记录 `日期#账号#时间点`，失败按 `RETRY_MAX` 重试 |
| 🛡️ | **只增不减** | 提交前先查今日步数，已更高就跳过，不做无效提交 |
| 🔔 | **多路通知** | 邮件 / PushPlus / 企业微信 / Telegram，可全关 |
| 🧪 | **可试跑** | `--dry-run` 只打印到期账号，`--force` 忽略时间立刻执行 |
| 🪶 | **零本地部署** | 全部跑在 GitHub Actions，不用服务器 |

## 🚀 三分钟上手

**第 1 步**：`Settings → Secrets and variables → Actions`，新建一个 Secret

| Name | Secret |
|---|---|
| `CONFIG` | 下方 JSON |

```json
{
  "ACCOUNTS": [
    { "USER": "你的账号@qq.com", "PWD": "你的密码", "STEP": 20000, "TIME": "08:30", "NAME": "小米手环9" }
  ],
  "WINDOW_MINUTES": 20
}
```

**第 2 步**：`Actions → 运动助手-按账号时间刷步 → Run workflow`，勾上 `force` 手动跑一次

**第 3 步**：日志出现下面两行就成功了

```
到期账号 1 个：小米手环9(手动)
小米手环9 目标=20000 提交=20000 -> 成功：success
```

> 之后就什么都不用管：到 `08:30` 自动触发，只跑这个账号。

## ⚙️ CONFIG 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `ACCOUNTS` | ✅ | 账号数组，数组里每一项就是一个账号 |
| `USER` | ✅ | Zepp Life 登录账号，邮箱或手机号 |
| `PWD` | ✅ | 密码 |
| `STEP` | ✅ | 该账号的**固定步数**，单个整数，例如 `20000` |
| `TIME` | ✅ | 该账号的运行时间，北京时间 `HH:MM`；一天跑两次写 `08:30,21:00` |
| `NAME` | — | 备注名，只用于日志和通知展示 |
| `WINDOW_MINUTES` | — | 到点后允许的延迟窗口（分钟），默认 20，用来兜 GitHub 延迟 |
| `SLEEP_GAP` | — | 多个账号同一分钟触发时的间隔秒数，默认 5 |
| `RETRY_MAX` | — | 单账号失败最多重试次数，默认 2 |
| `USE_CONCURRENT` | — | `"True"` 并发跑，默认顺序跑 |

## 🕒 时间换算表

cron 用 UTC，北京时间减 8 小时。常用对照：

| 北京时间 | cron | 北京时间 | cron |
|---|---|---|---|
| `06:00` | `0 22 * * *` | `14:00` | `0 6 * * *` |
| `07:30` | `30 23 * * *` | `18:00` | `0 10 * * *` |
| `08:30` | `30 0 * * *` | `20:00` | `0 12 * * *` |
| `12:00` | `0 4 * * *` | `21:15` | `15 13 * * *` |
| `13:20` | `20 5 * * *` | `23:00` | `0 15 * * *` |

改完 `TIME` 后让 cron 同步：本地跑 `python3 sync_cron.py` 重写 `sport.yml`，或直接改 `sport.yml` 里 `cron-managed` 区块那几行。

## 🔧 运行机制

```mermaid
flowchart TD
    A["GitHub cron 触发<br/>08:30 / 12:00 / 21:15"] --> B{"到点后 WINDOW_MINUTES<br/>分钟内？"}
    B -- 否 --> Z["跳过，不发通知"]
    B -- 是 --> C{"当天该时间点<br/>已执行过？"}
    C -- 是 --> Z
    C -- 否 --> D["登录 Zepp Life<br/>账号密码 → access_token"]
    D --> E["换 login_token / app_token / user_id"]
    E --> F["查询账号绑定设备"]
    F --> G["查询今日步数"]
    G --> H{"今日步数 ≥ 目标？"}
    H -- 是 --> I["跳过提交，只记状态"]
    H -- 否 --> J["生成报文，提交固定步数"]
    J --> K["写入 state/run_state.json"]
    I --> K
    K --> L["邮件 / PushPlus / 企业微信 / Telegram"]
```

要点：**没到点的不跑**，前一个账号被 GitHub 延迟也不会把后一个提前带跑；每个账号的失败互不影响。

## 🔔 通知（可选）

在 `CONFIG` 里追加字段即可，全部留空就不推送；只在**真的执行了账号**时发消息，空跑不发。

| 通道 | 字段 |
|---|---|
| 邮件 | `EMAIL_TO` / `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` |
| PushPlus | `PUSH_PLUS_TOKEN` |
| 企业微信机器人 | `PUSH_WECHAT_WEBHOOK_KEY` |
| Telegram | `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` |

QQ 邮箱示例：`SMTP_HOST=smtp.qq.com`、`SMTP_PORT=465`、`SMTP_PASS` 填授权码（不是登录密码）。

## 📁 目录结构

```
main.py                      主程序：账号解析 / 时间判断 / 调度 / 提交
sync_cron.py                 本地工具：按 CONFIG 的 TIME 重写 sport.yml 的 cron
util/zepp_helper.py          登录链路 + 按目标步数生成上报报文
util/aes_help.py             AES 加解密（token 落盘加密）
util/notifier.py             邮件 / PushPlus / 企业微信 / Telegram
config.example.json          CONFIG 示例
assets/banner.svg            介绍页横幅
state/run_state.json         运行状态（自动生成，用于去重）
.github/workflows/sport.yml  刷步工作流
```

## 📚 文档

| 文档 | 内容 |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | 完整使用手册：Secret 配置、多账号多设备、通知、cron 同步、排错表 |
| [config.example.json](config.example.json) | CONFIG 可直接抄的模板 |

## ❓ 常见问题

| 症状 | 原因 / 处理 |
|---|---|
| 日志说「当前没有到期账号」 | 正常空跑，这个时间点不在窗口内 |
| 提交成功但 App 步数没变 | 今日服务端已有更高步数（只增不减），已跳过；次日正常 |
| 登录失败 / `status: 400` | 账号或密码错误，或账号需要重新授权 |
| 到点没触发 | 先确认 cron 已按 `TIME` 生成，再看 Actions 是否被延迟（`WINDOW_MINUTES` 兜） |
| 想立刻测一次 | `Run workflow` 勾 `force` |

## ⚠️ 说明

- 本项目仅用于个人账号的运动数据同步与接口学习，请勿用于商业用途或违反平台规则的行为。
- 账号密码只放在仓库 Secret 里，不要写进代码或提交到仓库。
- 步数请保持合理数值，短时间内大幅跳变容易触发平台风控。
