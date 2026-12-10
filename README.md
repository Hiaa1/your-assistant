# your-assistant

> 本地优先的个人助手：只读邮件归档、任务倒计时、macOS 原生日程、每日复盘、Classic Macintosh 原生桌面端与 7.5" 三色墨水屏看板，全部跑在自己的电脑上。

<p align="center">
  <img src="docs/screenshots/mac-today.png" width="820" alt="Your Assistant macOS 原生客户端首页">
</p>

## 特性

- **原生 macOS App（Classic Macintosh 复古像素风）**：SwiftUI 原生客户端（macOS 14+），内置 `ChillBitmap_16px` 点阵字体、像素天气与像素 Emoji；支持顶部状态栏常驻倒计时、`⌥Space` 全局快速指令悬浮条、自动托管本地后台服务，以及内置墨水屏电子纸画框预览与一键 BLE 推屏
- **7.5" 三色墨水屏硬件联动**：浮世绘像素风 `800×480` 黑/白/红看板（日期/农历/月历/二十四节气/实时天气/macOS 日程/待办 + 16 幅每日轮换小画），`09:00–23:00` 整点内容哈希去重无变化不刷屏；配套硬件固件与 BLE 驱动见独立仓库 [**Hiaa1/screen_play**](https://github.com/Hiaa1/screen_play)，接入指南见 [docs/EINK_GUIDE.md](docs/EINK_GUIDE.md)
- **macOS 原生日历联动**：基于原生 EventKit 读写本机/iCloud 日历，支持自然语言增改删日程与今日待办幂等同步
- **只读邮件**：只做 `SELECT (readonly)` / `UID SEARCH` / `BODY.PEEK`，没有 SMTP/POP3，不会替你发信或删信
- **7 类归档与分级提醒**：论文/导师、活动、宣讲会、论坛、学校公示、广告、其他，可手动改判并学成规则；重要邮件反复提醒，其余不打扰
- **今日任务**：一行一条，倒计时 25 分钟（可改），归零弹「休息一下」，支持继续正计时
- **每日复盘**：20:00 汇总当天 pi/codex/agy 会话，提炼纠错规则，写进 `vault/reviews/`
- **资料索引**：Markdown 笔记 jieba 分词 + SQLite FTS5，回答带 `path:line`
- **像素风 Web**：Win98 窗口、A4 纸卡片、翻牌时钟、可拖拽排序、像素 emoji，支持局域网手机访问
- **本地优先**：所有个人数据在 `vault/`、`data/`、`memory/`（均不进 Git），默认只监听 `127.0.0.1`

## 界面展示

### 原生 macOS App

| 今日看板（点阵时钟 / 像素天气 / 任务 / 日历） | 墨水屏控制台（电子纸画框预览 / 一键 BLE 推屏） |
| --- | --- |
| ![](docs/screenshots/mac-today.png) | ![](docs/screenshots/mac-eink.png) |

<p align="center">
  <img src="docs/screenshots/mac-menubar.png" width="320" alt="macOS 顶部状态栏常驻弹窗"><br>
  <sub>顶部状态栏常驻：关闭主窗口后自动退为纯菜单栏图标，实时显示倒计时、天气、待办与一键推屏</sub>
</p>

### 7.5" 三色墨水屏看板

<p align="center">
  <img src="docs/screenshots/eink-board.png" width="680" alt="7.5 寸 800x480 三色浮世绘像素风墨水屏看板">
</p>

