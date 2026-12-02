# 7.5" 三色墨水屏组件使用指南

本指南面向**第二个人或新设备从零接入** `your-assistant` 的 7.5 寸三色（黑/白/红）墨水屏看板：包含硬件驱动安装、多块同款屏幕区分、macOS 日历同步，以及 `09:00–23:00` 后台整点自动推送。

---

## 1. 架构分工（为什么要分成两个仓库）

```text
your-assistant（本仓库：应用层）
  ├─ src/your_assistant/eink.py           采集今日天气/日程/待办 → 生成快照 → SHA-256 去重
  ├─ src/your_assistant/macos_calendar.py 原生 Swift EventKit 读写 macOS 日历
  ├─ src/your_assistant/worker.py         APScheduler 每天 09:00–23:00 整点触发检查
  └─ scripts/render_eink_c2.py            浮世绘像素风 800×480 三色看板渲染器（含 16 幅每日小画）
             │
             ▼ 调用纯硬件写入接口（epd_ble.py / epd_cli.py）
screen_play（硬件驱动层：https://github.com/Hiaa1/screen_play）
  ├─ firmware/ATC_Paper.bin               7.5" BLOZI Endor Telink0750 预编译固件（新屏 15 秒直刷）
  └─ host/epd_ble.py & epd_cli.py         BLE 扫描、多屏 MAC 寻址、电量读取、PackBits RLE 推图
```

- **本仓库零额外核心依赖**：不向 `pyproject.toml` 引入 `Pillow` / `bleak` / `lunardate`，不需要墨水屏的人可零成本使用 `your-assistant`。
- **内容不变零刷屏**：每次整点先计算上屏字段（日期、天气、日程、待办）的 SHA-256 哈希，未变化直接跳过，不拉起蓝牙也不闪屏省电。

---

## 2. 从零 5 步跑通（第二个人快速上手）

前提：已按 [README.md](../README.md) 跑通 `your-assistant` 基础环境，且手头有一块 7.5 寸 BLOZI Endor Telink0750 三色墨水屏。

### 第 1 步：准备硬件驱动仓库 `screen_play`

```bash
git clone https://github.com/Hiaa1/screen_play.git ~/screen_play
cd ~/screen_play
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> **如果你的屏幕是全新刚买回来、还没刷过自定义固件**：  
> 按 [`screen_play/FLASH_GUIDE.md`](https://github.com/Hiaa1/screen_play/blob/main/FLASH_GUIDE.md) 接 3 根线（`GND` / `3.3V` / `TX→SWS`），执行一条命令刷入仓库现成的 `firmware/ATC_Paper.bin`（约 15 秒，无需重新编译），插回电池即可。

### 第 2 步：在 `.env` 配置路径并扫描拿到自己屏幕的 MAC

回到 `your-assistant` 目录，在 `.env` 填入你刚克隆的 `screen_play` 路径（路径可按实际修改）：

```bash
ASSISTANT_EINK_PYTHON=~/screen_play/.venv/bin/python
ASSISTANT_EINK_DRIVER_DIR=~/screen_play/host
ASSISTANT_EINK_SCRIPT=./scripts/render_eink_c2.py
```

扫描附近的 7.5 寸墨水屏，查看每块屏独一无二的硬件 MAC 与实时电量：

```bash
uv run your-assistant eink --scan
```

示例输出：
```text
发现 1 块 7.5 寸墨水屏：
  1. B75_112233 | MAC=A4:C1:38:11:22:33 | addr=00000000-... | bat=85% (2966mV)
```

> **多块同款屏幕如何区分（重要）**：  
> 每块主板出厂都有唯一 MAC（`A4:C1:38:XX:XX:XX`），刷入同一份固件不会覆盖它。如果宿舍/实验室/桌面同时有 **≥ 2 块同款屏幕**，驱动层会在未指定地址时**拒绝推送**以防误刷。务必把你自己那块屏的 `MAC=` 写进 `.env` 的 `ASSISTANT_EINK_ADDRESS`。

### 第 3 步：补齐 `.env` 墨水屏与日历开关

```bash
# 启用后台整点自动推送（每天 09:00–23:00，夜间 00:00–08:59 静默）
ASSISTANT_EINK_ENABLED=true
ASSISTANT_EINK_HOURS=9-23

# 锁定你自己那块屏幕（推荐填完整硬件 MAC，跨电脑不变）
ASSISTANT_EINK_ADDRESS=A4:C1:38:11:22:33

# 屏幕倒置时改为 180
ASSISTANT_EINK_ROTATE=0
ASSISTANT_EINK_FAST=true
ASSISTANT_EINK_MODE=0

