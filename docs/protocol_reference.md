# AULA F87 Pro 双模 HID 协议参考与状态机

本文档基于 `backend/protocol.py`、`backend/hid_transport.py`、`backend/mock_device.py`、`backend/keycodes.py`、`backend/layout.py` 与 `backend/server.py` 源码整理，完整说明 AULA F87 Pro（87 键 TKL）在 **2.4G 无线** 与 **USB-C 有线** 双模下的 HID 帧结构、命令码白名单、校验和与签名规则、Mock/真机切换状态机及常见故障排查方式。

---

## 1. 硬件 USB 标识与端点选择

| 传输模式 | VID | PID | Usage Page | 传输方式 | 端点探测规则 |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **USB-C 有线** | `0x258A` | `0x010C` | `0xFF00` | 520B HID Feature Report (`send_feature_report` / `get_feature_report`) | 优先选择路径含 `Col06` 的端点，并通过只读 `0x84`（LED 块）探针验证回包长度为 128B 且末尾含 `5A A5` |
| **2.4G 无线** | `0x3554` | `0xFA09` | `0xFF02` | 64B HID Interrupt 读写缓冲（有效协议帧 20B，非阻塞 `read(64)`） | 打开端点后调用 `set_nonblocking(1)`，经 `W_CMD_ONLINE (0x07)` 探测键盘唤醒在线状态 |

> 当双模端点同时存在（例如插着 2.4G 接收器同时插入 Type-C 线）时，`F87DeviceManager.ensure_connected()` 会先试探有线端点握手；仅当有线 `0x84` 探针返回合法 `5A A5` LED 块时才切换至有线并关闭旧无线句柄。若线缆仅用于充电或拨片仍在无线档，则保留原无线句柄，切换零空窗。

---

## 2. 64 字节 HID 帧结构与双模载荷映射

USB Full-Speed HID 端点以 **64 字节**为基本传输单位。AULA F87 Pro 的双模协议均围绕 64 字节传输缓冲与 64 字节对齐配置块组织：

- **2.4G 无线通道**：底层以 64 字节 Interrupt 缓冲区读写（`dev.read(64)`），其中 **前 20 字节 (`0x00..0x13`)** 为有效协议帧，**后 44 字节 (`0x14..0x3F`)** 为零填充/未用区；大数据块（如 128B LED 块、490B 调色板、512B 按键层）按每片 `14B` 拆包顺序传输。
- **USB-C 有线通道**：底层通过单次 520 字节 Feature Report 传输，由 **8 字节固定包头 (`0x00..0x07`) + 512 字节数据载荷 (`0x08..0x207`，恰好为 `8 × 64B`)** 组成；128B LED 块占 `2 × 64B`，512B 按键层占 `8 × 64B`。

### 2.1 2.4G 无线 64 字节 HID 缓冲布局（20B 协议帧 + 44B 填充）

| 字节偏移 | 长度 | 字段名 | 常量 / 取值范围 | 说明 |
| :---: | :---: | :--- | :--- | :--- |
| `0x00` | `1 B` | `report_id` | `0x13` (`W_REPORT_ID`) | 固定 Report ID，非 `0x13` 直接丢弃 |
| `0x01` | `1 B` | `cmd` | 白名单命令码（或 `cmd \| 0x40`） | 发送读请求时置 `bit6` (`W_READ_FLAG = 0x40`)；回包中 `bit7=1` 表示错误标志，解析命令号取 `b[1] & 0x7F` |
| `0x02` | `1 B` | `total` | `1..127` | 分片总包数（`b[2] & 0x7F`）；回包 `bit7=1` 同样视为错误标志 |
| `0x03` | `1 B` | `index` | `0..total-1` | 当前分片序号，从 `0` 开始连续递增 |
| `0x04` | `1 B` | `sub_len` | `(sub << 4) \| len` | 高 4 位为子通道 `sub (0..15)`（如键层 `0`/`1`、实时整盘色 `2`）；低 4 位为有效载荷字节数 `len (0..14)` |
| `0x05..0x12` | `14 B` | `payload` | `W_CHUNK = 14` | 当前分片载荷，有效长度为 `len`，不足 14 字节右侧补 `0x00` |
| `0x13` | `1 B` | `checksum` | `sum(pkt[0:19]) & 0xFF` | 前 19 字节无符号 8 位累加和 |
| `0x14..0x3F` | `44 B` | `padding` | `0x00`（读缓冲尾部） | 64B HID 读缓冲剩余字节；发送仅写前 20B，接收解析仅截取 `raw[:20]` 并忽略尾部填充 |

