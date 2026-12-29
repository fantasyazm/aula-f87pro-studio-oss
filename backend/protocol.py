"""AULA F87 Pro 双模（有线 258A:010C / 2.4G 3554:FA09）纯函数协议编解码器。

严格遵循安全约束：
- 绝不包含、也不发送任何固件升级 / Bootloader / Flash 擦除类命令。
- 写配置块前必须校验 5A A5 尾部签名，并采用 Read-Modify-Write 策略保护未知偏移字节。
- 写按键层时自动补齐尾部持久化签名 00 00 5A A5（KB.ini CRC=1）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .layout import (
    AMBIENT_SPEED_MAX,
    BRIGHTNESS_MAX,
    EFFECT_BY_HW,
    F87_EFFECTS,
    SLEEP_OPTIONS,
    SPEED_MAX,
)

# USB 硬件标识
WIRED_VID = 0x258A
WIRED_PID = 0x010C
WIRED_USAGE_PAGE = 0xFF00

WIRELESS_VID = 0x3554
WIRELESS_PID = 0xFA09
WIRELESS_USAGE_PAGE = 0xFF02

# ---- 2.4G 无线报文常量 (20 bytes, Report ID 0x13) ----
W_REPORT_ID = 0x13
W_PACKET_LEN = 20
W_CHUNK = 14
W_READ_FLAG = 0x40

W_CMD_KEYMAP = 0x01
W_CMD_LED = 0x04
W_CMD_RESET = 0x06
W_CMD_ONLINE = 0x07
W_CMD_PALETTE = 0x09
W_CMD_STATUS = 0x0A
W_CMD_REALTIME = 0x88       # 纯 RAM 实时灯光帧（无 ACK，不写 Flash）

# ---- 有线 USB Feature Report 常量 (520 bytes, Report ID 0x06) ----
C_REPORT_ID = 0x06
C_REPORT_LEN = 520
C_HEADER_LEN = 8
C_CHUNK = 512
C_READ_FLAG = 0x80

C_CMD_KEYMAP = 0x03
C_CMD_LED = 0x04
C_CMD_REALTIME = 0x08       # 纯 RAM 实时灯光帧（固定头，不写 Flash）
C_CMD_PALETTE = 0x0A
C_CMD_RESET = 0x11

# 有线 0x08 实时帧必须严格使用固定 8 字节头，严禁改动 sub/index/len
WIRED_REALTIME_HEADER = bytes([0x06, 0x08, 0x00, 0x00, 0x01, 0x00, 0x7A, 0x01])

# 发包合法基础命令白名单（绝对禁止任何未验证的 Bootloader / Flash 擦除类命令）
ALLOWED_WIRED_CMDS = frozenset({
    C_CMD_KEYMAP,
    C_CMD_LED,
    C_CMD_REALTIME,
    C_CMD_PALETTE,
    C_CMD_RESET,
})
ALLOWED_WIRELESS_CMDS = frozenset({
    W_CMD_KEYMAP,
    W_CMD_LED,
    W_CMD_RESET,
    W_CMD_ONLINE,
    W_CMD_PALETTE,
    W_CMD_STATUS,
    W_CMD_REALTIME,
})

# 发包完整合法字节码白名单（显式枚举允许的读/写命令字节，拦断不支持读标志的 0x46/0x47/0xC8/0x88/0x91）
ALLOWED_WIRED_OPCODES = frozenset({
    C_CMD_KEYMAP,
    C_CMD_KEYMAP | C_READ_FLAG,   # 0x83
    C_CMD_LED,
    C_CMD_LED | C_READ_FLAG,      # 0x84
    C_CMD_REALTIME,               # 0x08（仅写，严禁 0x88 绕过固定帧头校验）
    C_CMD_PALETTE,
    C_CMD_PALETTE | C_READ_FLAG,  # 0x8A
    C_CMD_RESET,                  # 0x11（仅写，禁止 0x91）
})
ALLOWED_WIRELESS_OPCODES = frozenset({
    W_CMD_KEYMAP,
    W_CMD_KEYMAP | W_READ_FLAG,   # 0x41
    W_CMD_LED,
    W_CMD_LED | W_READ_FLAG,      # 0x44
    W_CMD_RESET,                  # 0x06（仅写，禁止 0x46）
    W_CMD_ONLINE,                 # 0x07（不置 0x40，禁止 0x47）
    W_CMD_PALETTE,
    W_CMD_PALETTE | W_READ_FLAG,  # 0x49
    W_CMD_STATUS,                 # 0x0A
    W_CMD_STATUS | W_READ_FLAG,   # 0x4A
    W_CMD_REALTIME,               # 0x88（仅写，禁止 0xC8）
})

# ---- 载荷与块结构常量 ----
MATRIX_SLOTS = 128          # 写入总槽位（最后 1 槽 127 为 00 00 5A A5 签名）
KEYMAP_BYTES = MATRIX_SLOTS * 4  # 512
LED_MATRIX_COUNT = 126      # 21列 x 6行
LED_BLOCK_LEN = 128
LED_MAGIC = b"\x5a\xa5"
LAYER_SIGNATURE = b"\x00\x00\x5a\xa5"

PALETTE_LEN = 490           # 23 effects * 7 colors * 3 bytes + 7 tail bytes
PALETTE_COUNT = 23
PALETTE_COLORS = 7

# LED 128 字节配置块偏移（均在真机读回校验）
OFF_SPECIAL_FLAG = 9
OFF_EFFECT = 10
OFF_WIN_LOCK = 15
OFF_SIDE_MODE = 18          # 机身侧翼灯模式 (0=关, 1=流光, 2=呼吸, 3=常亮)
OFF_SIDE_COLOR = 19         # 机身侧翼灯颜色槽 (0..7)
OFF_SIDE_BRIGHTNESS = 20    # 机身侧翼灯亮度 (0..4)
OFF_SIDE_SPEED = 21         # 机身侧翼灯速度 (0..2)
OFF_SLEEP = 24              # 单位 30s，0 = 永不休眠
OFF_OS_MODE = 27            # 0=Win, 1=Android, 2=Mac
OFF_AMBIENT_MODE = 28       # 方向键上方 RGB 氛围灯 / 电量灯条模式 (0..4)
OFF_AMBIENT_COLOR = 29      # 氛围灯颜色槽 (0..7)
OFF_AMBIENT_BRIGHTNESS = 30 # 氛围灯亮度 (0..4)
OFF_AMBIENT_SPEED = 31      # 氛围灯速度 (0..2)
OFF_SLOTS = 58              # 0x3A，每个灯效 2 字节: [brightness, (speed<<4)|color]

CUSTOM_EFFECT_HW = 21       # 兼容原厂逐键自定义灯效编号解析


# =========================================================================
# 2.4G 无线报文编解码
# =========================================================================

def wireless_checksum(pkt: bytes | bytearray) -> int:
    return sum(pkt[:19]) & 0xFF


def assert_safe_wired_packet(pkt: bytes | bytearray) -> None:
    """发包前强校验有线 520B Feature Report，防止非法指令或损坏签名刷砖。"""
    if len(pkt) != C_REPORT_LEN:
        raise ValueError(f"有线报文长度非法: 期望 {C_REPORT_LEN}，实际 {len(pkt)}")
    if pkt[0] != C_REPORT_ID:
        raise ValueError(f"有线报文 Report ID 非法: 0x{pkt[0]:02X}")
    if pkt[1] not in ALLOWED_WIRED_OPCODES:
        raise ValueError(f"禁止发送未授权的有线命令: 0x{pkt[1]:02X}")
    if pkt[1] == C_CMD_REALTIME and bytes(pkt[:8]) != WIRED_REALTIME_HEADER:
        raise ValueError("有线实时灯效帧头非法，拒绝发送")
    if pkt[1] == C_CMD_LED and bytes(pkt[8 + LED_BLOCK_LEN - 2 : 8 + LED_BLOCK_LEN]) != LED_MAGIC:
        raise ValueError("有线 LED 配置块缺少 5A A5 安全签名，拒绝发送")


def assert_safe_wireless_packet(pkt: bytes | bytearray) -> None:
    """发包前强校验 2.4G 无线 20B 报文，防止非法指令或校验和错误。"""
    if len(pkt) != W_PACKET_LEN:
        raise ValueError(f"无线报文长度非法: 期望 {W_PACKET_LEN}，实际 {len(pkt)}")
    if pkt[0] != W_REPORT_ID:
        raise ValueError(f"无线报文 Report ID 非法: 0x{pkt[0]:02X}")
    cmd = pkt[1]
    if cmd not in ALLOWED_WIRELESS_OPCODES:
        raise ValueError(f"禁止发送未授权的无线命令: 0x{cmd:02X}")
    if pkt[19] != wireless_checksum(pkt):
        raise ValueError("无线报文校验和错误，拒绝发送")


def wireless_build_packet(cmd: int, total: int, index: int, sub: int, chunk: bytes) -> bytes:
    if isinstance(cmd, bool) or not isinstance(cmd, int) or not (0 <= cmd <= 0xFF):
        raise ValueError(f"无线命令码越界 (0..255): {cmd!r}")
    if isinstance(total, bool) or not isinstance(total, int) or not (1 <= total <= 127):
        raise ValueError(f"无线分片总数越界 (1..127): {total!r}")
    if isinstance(index, bool) or not isinstance(index, int) or not (0 <= index <= 0xFF):
        raise ValueError(f"无线分片索引越界 (0..255): {index!r}")
    if isinstance(sub, bool) or not isinstance(sub, int) or not (0 <= sub <= 0x0F):
        raise ValueError(f"无线子通道越界 (0..15): {sub!r}")
    if len(chunk) > W_CHUNK:
        raise ValueError(f"无线单包载荷不能超过 {W_CHUNK} 字节")
    p = bytearray(W_PACKET_LEN)
    p[0] = W_REPORT_ID
    p[1] = cmd
    p[2] = total
    p[3] = index
    p[4] = (sub << 4) | len(chunk)
    p[5:5 + len(chunk)] = chunk
    p[19] = wireless_checksum(p)
    return bytes(p)


def wireless_read_request(cmd: int, sub: int = 0, use_read_flag: bool = True) -> bytes:
    c = (cmd | W_READ_FLAG) if use_read_flag else cmd
    return wireless_build_packet(c, 1, 0, sub, b"")


def wireless_split_write(cmd: int, sub: int, data: bytes) -> list[bytes]:
    chunks = [data[i:i + W_CHUNK] for i in range(0, len(data), W_CHUNK)] or [b""]
    total = len(chunks)
    return [wireless_build_packet(cmd, total, i, sub, ch) for i, ch in enumerate(chunks)]


@dataclass(frozen=True)
class WirelessReply:
    cmd: int
    error: bool
    total: int
    index: int
    sub: int
    data: bytes


def wireless_parse_packet(raw: bytes | list[int]) -> WirelessReply | None:
    if len(raw) < W_PACKET_LEN or raw[0] != W_REPORT_ID:
        return None
    b = bytes(raw[:W_PACKET_LEN])
    if wireless_checksum(b) != b[19]:
        return None
    payload_len = b[4] & 0x0F
    if payload_len > W_CHUNK:
        return None
    return WirelessReply(
        cmd=b[1] & 0x7F,
        error=bool((b[1] & 0x80) or (b[2] & 0x80)),
        total=b[2] & 0x7F,
        index=b[3],
        sub=(b[4] >> 4) & 0x0F,
        data=b[5:5 + payload_len],
    )


# =========================================================================
# 有线 USB Feature Report 编解码 (520B)
# =========================================================================

def wired_build_packets(cmd: int, sub: int, length: int, data: bytes | None = None) -> list[bytes]:
    total = max(1, (length + C_CHUNK - 1) // C_CHUNK)
    packets: list[bytes] = []
    for i in range(total):
        off = i * C_CHUNK
        size = min(C_CHUNK, max(0, length - off))
        p = bytearray(C_REPORT_LEN)
        p[0] = C_REPORT_ID
        p[1] = cmd & 0xFF
        p[2] = sub & 0xFF
        p[3] = 0
        p[4] = total & 0xFF
        p[5] = i & 0xFF
        p[6] = size & 0xFF
        p[7] = (size >> 8) & 0xFF
        if data is not None and size > 0:
            chunk = data[off:off + size]
            p[C_HEADER_LEN:C_HEADER_LEN + len(chunk)] = chunk
        packets.append(bytes(p))
    return packets


def wired_parse_reply(raw: bytes | list[int], expected_cmd: int, expected_sub: int, length: int) -> bytes | None:
    if len(raw) < C_HEADER_LEN + length:
        return None
    if raw[0] != C_REPORT_ID or raw[1] != (expected_cmd & 0xFF) or raw[2] != (expected_sub & 0xFF):
        return None
    return bytes(raw[C_HEADER_LEN:C_HEADER_LEN + length])


# =========================================================================
# 128 字节 LED & 全局参数块编解码 (Read-Modify-Write)
# =========================================================================

def validate_led_block(raw: bytes) -> bool:
    return len(raw) == LED_BLOCK_LEN and raw[-2:] == LED_MAGIC


def parse_led_block(raw: bytes) -> dict[str, Any]:
    if not validate_led_block(raw):
        raise ValueError("无效的 LED 配置块（缺少 5A A5 签名）")
    hw = raw[OFF_EFFECT]
    # 兼容固件可能返回 32 或 21 作为逐键自定义灯效
    if hw == 32:
        hw = CUSTOM_EFFECT_HW
    meta = EFFECT_BY_HW.get(hw, F87_EFFECTS[0])
    slot_off = OFF_SLOTS + meta.slot * 2
    brightness = min(BRIGHTNESS_MAX, raw[slot_off]) if slot_off + 1 < 126 else 4
    speed = min(SPEED_MAX, (raw[slot_off + 1] >> 4) & 0x0F) if slot_off + 1 < 126 else 2
    color_idx = min(7, raw[slot_off + 1] & 0x0F) if slot_off + 1 < 126 else 0

    sleep_hw = raw[OFF_SLEEP]
    sleep_sec = sleep_hw * 30
    valid_secs = {s["seconds"] for s in SLEEP_OPTIONS}
    if sleep_sec not in valid_secs:
        sleep_sec = min(valid_secs, key=lambda x: abs(x - sleep_sec))

    # 读取每个灯效槽位的保存值，便于前端切换灯效时自动带出上次亮度/速度/色号
    slots: dict[int, dict[str, int]] = {}
    for ef in F87_EFFECTS:
        o = OFF_SLOTS + ef.slot * 2
        if o + 1 < 126:
            slots[ef.hw] = {
                "brightness": min(BRIGHTNESS_MAX, raw[o]),
                "speed": min(SPEED_MAX, (raw[o + 1] >> 4) & 0x0F),
                "color": min(7, raw[o + 1] & 0x0F),
            }

    return {
        "effect_hw": meta.hw,
        "brightness": brightness,
        "speed": speed,
        "color_index": color_idx,
        "rainbow": color_idx == 7,
        "win_lock": bool(raw[OFF_WIN_LOCK]),
        "side_mode": min(3, raw[OFF_SIDE_MODE]),
        "side_color": min(7, raw[OFF_SIDE_COLOR]),
        "side_brightness": min(BRIGHTNESS_MAX, raw[OFF_SIDE_BRIGHTNESS]),
        "side_speed": min(AMBIENT_SPEED_MAX, raw[OFF_SIDE_SPEED]),
        "ambient_mode": min(4, raw[OFF_AMBIENT_MODE]),
        "ambient_color": min(7, raw[OFF_AMBIENT_COLOR]),
        "ambient_brightness": min(BRIGHTNESS_MAX, raw[OFF_AMBIENT_BRIGHTNESS]),
        "ambient_speed": min(AMBIENT_SPEED_MAX, raw[OFF_AMBIENT_SPEED]),
        "os_mode": min(2, raw[OFF_OS_MODE]),
        "sleep_seconds": sleep_sec,
        "slots": slots,
    }


def patch_led_block(
    orig: bytes,
    *,
    effect_hw: int | None = None,
    brightness: int | None = None,
    speed: int | None = None,
    color_index: int | None = None,
    win_lock: bool | None = None,
    side_mode: int | None = None,
    side_color: int | None = None,
    side_brightness: int | None = None,
    side_speed: int | None = None,
    ambient_mode: int | None = None,
    ambient_color: int | None = None,
    ambient_brightness: int | None = None,
    ambient_speed: int | None = None,
    os_mode: int | None = None,
    sleep_seconds: int | None = None,
) -> bytes:
    """严格基于原始 128B 块做最小增量修改，保留所有未知固件字节。"""
    if not validate_led_block(orig):
        raise ValueError("拒绝写入：原始 LED 配置块校验失败")
    b = bytearray(orig)
    cur_hw = effect_hw if effect_hw is not None else b[OFF_EFFECT]
    if cur_hw == 32:
        cur_hw = CUSTOM_EFFECT_HW
    if effect_hw is not None:
        if cur_hw not in EFFECT_BY_HW:
            raise ValueError(f"非法灯效 ID: {effect_hw}")
        b[OFF_SPECIAL_FLAG] = 1 if cur_hw == CUSTOM_EFFECT_HW else 0
        b[OFF_EFFECT] = cur_hw

    meta = EFFECT_BY_HW.get(cur_hw)
    if meta is not None and (brightness is not None or speed is not None or color_index is not None):
        o = OFF_SLOTS + meta.slot * 2
        if o + 1 < 126:
            cur_br = b[o]
            cur_sp = (b[o + 1] >> 4) & 0x0F
            cur_cl = b[o + 1] & 0x0F
            new_br = max(0, min(BRIGHTNESS_MAX, brightness)) if brightness is not None else cur_br
            new_sp = max(0, min(SPEED_MAX, speed)) if speed is not None else cur_sp
            new_cl = max(0, min(7, color_index)) if color_index is not None else cur_cl
            b[o] = new_br
            b[o + 1] = ((new_sp & 0x0F) << 4) | (new_cl & 0x0F)

    if win_lock is not None:
        b[OFF_WIN_LOCK] = 1 if win_lock else 0
    if side_mode is not None:
        b[OFF_SIDE_MODE] = max(0, min(3, int(side_mode)))
    if side_color is not None:
        b[OFF_SIDE_COLOR] = max(0, min(7, int(side_color)))
    if side_brightness is not None:
        b[OFF_SIDE_BRIGHTNESS] = max(0, min(BRIGHTNESS_MAX, int(side_brightness)))
    if side_speed is not None:
        b[OFF_SIDE_SPEED] = max(0, min(AMBIENT_SPEED_MAX, int(side_speed)))
    if ambient_mode is not None:
        b[OFF_AMBIENT_MODE] = max(0, min(4, int(ambient_mode)))
    if ambient_color is not None:
        b[OFF_AMBIENT_COLOR] = max(0, min(7, int(ambient_color)))
    if ambient_brightness is not None:
        b[OFF_AMBIENT_BRIGHTNESS] = max(0, min(BRIGHTNESS_MAX, int(ambient_brightness)))
    if ambient_speed is not None:
        b[OFF_AMBIENT_SPEED] = max(0, min(AMBIENT_SPEED_MAX, int(ambient_speed)))
    if os_mode is not None:
        b[OFF_OS_MODE] = max(0, min(2, int(os_mode)))
    if sleep_seconds is not None:
        sec = max(0, min(1200, int(sleep_seconds)))
        b[OFF_SLEEP] = (sec // 30) & 0xFF

    b[126:128] = LED_MAGIC
    return bytes(b)


# =========================================================================
# 调色板 (490B) & 纯 RAM 实时灯光帧
# =========================================================================

def parse_palette(raw: bytes) -> dict[int, list[str]]:
    if len(raw) < PALETTE_LEN:
        raise ValueError(f"调色板长度异常: {len(raw)}")
    result: dict[int, list[str]] = {}
    for hw in range(PALETTE_COUNT):
        colors: list[str] = []
        base = hw * PALETTE_COLORS * 3
        for c in range(PALETTE_COLORS):
            r, g, b = raw[base + c * 3: base + c * 3 + 3]
            colors.append(f"#{r:02x}{g:02x}{b:02x}")
        result[hw] = colors
    return result


def patch_palette(orig: bytes, hw: int, color_index: int, hex_color: str) -> bytes:
    if len(orig) < PALETTE_LEN:
        raise ValueError("原始调色板长度异常")
    if not (0 <= hw < PALETTE_COUNT and 0 <= color_index < PALETTE_COLORS):
        raise ValueError(f"无效的调色板索引 hw={hw}, color={color_index}")
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"无效颜色值: {hex_color}")
    r, g, bl = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    out = bytearray(orig[:PALETTE_LEN])
    off = hw * PALETTE_COLORS * 3 + color_index * 3
    out[off:off + 3] = bytes([r, g, bl])
    return bytes(out)


def build_wired_realtime_frame(rgb_by_matrix: dict[int, tuple[int, int, int]]) -> bytes:
    """构建有线 0x08 纯 RAM 实时帧（520B Feature Report，不写 Flash）。

    严格使用固定头 06 08 00 00 01 00 7A 01，后跟 126 组交错 [R, G, B]。
    """
    pkt = bytearray(C_REPORT_LEN)
    pkt[:8] = WIRED_REALTIME_HEADER
    for idx, (r, g, b) in rgb_by_matrix.items():
        if 0 <= idx < LED_MATRIX_COUNT:
            off = 8 + idx * 3
            pkt[off] = max(0, min(255, r))
            pkt[off + 1] = max(0, min(255, g))
            pkt[off + 2] = max(0, min(255, b))
    return bytes(pkt)


def build_wireless_realtime_solid(r: int, g: int, b: int) -> bytes:
    """构建 2.4G 无线 0x88 (sub=2) 纯 RAM 整盘实时色帧（20B，无 ACK，不写 Flash）。"""
    payload = bytes([max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))])
    return wireless_build_packet(W_CMD_REALTIME, 1, 0, 2, payload)


# =========================================================================
# 按键层 (Keymap) 512B 含持久化签名
# =========================================================================

def sign_keymap(layer_bytes: bytes) -> bytes:
    """补齐到 512 字节并在第 127 号槽写入 00 00 5A A5 持久化签名。"""
    buf = bytearray(KEYMAP_BYTES)
    copy_len = min(len(layer_bytes), (MATRIX_SLOTS - 1) * 4)
    buf[:copy_len] = layer_bytes[:copy_len]
    buf[(MATRIX_SLOTS - 1) * 4: MATRIX_SLOTS * 4] = LAYER_SIGNATURE
    return bytes(buf)