# macOS 日历读取与待办同步（非 macOS 可设为 false）
ASSISTANT_CALENDAR_ENABLED=true
ASSISTANT_CALENDAR_NAME=Assistant
```

### 第 4 步：授权 macOS 日历（可选，仅 macOS）

首次运行会自动用系统 `swiftc` 编译本地 EventKit 辅助工具到 `data/bin/ya-calendar`（不进 Git），并弹出 macOS 日历权限请求，点击「允许」：

```bash
uv run your-assistant cal calendars      # 查看可用日历
uv run your-assistant cal today          # 查看今日日程
```

### 第 5 步：本地预览 → 首推上屏 → 启动后台整点自动更新

```bash
# 1) 先干跑生成本地 800x480 三色预览图（不连蓝牙），打开 data/eink_latest.png 确认排版
uv run your-assistant eink --dry-run

# 2) 确认无误后通过 BLE 推送到真机（传输约 4–6 秒，墨水屏全刷约 15–25 秒）
uv run your-assistant eink --push --force

# 3) 启动常驻服务：之后每天 09:00–23:00 整点自动检查变化并推屏
nohup uv run your-assistant serve >> data/serve.log 2>&1 &
```

查看调度日志确认生效：
```bash
tail -n 30 data/serve.log | grep -E "eink|墨水屏"
# 预期看到：已注册墨水屏整点推送任务：hours=9-23（仅内容变化时推屏）
```

---

## 3. 常用命令速查

### 墨水屏命令（`your-assistant eink`）

| 命令 | 作用 |
| --- | --- |
| `uv run your-assistant eink --scan` | 扫描附近所有 7.5 寸墨水屏，打印 MAC / UUID / 实时电量 |
| `uv run your-assistant eink --dry-run` | 仅渲染本地三色预览到 `data/eink_latest.png`，不连蓝牙 |
| `uv run your-assistant eink --push` | 有内容变化才推屏，无变化跳过 |
| `uv run your-assistant eink --push --force` | 忽略哈希缓存，强制推送一次 |
| `uv run your-assistant eink --push --force --address A4:C1:38:AA:BB:CC` | 临时推到另一块指定屏幕（覆盖 `.env`） |
| `uv run your-assistant eink --dry-run --date 2026-12-25 --battery-mv 2950` | 预览指定日期（节日/节气/右下角小画）和指定电压的画面 |

### macOS 日历命令（`your-assistant cal`）

| 命令 | 作用 |
| --- | --- |
| `uv run your-assistant cal calendars` | 列出本机/iCloud 所有日历及可写状态 |
| `uv run your-assistant cal today` | 查看今日日程（可加 `--days 3` 或 `--json`） |
| `uv run your-assistant cal add "组会" --start 14:00 --minutes 60 --location 204` | 写入一条日程到 `Assistant` 日历 |
| `uv run your-assistant cal sync-tasks --dry-run` | 预览今日待办同步到日历的结果（去掉 `--dry-run` 实际幂等写入） |

---

## 4. 画面元素与自动更新机制

- **顶部栏**：东方明珠像素图标 + `上海`、居中实时天气（失败时自动回退最近 6 小时本地缓存 `data/weather_cache.json`）、右侧真机 BLE 电量与电压。
- **左侧栏**：日期与农历（浮世绘红白日出山浪）+ 当月极简月历（自动标出公历/农历节日与二十四节气）。
- **右侧栏**：今日日历日程时间轴 + 今日待办清单 + **16 幅按日期自动轮换的极简角落小画**（梅枝、热茶、孤舟、飞鹤、红日、灯笼、富士、松枝、纸鸢、弯月等）。
- **休眠补发**：后台任务设置 `misfire_grace_time=1800`（30 分钟），若 Mac 在整点短暂合盖休眠、30 分钟内唤醒会自动补推一次。

---

## 5. 常见问题排查

1. **提示「附近同时检测到多块墨水屏」并拒绝推送**
   - 这是防误刷保护。运行 `uv run your-assistant eink --scan`，把你自己那块屏的 `MAC=A4:C1:38:XX:XX:XX` 写进 `.env` 的 `ASSISTANT_EINK_ADDRESS` 即可。
2. **提示「未找到 screen_play 驱动环境」**
   - 检查 `.env` 中 `ASSISTANT_EINK_PYTHON`（指向 `screen_play/.venv/bin/python`）与 `ASSISTANT_EINK_DRIVER_DIR`（指向 `screen_play/host`）是否为本机真实路径。
3. **整点到了但屏幕没刷新**
   - 先看 `tail -n 30 data/serve.log`：若日志显示 `墨水屏整点检查：内容无变化，跳过推送`，说明日期/天气/日程/待办均未变更，属正常省电行为；如需立即手动重刷运行 `uv run your-assistant eink --push --force`。
4. **画面上下颠倒**
   - 在 `.env` 设置 `ASSISTANT_EINK_ROTATE=180` 后重启 `your-assistant serve` 即可。
5. **切换回旧的 `your-assistant serve` 没生效**
   - 修改 `.env` 后需要重启 `your-assistant serve` 进程才能重新加载配置。