### 2.2 USB-C 有线 520 字节 Feature Report 布局（8B 头 + 8 × 64B 载荷）

| 字节偏移 | 长度 | 字段名 | 常量 / 取值范围 | 说明 |
| :---: | :---: | :--- | :--- | :--- |
| `0x00` | `1 B` | `report_id` | `0x06` (`C_REPORT_ID`) | 固定 Feature Report ID |
| `0x01` | `1 B` | `cmd` | 白名单命令码（读时 `cmd \| 0x80`） | `C_READ_FLAG = 0x80`；写操作发原命令码，读操作置 `bit7` |
| `0x02` | `1 B` | `sub` | `0x00..0xFF` | 子通道（如按键层 `0`=基础层、`1`=FN1 层；LED/调色板为 `0`） |
| `0x03` | `1 B` | `reserved` | `0x00` | 保留字节，固定为 `0` |
| `0x04` | `1 B` | `total` | `max(1, ceil(length / 512))` | 总包数（LED/Keymap/Palette 均为 `1`） |
| `0x05` | `1 B` | `index` | `0..total-1` | 当前包索引 |
| `0x06..0x07` | `2 B` | `size_le` | `uint16_le` (`0..512`) | 本包有效数据字节数（小端序） |
| `0x08..0x207` | `512 B` | `payload` | `8 × 64B` 对齐载荷 | 有效数据区，不足 512 字节补 `0x00` |

> **有线纯 RAM 实时帧 (`C_CMD_REALTIME = 0x08`) 特例**：
> 必须严格使用固定 8 字节头 `06 08 00 00 01 00 7A 01`（`0x017A = 378 = 126 × 3` 字节），随后 `byte[8..385]` 依次存放 `LED_MATRIX_COUNT = 126` 个矩阵位置的交错 `[R, G, B]`（每通道 `0..255`），`byte[386..519]` 补 `0x00`。该帧仅刷新芯片 RAM，**不写 Flash**。

### 2.3 核心业务块偏移定义

#### A. 128 字节 LED 与全局参数块（`LED_BLOCK_LEN = 128 = 2 × 64B`）

每次更新严格遵循 **Read-Modify-Write**（`patch_led_block`）：先读取并校验 `5A A5`，仅修改以下已验证偏移，其余未知固件校准字节原样写回：

