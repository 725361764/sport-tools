# sport-tools · 运动助手（按账号时间刷步）

Zepp Life（原小米运动）自动刷步工作流，由 `QD-sport-pro` 改造而来。

## 与 QD-sport-pro 的区别

| 对比项 | QD-sport-pro | sport-tools |
|---|---|---|
| 步数 | 所有账号共用一个随机区间 | **每个账号独立的固定步数** |
| 触发方式 | 统一整点触发，一次跑完所有账号 | **每个账号的 TIME 换算成 cron，到点只触发这个账号**（不轮询） |
| 账号互相影响 | 共用一次运行，前一个慢/失败会影响后面的 | **账号完全隔离，独立登录 / 提交 / 异常捕获** |
| 重复执行 | 只靠 crontab 时间点 | **状态落盘去重，同一天同一时间点只执行一次** |

## 一、GitHub 侧准备

`Settings → Secrets and variables → Actions` 添加：

| Secret | 必填 | 说明 |
|---|---|---|
| `CONFIG` | ✅ | 账号配置 JSON（见下方），每个账号写自己的 STEP 和 TIME |
| `PAT` | ✅ | 个人访问令牌（repo + workflow 权限）。用于提交运行状态、以及自动改写 cron 时间表 |

> 为什么需要 PAT：工作流跑完要把 state/run_state.json 推回仓库做去重；另外改了账号时间之后，需要它把新的 cron 时间表提交回仓库。

## 二、CONFIG 写法

```json
{
  "ACCOUNTS": [
    { "USER": "a@qq.com",    "PWD": "password",  "STEP": 20000, "TIME": "08:30", "NAME": "小米手环9" },
    { "USER": "13800000000", "PWD": "password2", "STEP": 18000, "TIME": "12:00", "NAME": "手环7" },
    { "USER": "b@qq.com",    "PWD": "password3", "STEP": 15000, "TIME": "21:15", "NAME": "手环8" }
  ],
  "WINDOW_MINUTES": 20,
  "SLEEP_GAP": 5,
  "RETRY_MAX": 2,
  "USE_CONCURRENT": "False"
}
```

| 字段 | 说明 |
|---|---|
| `USER` | Zepp Life 登录账号（邮箱或手机号） |
| `PWD` | 密码 |
| `STEP` | 该账号的**固定步数**（单个整数，例如 20000），不随机 |
| `TIME` | 该账号的运行时间，北京时间 HH:MM；一天要跑两次就写 `08:30,21:00` |
| `NAME` | 备注名，只用于日志和通知展示 |
| `WINDOW_MINUTES` | 到点后允许的延迟窗口（分钟），建议 20，用于兜住 GitHub 定时任务的延迟 |
| `SLEEP_GAP` | 多个账号恰好同一分钟触发时，账号之间的间隔秒数 |
| `RETRY_MAX` | 单账号失败后最多重试次数，默认 2 |
| `USE_CONCURRENT` | `"True"` 时同批账号并发跑，默认顺序跑 |

## 三、改了时间之后必做一步

Actions →「同步账号定时时间表」→ Run workflow。

它读 `secrets.CONFIG`，把每个账号的 TIME（北京时间）换算成 UTC，重写 sport.yml 的 cron 区块并提交：

```
北京时间 08:30 → cron: '30 0 * * *'
北京时间 21:15 → cron: '15 13 * * *'
```

不跑这一步，cron 还是旧时间，账号只会在旧时间点被触发。

## 四、通知（可选，全部留空即不推送）

| 字段 | 说明 |
|---|---|
| `EMAIL_TO` / `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` | 邮件通知，QQ 邮箱用 smtp.qq.com + 465 端口 + 授权码 |
| `PUSH_PLUS_TOKEN` | PushPlus 微信推送 |
| `PUSH_WECHAT_WEBHOOK_KEY` | 企业微信机器人 |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | Telegram Bot |

只在**本次真的执行了账号**时才推送，空跑不会发消息。

## 五、运行逻辑

1. cron 表里是每个账号 TIME 换算出来的 UTC 时间点，一个账号一个触发点，**不做定时轮询**
2. 触发后按北京时间比对：在账号 TIME 之后 WINDOW_MINUTES 分钟内的才执行，还没到点的不跑
3. 执行的账号在 state/run_state.json 记录 `日期#账号#时间点`，同一天同一时间点只执行一次，失败按 RETRY_MAX 重试
4. 每个账号独立登录、独立提交、独立 try/except，一个账号异常不影响其它账号
5. 服务端「只增不减」：若今日已有更高步数，会跳过提交并在日志里说明

## 六、时间准确性说明

- GitHub 定时任务粒度是 5 分钟，高峰期会延迟 5～15 分钟，所以用 WINDOW_MINUTES（建议 20）兜住延迟
- 两个账号的 TIME 建议**间隔 ≥ 25 分钟**，否则前一个触发延迟时可能把后一个账号提前带跑（步数照样会刷上，只是时间偏早）
- 想立刻验证：Actions →「运动助手-按账号时间刷步」→ Run workflow，勾 force
- 公开仓库的标准 runner 免费；私有仓库按分钟计费，账号多的话建议公开或减少时间点

## 七、目录结构

```
main.py                            主程序：账号解析 / 时间判断 / 调度 / 提交
sync_cron.py                       按 CONFIG 的 TIME 生成 sport.yml 的 cron 时间表
util/zepp_helper.py                华米(Zepp) 登录与数据提交（按目标步数生成报文）
util/aes_help.py                   AES 加解密
util/notifier.py                   邮件 / PushPlus / 企业微信 / Telegram 推送
state/run_state.json               运行状态（自动生成，用于去重）
.github/workflows/sport.yml        刷步工作流（cron 由 sync_cron.py 维护）
.github/workflows/sync_cron.yml    cron 时间表同步工作流
```

## 八、常见问题

- **步数没变**：① 今日服务端已有更高步数（只增不减，会跳过）② 账号密码错误 ③ 账号被风控需要重新授权
- **到点没跑**：先确认 cron 已按你的时间生成（跑一次「同步账号定时时间表」），再看 Actions 日志里的「当前没有到期账号」
- **想改回手动**：删掉 cron 区块、只保留 workflow_dispatch 即可