本仓库负责应用层数据采集（天气、macOS 日历、今日待办）、SHA-256 内容哈希去重与 `800×480` 三色浮世绘看板渲染（[`scripts/render_eink_c2.py`](scripts/render_eink_c2.py)）；底层硬件固件（BLOZI Endor Telink0750 / TLSR8359 + UC8179）与 BLE v2 写入驱动由配套开源仓库 [**Hiaa1/screen_play**](https://github.com/Hiaa1/screen_play) 提供：

- **零核心依赖**：不向本仓库引入 `Pillow` / `bleak` / `lunardate`，不需要墨水屏也能零成本运行全部软件功能
- **多屏防误刷**：按硬件 MAC（`A4:C1:38:XX:XX:XX`）精确寻址，同时支持 BLE 实时读电量
- **省电机制**：`09:00–23:00` 整点仅在画面内容变化时推屏，夜间静默；从零刷机与接入教程见 [docs/EINK_GUIDE.md](docs/EINK_GUIDE.md)

### 像素风 Web 端

| 首页（任务卡 / 像素 emoji） | 邮件详情（HTML + 内嵌图） |
| --- | --- |
| ![](docs/screenshots/home.png) | ![](docs/screenshots/mail.png) |

| 每日问候 | 历史总结日历 |
| --- | --- |
| ![](docs/screenshots/greeting.png) | ![](docs/screenshots/calendar.png) |

## 快速开始

### 1. 启动本地后端

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone git@github.com:Hiaa1/your-assistant.git
cd your-assistant
uv sync --locked --group dev

cp .env.example .env && chmod 600 .env
# 填 ASSISTANT_EMAIL_ADDRESS / ASSISTANT_EMAIL_PASSWORD
# 填 ASSISTANT_PASSWORD / ASSISTANT_SESSION_SECRET

uv run your-assistant doctor --net   # 检查目录、IMAP、LLM
uv run your-assistant index          # 索引 vault/
uv run your-assistant sync           # 只读拉一次邮件
uv run your-assistant serve          # 打开 http://127.0.0.1:8000
```

手机访问需要显式授权：`uv run your-assistant serve --allow-lan`，然后用
`uv run your-assistant link --allow-lan` 打印带 key 的链接。

### 2. 使用原生 macOS App（macOS 14+）

- **方式一：下载预编译包**  
  从 [GitHub Releases](https://github.com/Hiaa1/your-assistant/releases) 下载 `YourAssistant-v0.2.0-macos-arm64.dmg`（Apple Silicon），将 `YourAssistant.app` 拖入 `/Applications`。  
  预编译包为本地 ad-hoc 签名，首次打开如提示未验证开发者，可右键「打开」或运行 `xattr -cr /Applications/YourAssistant.app`。App 会按 `YOUR_ASSISTANT_ROOT` → `~/your-assistant` 等约定自动探测你的后端目录并托管启动。

- **方式二：本机源码打包（推荐，自动绑定当前仓库目录）**  
  ```bash
  ./scripts/build_macos_app.sh
  open dist/YourAssistant.app
  ```
  如需构建不含本机绝对路径的可分发 `.dmg` 安装包：
  ```bash
  ./scripts/build_macos_app.sh --release
  ```

## 真实使用方式

1. **早上打开**：6 点后第一次进首页会弹问候，告诉你日期、节日和一句不咸不淡的祝福，四周散着随机像素图标。
2. **桌面 & 墨水屏联动**：在 Mac App 或网页用自然语言增改日程、勾选待办；整点自动同步到桌面的 7.5" 三色墨水屏，也可以在 App 的「墨水屏」页或状态栏一键强制推屏。
3. **看未读**：邮件卡片只显示今天收到的数量和分类，点开是完整 HTML 正文，内嵌图片直接显示；读过的邮件本地和服务器都会标已读。
4. **开始干活**：点任务前的闹钟，Today 下面出现紫色焦点卡，顶部状态栏同步跳动倒计时，归零弹「休息一下」。
5. **中午/晚上**：任务累计时间、完成勾选都写进 `vault/tasks/YYYY-MM-DD.md`，第二天 00:05 自动归档到 `vault/tasks/archive/YYYY-MM.md`。
6. **每天 20:00**：自动读本机（及可选远端主机）上的 pi/codex/agy 会话，生成复盘和纠错案例；也可以点「立即总结」手动触发，带阶段进度条。
7. **写东西**：`vault/blog/*.md` 放文章，首页会出现博客卡片；草稿先放 `vault/blog/_drafts/`，不进列表。

## 目录结构

```text
macos/
  Package.swift                 SwiftPM 工程（SwiftUI 原生 macOS 客户端）
  Sources/YourAssistantApp/     Classic Macintosh 像素风主窗、状态栏、悬浮指令条与墨水屏控制台
src/your_assistant/
  config.py                     环境变量 → Settings
  web.py                        FastAPI Web 路由、模板、会话
  api_v1.py                     供原生 macOS App 调用的 JSON API v1
  mail.py                       邮件仓库 + 规则分类
  imap.py                       只读 IMAP 适配器
  tasks.py                      今日任务、倒计时、归档
  knowledge.py                  Markdown 索引与检索
  review.py                     每日复盘
  agentlog.py                   pi/codex/agy 会话解析
  blog.py                       博客文章
  weather.py & weather_icons.py 实时天气与像素天气图标映射
  eink.py                       7.5" 墨水屏快照、哈希去重与推屏桥接
  macos_calendar.py             原生 EventKit 读写 macOS 日历与自然语言日程解析
  traffic.py                    本机 + 远端 Clash 代理流量汇总
  templates/                    Jinja2 模板
  static/                       CSS、点阵字体、像素天气与像素 emoji
scripts/
  build_macos_app.sh            SwiftUI macOS App 打包脚本（支持 --release 生成无隐私 DMG）
  render_eink_c2.py             7.5" 三色墨水屏浮世绘看板渲染器（调用 screen_play 驱动推屏）
docs/
  EINK_GUIDE.md                 7.5" 墨水屏接入、多屏区分与整点自动推送教程
  screenshots/                  脱敏界面与墨水屏展示截图
vault/                          个人内容：笔记、博客、复盘（不进 Git）
memory/                         纠错案例（不进 Git）
data/                           SQLite、邮件缓存、墨水屏本地预览（不进 Git）
```

个人内容与代码的边界、分发方式、自建仓库步骤见 [DISTRIBUTE.md](DISTRIBUTE.md)。

## 配置

所有配置走环境变量，见 `.env.example`。常用：

| 变量 | 说明 |
| --- | --- |
| `ASSISTANT_EMAIL_ADDRESS` / `ASSISTANT_EMAIL_PASSWORD` | 邮箱与客户端专用密码 |
| `ASSISTANT_PASSWORD` | Web / App 本地登录密码 |
| `ASSISTANT_SESSION_SECRET` | 登录 cookie 签名密钥 |
| `ASSISTANT_ALLOW_LAN` | 是否允许局域网访问，默认 false |
| `ASSISTANT_MARK_SEEN_REMOTE` | 读邮件时是否同步服务器已读（写操作） |
| `ASSISTANT_MAIL_INTERVAL_SECONDS` | 邮件同步间隔，默认 300 |
| `ASSISTANT_LLM_MODEL` / `ASSISTANT_LLM_API_KEY` | 模型配置，默认复用 pi 的 deepseek |
| `ASSISTANT_EINK_ENABLED` / `ASSISTANT_EINK_HOURS` | 是否启用墨水屏整点自动推送及触发时段（默认 `9-23`） |
| `ASSISTANT_EINK_ADDRESS` | 目标墨水屏硬件 MAC（如 `A4:C1:38:11:22:33`），多块同款屏时用于区分 |

## 相关项目

- [**Hiaa1/screen_play**](https://github.com/Hiaa1/screen_play) — 7.5" 800×480 三色 BLOZI TLSR8359/UC8179 墨水屏预编译固件、BLE v2 写入驱动 CLI 与 Python API

## 开发

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --locked pytest
```

CI 在 `.github/workflows/ci.yml`，跑同样的三条。

## 已知限制

- 没有发送邮件、删除邮件、回复草稿（`ports.py` 里留了 `MailSender` 接缝）
- 提醒只在站内与 macOS 本地通知，没有远程推送通道（`Notifier` 端口预留）
- 分类规则可按个人邮箱在 `rules/mail_rules.yaml` 自定义
- 没有向量检索，只有 FTS5 关键词

## 许可

MIT