| 偏移 (Hex / Dec) | 长度 | 常量名 | 合法值域 | 含义说明 |
| :---: | :---: | :--- | :--- | :--- |
| `0x09` / `9` | `1 B` | `OFF_SPECIAL_FLAG` | `0` 或 `1` | 逐键自定义灯效 (`effect_hw == 21`) 置 `1`，其余灯效置 `0` |
| `0x0A` / `10` | `1 B` | `OFF_EFFECT` | `EFFECT_BY_HW` (`0..18, 21`) | 主背光硬件灯效 ID（兼容固件读回 `32` 自动归一化为 `21`；`0`=关、`1`=常亮、`2`=呼吸） |
| `0x0F` / `15` | `1 B` | `OFF_WIN_LOCK` | `0` / `1` | 锁 Win 键开关 |
| `0x12` / `18` | `1 B` | `OFF_SIDE_MODE` | `0..3` | 机身侧翼灯模式（`0`=关、`1`=流光、`2`=呼吸、`3`=常亮） |
| `0x13` / `19` | `1 B` | `OFF_SIDE_COLOR` | `0..7` | 机身侧翼灯颜色槽 |
| `0x14` / `20` | `1 B` | `OFF_SIDE_BRIGHTNESS` | `0..4` | 机身侧翼灯亮度（5 档） |
| `0x15` / `21` | `1 B` | `OFF_SIDE_SPEED` | `0..2` | 机身侧翼灯速度（3 档） |
| `0x18` / `24` | `1 B` | `OFF_SLEEP` | `0, 2, 3, 4, 6, 8, 10, 20, 30, 40` | 自动休眠时间（单位 `30s`，`0`=永不休眠，最大 `40`=20 分钟）。API 层 `/api/lighting` 强校验秒数属于 `SLEEP_OPTIONS` 枚举档位；底层 `patch_led_block()` 先钳位至 `[0, 1200]` 再按 `sec // 30` 写入，`parse_led_block()` 回读 `raw[24] * 30` 若不在枚举集合内则吸附至最近合法档位 |
| `0x1B` / `27` | `1 B` | `OFF_OS_MODE` | `0..2` | 键盘系统模式（`0`=Windows、`1`=Android、`2`=macOS） |
| `0x1C` / `28` | `1 B` | `OFF_AMBIENT_MODE` | `0..4` | 方向键上方 RGB 氛围灯 / 电量灯条模式（`0`=关、`3`=常亮） |
| `0x1D` / `29` | `1 B` | `OFF_AMBIENT_COLOR` | `0..7` | 氛围灯颜色槽（电量联动：`<30%` 槽 `4`、`30–80%` 槽 `1`、`>80%`/有线默认 槽 `6`） |
| `0x1E` / `30` | `1 B` | `OFF_AMBIENT_BRIGHTNESS` | `0..4` | 氛围灯亮度（5 档） |
| `0x1F` / `31` | `1 B` | `OFF_AMBIENT_SPEED` | `0..2` | 氛围灯速度（3 档） |
| `0x3A..0x61` / `58..97` | `40 B` | `OFF_SLOTS` | `20 × 2B` | 各灯效独立参数槽（偏移 `58 + slot * 2`）：`byte0 = brightness (0..4)`，`byte1 = (speed << 4) \| color`，其中主背光 `speed` 值域 `0..4`（5 档，`SPEED_MAX=4`）、`color` 值域 `0..7`（`7` 表示多彩模式）；`effect_hw` 到 `slot` 为非线性映射：`1..18 -> 0..17`、`21 (custom) -> 18`、`0 (off) -> 19` |
| `0x7E..0x7F` / `126..127` | `2 B` | `LED_MAGIC` | 固定 `5A A5` | 固件安全尾签名，缺失则拒绝解析与写入 |

#### B. 512 字节按键层（`KEYMAP_BYTES = 512 = 8 × 64B`）与 4 字节键槽编码

每层包含 `MATRIX_SLOTS = 128` 个 4 字节槽位：槽位 `0..126` 存放按键映射（其中 87 个有效矩阵索引定义于 `backend/layout.py` 的 `KEY_BY_MATRIX`，基础层 `matrix = 59` 受保护禁止覆写 `Fn`），最后 1 槽（槽位 `127`，偏移 `508..511`）由 `sign_keymap()` 强制写入持久化签名 **`00 00 5A A5`**。

| 槽位类型 (`kind`) | `b0` | `b1` | `b2` | `b3` | 说明 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `none`（禁用） | `0x00` | `0x00` | `0x00` | `0x00` | 空槽 / 禁用按键 |
| `key`（普通/组合键） | `0x00` | `mods` | `0x00` | `usage` | `mods` 为 8 位修饰键掩码（`LCtrl=0x01 .. RWin=0x80`），单修饰键（`0xE0..0xE7`）自动转为 `mods` 且 `usage=0` |
| `mouse`（鼠标键） | `0x01` | `0x00` | `0x00` | `button` | 左键 `0x01` / 右键 `0x02` / 中键 `0x04` / 后退 `0x08` / 前进 `0x10` |
| `consumer`（多媒体） | `0x02` | `0x00` | `usage >> 8` | `usage & 0xFF` | USB HID Usage Page `0x0C` 16 位大端码（如播放/暂停 `0x00CD`） |
| `macro`（宏引用，支持编解码） | `0x03` | `mode` | `count` | `macro_index` | `mode`: `1`=once, `2`=hold, `4`=toggle；`count`: `1..255`；`macro_index`: `0..31`（可由 `encode_slot` 编码写入并由 `decode_slot` 解码） |
| `special`（固件特殊键） | `0x07` / `0x08` | 参数 | 参数 | 参数 | 锁 Win、蓝牙通道、系统模式、灯效快捷键等内置动作（通过 `raw` 4 字节数组编解码） |
| `raw`（原始 4 字节透传） | `b0` | `b1` | `b2` | `b3` | 未归类固件 4 字节槽位解码为 `kind="raw"`，支持通过 `{"kind": "raw", "raw": [b0, b1, b2, b3]}` 原样编码写入（每字节严格校验 `0..255` 整数且拒绝布尔值） |
| `fn`（Fn 切层键） | `0x0D` | `0x00` | `0x00` | `0x00` | 基础层 `matrix=59` 强保护键 |

