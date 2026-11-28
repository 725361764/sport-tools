# sport-tools · 运动助手（多账号独立定时刷步）

Zepp Life（原小米运动）自动刷步工作流，由 `QD-sport-pro` 改造而来。

## 与 QD-sport-pro 的区别

| 对比项 | QD-sport-pro | sport-tools |
|---|---|---|
| 步数 | 所有账号共用一个随机区间 | **每个账号独立固定步数** |
| 运行时间 | 统一整点触发，一次跑完所有账号 | **每个账号独立时间，到点只跑该账号** |
| 账号互相影响 | 共用一次运行，前一个失败/变慢会影响后面的 | **账号完全隔离，互不影响** |
| 重复执行 | 只靠 crontab 时间点 | **状态落盘去重，同一时间点只跑一次** |

## 一、GitHub 侧准备

1. 仓库：`725361764/sport-tools`
2. `Settings → Secrets and variables → Actions` 里添加：

| Secret | 必填 | 说明 |
|---|---|---|
| `CONFIG` | ✅ | 账号配置 JSON（见下方） |
| `AES_KEY` | 选填 | 16 位密钥，把登录 token 加密后提交回仓库，减少重复登录 / 降低风控 |
| `PAT` | 选填 | 个人访问令牌（`repo` + `workflow` 权限）。不配也能刷步，但 token 与运行状态无法提交回仓库 |

3. 手动跑一次：`Actions → 运动助手-独立定时刷步 → Run workflow`，勾选 `force` 可忽略时间限制立即执行。

## 二、CONFIG 写法

```json
{
  "ACCOUNTS": [
    { "USER": "a@qq.com", "PWD": "password", "STEP": 20000, "TIME": "08:30", "NAME": "小米手环9" },
    { "USER": "13800000000", "PWD": "pwd2", "STEP": 18000, "TIME": "12:00,20:30", "NAME": "手环7" }
  ],
  "WINDOW_MINUTES": 10,
  "SLEEP_GAP": 5,
  "RETRY_MAX": 2,
  "USE_CONCURRENT": "False"
}
```

| 字段 | 说明 |
|---|---|
| `USER` | Zepp Life 登录账号（邮箱或手机号） |
| `PWD` | 密码 |
| `STEP` | 该账号的固定步数；也可写区间 `18000-20000`，每次在该区间随机取一个 |
| `TIME` | 该账号的运行时间，北京时间 `HH:MM`；多个时间点用逗号分隔（如 `08:30,21:00`）；不填默认 `08:00` |
| `NAME` | 备注名，只用于日志和通知展示 |
| `WINDOW_MINUTES` | 到点后的执行窗口（分钟），默认 10，用来容忍 GitHub 定时任务延迟 |
| `SLEEP_GAP` | 多个账号同时到期时，账号之间的间隔秒数，默认 5 |
| `RETRY_MAX` | 单账号失败后最多重试次数，默认 2（避免一直失败一直重试） |
| `USE_CONCURRENT` | `"True"` 时并发跑，默认顺序跑 |

> 兼容旧写法：`USER` / `PWD` 用 `#` 分隔多个账号，配合 `MIN_STEP` / `MAX_STEP` 和 `DEFAULT_TIME`，但推荐上面的 `ACCOUNTS` 写法。

## 三、通知（可选，全部留空即不推送）

| 字段 | 说明 |
|---|---|
| `EMAIL_TO` / `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` | 邮件通知，QQ 邮箱用 `smtp.qq.com` + 465 端口 + 授权码 |
| `PUSH_PLUS_TOKEN` | PushPlus 微信推送 |
| `PUSH_WECHAT_WEBHOOK_KEY` | 企业微信机器人 |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | Telegram Bot |

只在**本次真的执行了账号**时才推送，空跑不会发消息。

## 四、运行逻辑

1. 工作流每 10 分钟检查一次（`*/10 * * * *`，UTC 时间，脚本内部按北京时间匹配）
2. 逐个账号判断：当前时间是否落在该账号 `TIME` 的 `WINDOW_MINUTES` 窗口内
3. 到期才执行，执行的账号在 `state/run_state.json` 记录 `日期#账号#时间点`，同一天同一时间点只执行一次
4. 每个账号独立登录、独立提交、独立 try/except，一个账号异常不会影响其它账号
5. 步数服务端「只增不减」：若查询到今日已有更高步数，会跳过提交并在日志里说明

## 五、目录结构

```
main.py                     主程序：账号解析 / 时间判断 / 调度 / 提交
util/zepp_helper.py         华米(Zepp) 登录与数据提交
util/aes_help.py            AES 加解密（token 落盘加密）
util/notifier.py            邮件 / PushPlus / 企业微信 / Telegram 推送
state/run_state.json        运行状态（自动生成，用于去重）
.github/workflows/sport.yml 工作流
```

## 六、常见问题

- **步数没变**：① 今日服务端已有更高步数（只增不减，会跳过）② 账号密码错误 ③ 账号被风控需要重新授权
- **GitHub Actions 分钟数**：公开仓库的标准 runner 免费；私有仓库每 10 分钟跑一次容易超出免费额度，可把 `cron` 改成 `*/30 * * * *` 或改成公开仓库
- **时间不准**：GitHub 定时任务高峰期会延迟几分钟，`WINDOW_MINUTES` 保持 10 即可兜住
