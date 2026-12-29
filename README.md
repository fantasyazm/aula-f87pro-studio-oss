# AULA F87 Pro Studio

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](requirements.txt)
[![React](https://img.shields.io/badge/React-19%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)](frontend/package.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

面向 **AULA F87 Pro**（87 键 TKL）机械键盘的轻量级双模开源桌面驱动工作台，基于 **Python + FastAPI + React 19 + TypeScript + WebView2** 构建，支持 **USB-C 有线（520B Feature Report）** 与 **2.4G 无线（20B 分片报文）** 双模自动无缝切换、三灯独立控制、87 键双层改键与多配置档管理，并提供 **`--mock` 无硬件预览模式**，无实体键盘也可 1 条命令完整体验 UI 与协议交互。

---

## 核心工程指标（实测核验）

| 优化维度 | 优化前 / 基线 | 优化后（实测） | 核心实现机制 |
| :--- | :---: | :---: | :--- |
| **纯后台常驻内存** | `287.0 MB` | **`62.4 MB`（`-78.3%`）** | Core/UI 同文件进程分离，后台常驻进程零 WebView2 / .NET CLR 加载 |
| **关窗界面内存释放** | 隐藏窗口残留占用 | **完全归 `0`** | 关闭桌面窗口直接终止独立 UI 子进程，完整归还 WebView2 渲染进程内存 |
| **后台空闲 CPU 占用** | 轮询空转 | **`0.00%`** | `asyncio.Event` 挂起呼吸引擎 + Windows 电源/热插拔事件唤醒，稳态零空转 |
| **`/api/state` 首屏载荷** | `161 KB` | **`1.7 KB`（瘦身 `~95x`）** | 首屏仅返回 128B LED 配置块与连接摘要，双层 87 键映射按需懒加载 |
| **自动化单元测试** | — | **`47 / 47` 全通过** | 覆盖双模编解码、确定性 Fuzz、API 边界与异常隔离、安全白名单闸门、三灯独立控制、`--mock` 隔离与无 `hidapi`/非 Windows 跨平台导入 |

---

## 系统架构

```mermaid
flowchart TB
    subgraph UI["UI 子进程（按需拉起 / 关窗即销毁）"]
        WV["pywebview / WebView2 桌面窗<br/>React 19 + TypeScript + Tailwind CSS"]
    end

    subgraph CORE["Core 常驻进程（62.4 MB · 零 WebView2 开销）"]
        API["FastAPI 本地服务 + WebSocket EventHub"]
        SEC["安全闸门<br/>X-Studio-Token 会话令牌 + Origin 白名单防 CSRF"]
        ENGINE["三灯独立控制 + 1024 项颜色 LUT 20FPS 呼吸引擎<br/>(asyncio.Event 零空转挂起 + Flash 写冷静期互斥)"]
        TRAY["系统托盘 + 电源休眠/热插拔事件监控"]
    end

    subgraph PROTO["协议与硬件安全层 (protocol.py)"]
        GATE["发包前强校验闸门<br/>命令白名单 + 5A A5 尾部签名 + Read-Modify-Write"]
    end

    subgraph TRANSPORT["设备传输层"]
        REAL["F87DeviceManager (真机双模)<br/>USB-C 有线 258A:010C (520B Feature Report)<br/>2.4G 无线 3554:FA09 (20B 分片 + 校验和)"]
        MOCK["MockF87DeviceManager (--mock 无硬件模式)<br/>纯内存模拟 87 键 / 128B LED / 电量与双模状态"]
    end

    WV <-->|"HTTP / WS + X-Studio-Token"| SEC
    SEC --> API
    API <--> ENGINE
    TRAY --> API
    ENGINE --> GATE
    GATE --> REAL
    GATE -.->|"--mock / AULA_MOCK=1"| MOCK
```

---

## 协议与安全防误刷设计

> 完整的 64 字节 HID 缓冲帧结构、双模命令码白名单、校验和/签名规则、Mock/真机状态机图与故障排查表，请参阅 **[协议参考文档（docs/protocol_reference.md）](docs/protocol_reference.md)**。

### 1. 128 字节 LED 与全局参数块（Read-Modify-Write）
- 所有灯光与全局设置均封装于固定 `128 B` 配置块（`LED_BLOCK_LEN = 128`），末尾 `2 B` 必须为固件安全魔数 **`5A A5`**。
- 每次修改严格遵循 **Read-Modify-Write**：先读取设备当前 128B 块并校验 `5A A5`，仅覆盖目标字段偏移（如主灯效 `0x0A`、锁 Win `0x0F`、侧翼灯 `0x12..0x15`、休眠档位 `0x18`、系统模式 `0x1B`、方向键氛围灯 `0x1C..0x1F`、各灯效亮度/速度/色号槽位 `0x3A+`），所有未知保留字节原样写回，杜绝破坏固件出厂校准参数。
- 呼吸模式实时灯光通过纯 RAM 帧发送（有线 `0x08` 固定 8 字节头 520B 帧 / 无线 `0x88` 20B 整盘帧），**不写 Flash**，保护芯片擦写寿命；并在每次写 Flash 后强制进入冷静期（`flash_guard` + `_flash_busy_until`），杜绝实时流与持久化写入并发冲突。

### 2. 三层安全护栏
1. **命令白名单闸门（`protocol.py`）**：`assert_safe_wired_packet` 与 `assert_safe_wireless_packet` 在发包前强制校验 Report ID、报文长度、校验和及合法命令白名单，**彻底屏蔽任何固件升级 / Bootloader / Flash 擦除类指令**，防误刷变砖。
2. **键层持久化与 Fn 键保护**：写入 512B 键层前自动补齐 `00 00 5A A5` 尾部签名，并在代码层禁止覆盖基础层 `Fn` 键（`matrix=59`），防止失去切层能力。
3. **本地跨站请求防劫持（Anti-CSRF）**：每次启动生成高熵一次性 `X-Studio-Token` 注入页面 `<meta name="studio-token">`，所有写接口、配置导出与 WebSocket 握手均强制校验 `X-Studio-Token`（恒定时间比对）与本机同源 `Origin` 白名单（默认仅放行当前服务端口的 `127.0.0.1` / `localhost`，仅在显式配置 `AULA_ALLOW_DEV_ORIGINS=1` 或 `AULA_DEV_ORIGINS` 时放行前端 dev server 来源）。

---

## 快速启动

### 环境准备与依赖分层
- Python `3.10+`
- Node.js `20+`（用于构建前端静态资源）
- **依赖分层**：
  - `requirements-core.txt`：跨平台核心依赖（FastAPI / Uvicorn / Pydantic / WebSockets / Pytest / HTTPX），**零 `hidapi`、零图形环境依赖**，适用于 `--mock` 无硬件预览及 Linux/macOS/CI 单元测试；
  - `requirements.txt`：完整运行依赖（在 `requirements-core.txt` 基础上追加 `hidapi`、`pillow`、`pystray`、`pynput` 与 Windows 端 `pywebview`），用于连接真机与桌面托盘窗口；Linux 下若需安装 `hidapi` 连接实体键盘，请先安装系统库 `libhidapi-dev`。

```bash
# 1. 创建并激活虚拟环境
python -X utf8 -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# 仅体验 --mock 无硬件预览或运行单测（免装 hidapi / 图形库）：
python -X utf8 -m pip install -r requirements-core.txt

# 或安装完整真机 + 桌面端依赖：
python -X utf8 -m pip install -r requirements.txt

# 2. 构建前端生产包
cd frontend
npm ci
npm run build
cd ..
```

### 方式一：无硬件一键预览（`--mock` 模式，推荐体验）
无需连接 AULA F87 Pro 实体键盘，**零 `hidapi` 依赖**、不访问真实 USB/2.4G HID 设备句柄，且完全隔离本地持久化状态：
- **零注册表写入**：`GET/POST /api/autostart` 仅读写内存态布尔标记（初始 `False`），绝不读取或修改 Windows `HKCU\...\Run`；
- **零工作区污染**：`.session_token` 与 `profiles.json` 自动存放于 `tempfile.TemporaryDirectory()`，进程退出自动清理，绝不写入仓库默认 `data/` 目录；
- **跨平台无头兼容**：非 Windows 或无 `$DISPLAY` 环境下安全降级电源监听与全局按键钩子。

```bash
# 无头 API + Web 页面模式（在浏览器访问 http://127.0.0.1:18421）
python -X utf8 app.py --mock --headless --port 18421

# 或带桌面窗口预览（Windows）
python -X utf8 app.py --mock --port 18421
```

也支持通过环境变量调整预览与开发行为：
- `AULA_MOCK=1`：等同于 `--mock`
- `--mock-mode wireless|wired`：模拟 2.4G 无线（默认）或 USB-C 有线连接
- `--mock-battery 86`：指定无线模式初始模拟电量（`0-100`）
- `AULA_ALLOW_DEV_ORIGINS=1` / `AULA_DEV_ORIGINS`：本地前后端分离开发时，显式放行前端 Vite dev server 来源（如 `http://127.0.0.1:5173`）

### 方式二：连接真实 AULA F87 Pro 键盘
确保已关闭原厂驱动（避免独占 HID 接口），随后运行：

```bash
# 启动桌面工作台 + 系统托盘（默认监听 127.0.0.1:18787）
python -X utf8 app.py

# 仅后台托盘常驻启动
python -X utf8 app.py --minimized
```

---

## 运行测试与构建

```bash
# 运行全部后端协议、安全闸门与 --mock 模式单元测试
python -X utf8 -m pytest -v

# 验证前端 TypeScript 类型检查与 Vite 构建
cd frontend && npm ci && npm run build
```

---

## 目录结构

```text
aula-f87pro-studio-oss/
├── app.py                     # Core/UI 进程分离入口（支持 --mock / --headless / --port）
├── launch.vbs                 # Windows 无控制台静默启动脚本
├── requirements-core.txt      # 跨平台核心与 --mock / CI 测试依赖（零 hidapi）
├── requirements.txt           # 完整真机与桌面端依赖清单
├── LICENSE                    # MIT License
├── .github/workflows/ci.yml   # GitHub Actions（Ubuntu + Windows 双平台矩阵测试与构建）
├── docs/
│   └── protocol_reference.md  # 64B/520B HID 帧结构、命令码表、状态机与故障排查文档
├── backend/
│   ├── errors.py              # 无第三方依赖通用设备异常定义（DeviceError）
│   ├── protocol.py            # 双模报文编解码与命令白名单 / 5A A5 安全闸门
│   ├── hid_transport.py       # 真机双模 HID 传输层（延迟导入 hidapi + 冷静期护栏）
│   ├── mock_device.py         # --mock 无硬件内存设备模拟器
│   ├── server.py              # FastAPI 服务、1024 项颜色 LUT 呼吸引擎与 Token 鉴权
│   ├── layout.py              # 87 键 TKL 物理几何坐标与灯效元数据
│   ├── keycodes.py            # USB HID / 多媒体 / 鼠标 / 组合键 4B 槽位编解码
│   ├── profiles.py            # 原子写盘 + 自动备份恢复的多配置档存储
│   ├── tray.py                # 系统托盘与零锁内存快照菜单
│   ├── power_monitor.py       # Windows 电源休眠 / 锁屏 / USB 热插拔监控（跨平台空实现）
│   ├── key_listener.py        # 延迟导入 pynput 的按键实时监听（无头环境优雅降级）
│   └── autostart.py           # Windows 开机自启配置（跨平台条件导入）
├── frontend/                  # React 19 + TypeScript + Tailwind CSS 4 工作台
└── tests/
    ├── test_protocol.py       # 协议编解码、安全闸门、双模重连与行为单测（23 项）
    ├── test_mock_mode.py      # --mock 隔离、注册表保护、Origin 与跨平台单测（8 项）
    ├── test_protocol_fuzz.py  # 确定性种子协议 Fuzz、坏校验和、截断帧与并发序列化单测（12 项）
    └── test_api_edge_cases.py # Mock 模式 FastAPI 422 边界、越界参数、幂等性与异常隔离单测（4 项）
```

---

## 作者与许可

- Author: **Fantasy** (`fantasyazm@outlook.com`)
- License: [MIT License](LICENSE)