#### C. 490 字节调色板（`PALETTE_LEN = 490`）

包含 `PALETTE_COUNT = 23` 组灯效 × `PALETTE_COLORS = 7` 个颜色槽 × `3 B (R, G, B)` + `7 B` 尾部保留字节（`23 × 7 × 3 + 7 = 490 B`）。
- 无线写入：`W_CMD_PALETTE (0x09)` 直接拆为 `ceil(490 / 14) = 35` 个 20B 分片发送。
- 有线写入：`C_CMD_PALETTE (0x0A)` 填充至 512B 页，并在偏移 `506..507` 写入 `5A A5` 魔数后一次性发包。

---

## 3. 命令码白名单与禁用命令表

### 3.1 2.4G 无线命令白名单（`ALLOWED_WIRELESS_CMDS`）

| 命令码 | 常量名 | 读请求码 | 子通道 `sub` | 载荷长度 | 写 Flash / ACK | 说明 |
| :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `0x01` | `W_CMD_KEYMAP` | `0x41` | `0` (L0) / `1` (L1) | `512 B`（37 片） | 是 / 逐片 ACK | 读写双层 87 键映射（含 `00 00 5A A5` 签名） |
| `0x04` | `W_CMD_LED` | `0x44` | `0` | `128 B`（10 片） | 是 / 逐片 ACK | 读写 128B LED 与全局参数块（含 `5A A5` 签名） |
| `0x06` | `W_CMD_RESET` | — | `0` | `1 B` (`0x00`) | 是 / 无 ACK | 恢复出厂设置 |
| `0x07` | `W_CMD_ONLINE` | `0x07`（不置 `0x40`） | `0` | `0 B` | 否 / 单包回包 | 探测 2.4G 键盘在线/休眠状态（`data[0] == 1` 在线） |
| `0x09` | `W_CMD_PALETTE` | `0x49` | `0` | `490 B`（35 片） | 是 / 逐片 ACK | 读写 23×7 硬件调色板 |
| `0x0A` | `W_CMD_STATUS` | `0x4A` | `0` | `0 B` | 否 / 单包回包 | 读取无线实时电量（`data[0]` 范围 `0..100`） |
| `0x88` | `W_CMD_REALTIME` | — | `2` | `3 B` (`R,G,B`) | **否（纯 RAM）** / 无 ACK | 20 FPS 整盘纯 RAM 实时单色呼吸帧 |

### 3.2 USB-C 有线命令白名单（`ALLOWED_WIRED_CMDS`）

| 命令码 | 常量名 | 读请求码 | 子通道 `sub` | 载荷长度 | 写 Flash | 说明 |
| :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `0x03` | `C_CMD_KEYMAP` | `0x83` | `0` (L0) / `1` (L1) | `512 B` | 是 | 读写双层 87 键映射（含 `00 00 5A A5` 签名） |
| `0x04` | `C_CMD_LED` | `0x84` | `0` | `128 B` | 是 | 读写 128B LED 与全局参数块（含 `5A A5` 签名） |
| `0x08` | `C_CMD_REALTIME` | — | 固定 `0x00` | `378 B` (`126×3`) | **否（纯 RAM）** | 固定 8B 头 `06 08 00 00 01 00 7A 01` 逐键实时帧 |
| `0x0A` | `C_CMD_PALETTE` | `0x8A` | `0` | `512 B`（前 490B + `506..507` 魔数 `5A A5`） | 是 | 读写硬件调色板 |
| `0x11` | `C_CMD_RESET` | — | `0` | `1 B` (`0x00`) | 是 | 恢复出厂设置 |

### 3.3 安全闸门显式拦截的高危 / 非白名单命令

发包安全闸门采用**完整字节码白名单**校验（不再做宽松位掩码折叠）：
- 无线允许发包完整字节集合 `ALLOWED_WIRELESS_OPCODES = {0x01, 0x41, 0x04, 0x44, 0x06, 0x07, 0x09, 0x49, 0x0A, 0x4A, 0x88}`；不支持 `0x40` 读标志的 `0x46` (`0x06|0x40`)、`0x47` (`0x07|0x40`)、`0xC8` (`0x88|0x40`) 均显式拦截；
- 有线允许发包完整字节集合 `ALLOWED_WIRED_OPCODES = {0x03, 0x83, 0x04, 0x84, 0x08, 0x0A, 0x8A, 0x11}`；不支持 `0x80` 读标志的 `0x88` (`0x08|0x80`) 与 `0x91` (`0x11|0x80`) 均显式拦截（同时杜绝 `0x88` 绕过有线实时帧固定头校验）。

所有未列入 `ALLOWED_WIRED_OPCODES` / `ALLOWED_WIRELESS_OPCODES` 的命令码（包括但不限于原厂已移除的宏/自定义写命令有线 `0x05`/`0x06`、无线 `0x02`/`0x03`，上述 5 个未定义读 opcode，以及任何固件升级、Bootloader 跳转、Flash 整片擦除类命令）在发包前均会被 `assert_safe_wired_packet()` / `assert_safe_wireless_packet()` 抛出 `ValueError` 直接拦截。

---

## 4. 校验和、发包前安全闸门与 Flash 冷静期规则

### 4.1 2.4G 无线校验和与帧闸门规则

```text
checksum = (pkt[0] + pkt[1] + ... + pkt[18]) mod 256
pkt[19]  = checksum & 0xFF
```

- 组包校验：`wireless_build_packet()` 强校验 `cmd ∈ [0, 255]`、`total ∈ [1, 127]`、`index ∈ [0, 255]`、`sub ∈ [0, 15]`、`len(chunk) ≤ 14`（并拒绝布尔值），防止越界静默截断。
- 发包前：`assert_safe_wireless_packet(pkt)` 校验 `len(pkt) == 20`、`pkt[0] == 0x13`、`pkt[1] in ALLOWED_WIRELESS_OPCODES`（拦截未定义读命令 `0x46`/`0x47`/`0xC8` 等），且 `pkt[19] == sum(pkt[:19]) & 0xFF`。
- 收包后：`wireless_parse_packet(raw)` 校验 `len(raw) >= 20`、`raw[0] == 0x13`、`sum(raw[:19]) & 0xFF == raw[19]` 且 `(raw[4] & 0x0F) <= 14`，任一项不符立即返回 `None` 丢弃损坏帧。

### 4.2 USB-C 有线发包闸门与回包解析规则

`assert_safe_wired_packet(pkt)` 在调用 `send_feature_report()` 前强制校验 5 项不变量：
1. 报文长度严格等于 `520` 字节；
2. `pkt[0] == 0x06`；
3. `pkt[1] in ALLOWED_WIRED_OPCODES`（显式拒绝 `0x88`、`0x91` 等未定义读命令）；
4. 若 `pkt[1] == 0x08`（实时帧），前 8 字节必须严格等于 `06 08 00 00 01 00 7A 01`；
5. 若 `pkt[1] == 0x04`（LED 块写入），`pkt[134:136]`（即载荷末尾 2 字节）必须严格等于 `5A A5`。

> **回包解析说明**：`wired_parse_reply(raw, expected_cmd, expected_sub, length)` 校验 `len(raw) >= 8 + length` 且 `raw[0] == 0x06`、`raw[1] == expected_cmd`、`raw[2] == expected_sub` 后截取 `raw[8 : 8 + length]`；为兼容真机固件回包头零填充差异，该方法**不校验**回包的 `total` (`raw[4]`)、`index` (`raw[5]`) 与 `size_le` (`raw[6:8]`) 字段。

### 4.3 Flash 写互斥与冷静期护栏

为避免 20 FPS 纯 RAM 实时呼吸帧与持久化 Flash 写入（LED / Keymap / Palette / Reset）在固件 MCU 内并发冲突：
- **应用层串行闸门 (`flash_guard`)**：`backend/server.py` 所有写 Flash 与读键层接口必须持有 `flash_lock`，置 `stream_paused = True` 并等待 `60ms` 让在途实时帧排空。
- **传输层冷静期 (`_flash_busy_until`) 与写后等待**：
  - 有线刚建立连接或拔插重连：立即挂起 **`3.0s`** 冷静期（避免上电初始化期间 `0x08` 抢跑）；
  - 写入 LED 块（`_write_led_block`）：写前预置 **`1.2s`**；写后无线执行 `sleep(0.08)` + 追加 **`0.22s`** 冷静期，有线执行 `sleep(0.35)` + 追加 **`0.65s`** 冷静期；
  - 写入调色板（`ensure_palette_color`）与按键层（`set_keymap_entries`）：写前预置 **`1.2s`**；写后无线执行 `sleep(0.25)`、有线执行 `sleep(0.35)`，双模随后统一追加 **`0.65s`** 冷静期；
  - 恢复出厂设置（`factory_reset`）：写前预置 **`1.8s`**，写后等待 `sleep(1.2)` 再刷新状态；
  - 实时帧连续失败 3 次触发 **`2.0s`** 退避（若为底层异常则主动关闭失效句柄并标记离线，等待热插拔重连）。

---

## 5. Mock / 真实设备切换与双模传输状态机

### 5.1 启动模式选择（Mock 隔离 vs 真机双模）

```mermaid
flowchart TD
    Start["启动 app.py"] --> CheckMock{"是否启用 --mock 或 AULA_MOCK=1 ?"}
    CheckMock -- "是（无硬件预览 / CI）" --> MockDir["创建临时目录 TemporaryDirectory<br/>存放 .session_token 与 profiles.json"]
    MockDir --> MockMgr["实例化 MockF87DeviceManager<br/>零 hidapi / 零注册表 / 纯内存 87 键"]
    MockMgr --> ServerReady["FastAPI + EventHub + 20FPS 呼吸引擎就绪"]

    CheckMock -- "否（真机模式）" --> RealDir["使用本地 data/ 目录<br/>持久化 profiles.json 与 .session_token"]
    RealDir --> RealMgr["实例化 F87DeviceManager<br/>延迟加载 hidapi (_LazyHidModule)"]
    RealMgr --> ProbeHid{"首次访问 HID 时<br/>import hid 是否成功 ?"}
    ProbeHid -- "失败" --> ErrNoHid["抛出 DeviceError<br/>提示安装 hidapi 或改用 --mock"]
    ProbeHid -- "成功" --> ServerReady
```

### 5.2 真机双模连接、热插拔与睡眠恢复状态机

```mermaid
stateDiagram-v2
    [*] --> Disconnected
    Disconnected --> WiredProbing: 检测到 258A:010C (优先 Col06)
    Disconnected --> WirelessSleep: 仅检测到 3554:FA09 且 0x07 返回离线
    Disconnected --> WirelessOnline: 仅检测到 3554:FA09 且 0x07 返回在线

    WiredProbing --> WiredCooldown: 0x84 探针返回合法 5A A5 块\n关闭旧句柄 + connect_seq++ + 3.0s 冷静期
    WiredProbing --> WirelessOnline: 有线仅充电无响应且已有无线句柄
    WiredProbing --> Disconnected: 无可用候选端点

    WirelessSleep --> WirelessOnline: 按键唤醒 / 0x07 返回在线
    WirelessSleep --> WiredProbing: 插入有线数据线触发重扫

    WirelessOnline --> WiredProbing: 检测到有线接口到达 (WM_DEVICECHANGE)
    WirelessOnline --> WirelessSleep: 0x07 探测进入休眠
    WirelessOnline --> FlashWriting: 执行 LED/Keymap/Palette/Reset 写入
    WirelessOnline --> SystemInactive: 睡眠 / 息屏 / 锁屏

    WiredCooldown --> WiredOnline: 3.0s 冷静期结束且完成底态写入
    WiredOnline --> FlashWriting: 执行 LED/Keymap/Palette/Reset 写入
    WiredOnline --> SystemInactive: 睡眠 / 息屏 / 锁屏
    WiredOnline --> Disconnected: 拔线 / OSError / 连续 3 次实时帧异常

    FlashWriting --> WiredOnline: 有线写入完成 + sleep(0.35) + 0.65s 冷静期
    FlashWriting --> WirelessOnline: 无线完成 (LED: 0.08s+0.22s / Keymap·Palette: 0.25s+0.65s)
    FlashWriting --> Disconnected: 底层 OSError 关闭失效句柄

    SystemInactive --> SystemInactive: 保持全灭 (effect_hw=0)\n睡眠期重连禁止亮灯
    SystemInactive --> WiredOnline: 亮屏解锁恢复睡前快照 (有线)
    SystemInactive --> WirelessOnline: 亮屏解锁恢复睡前快照 (无线)
```

---

## 6. 常见设备故障排查表

| 现象 / 错误提示 | 常见原因 | 排查与解决方法 |
| :--- | :--- | :--- |
| `无法打开或握手 HID 接口（请确认已关闭 OemDrv / Aula Hub）` | 原厂驱动或其它 HID 工具独占打开了 `258A:010C` / `3554:FA09` 接口 | 彻底退出任务栏中的原厂驱动进程（如 OemDrv / Aula Hub），重新点击界面右上角刷新或重新插拔 |
| `未安装 hidapi 依赖，无法访问真实 HID 设备` | 仅安装了 `requirements-core.txt` 或 Linux 缺少 `libhidapi-dev` | 无硬件体验请追加 `--mock`；连真机请安装 `requirements.txt`（Linux 需先装系统包 `libhidapi-dev` 并配置 udev 权限） |
| 插上 Type-C 线但仍显示 `2.4G 无线` | 键盘物理开关仍拨在 2.4G 档（仅充电），或线缆为纯充电线无数据通路 | 将键盘模式开关拨至有线档位，或更换支持数据传输的 USB-C 数据线；`Col06` 探针通过后会自动无缝切换 |
| 状态显示 `2.4G 已休眠，请按任意键唤醒` | 2.4G 无线超过休眠时长进入省电状态，接收器 `0x07` 回包 `data[0] != 1` | 轻按键盘任意键唤醒；可在「设备与配置档」页调整休眠档位（最大 20 分钟或永不休眠） |
| `2.4G 读取超时` / `2.4G 写入无确认` | 2.4G 信号干扰、离接收器过远，或按键层大块传输期间休眠 | 靠近接收器并按键保持唤醒后重试；如频繁丢包，优先切 USB-C 有线完成大块改键或恢复出厂 |
| `读取到的 LED 配置块校验失败（缺少 5A A5）` | 选中了非特征报告接口、通信中途拔线，或固件暂未就绪 | 检查端点是否为有线 `Col06`（`0xFF00`）；等待上电 3 秒后重新探测，代码层会自动拒绝写入未签名的配置块以防误刷 |
| `禁止在基础层覆盖 Fn 键` / `非法按键矩阵索引` | 尝试修改基础层 `matrix=59` (`Fn`) 或提交了不在 87 键白名单内的矩阵号 | `Fn` 键仅允许在代码白名单保护下保持 `kind="fn"`；请改键到其他按键或切换到 `FN1 (layer=1)` 层编辑 |
| HTTP 写接口返回 `403 未授权的本地请求` 或 WS 关闭码 `1008` | 请求缺少有效 `X-Studio-Token`，或浏览器 `Origin` 不在同源白名单内 | 经由后端渲染页面自动注入的 `<meta name="studio-token">` 访问；本地联调 Vite dev server 时需显式设置 `AULA_ALLOW_DEV_ORIGINS=1` 或 `AULA_DEV_ORIGINS` |
| Linux 无头环境提示 `跳过全局按键监听启动` | 无 `$DISPLAY` / `$WAYLAND_DISPLAY` 或未安装 `pynput` | 属预期跨平台降级行为，仅影响网页实时按键高亮，不影响 HTTP/WS 灯光、改键与 `--mock` 功能 |
| 写配置或拔插有线后约 1–3 秒内呼吸灯未立即变化 | 命中防冲突 Flash 冷静期（上电 `3.0s` / 写后 `0.65s`） | 属硬件保护机制，冷静期结束后呼吸引擎自动恢复 20 FPS 纯 RAM 推流 |
