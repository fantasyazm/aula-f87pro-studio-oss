"""USB HID 键码、修饰键、多媒体 Consumer 键码、鼠标动作与 AULA F87 Pro 4字节键槽编解码。"""

from __future__ import annotations

from typing import Any

# 标准 USB HID Usage Page 0x07 键盘键码表
HID_KEY_NAMES: dict[int, str] = {
    0x00: "None",
    0x04: "A", 0x05: "B", 0x06: "C", 0x07: "D", 0x08: "E", 0x09: "F",
    0x0A: "G", 0x0B: "H", 0x0C: "I", 0x0D: "J", 0x0E: "K", 0x0F: "L",
    0x10: "M", 0x11: "N", 0x12: "O", 0x13: "P", 0x14: "Q", 0x15: "R",
    0x16: "S", 0x17: "T", 0x18: "U", 0x19: "V", 0x1A: "W", 0x1B: "X",
    0x1C: "Y", 0x1D: "Z",
    0x1E: "1", 0x1F: "2", 0x20: "3", 0x21: "4", 0x22: "5",
    0x23: "6", 0x24: "7", 0x25: "8", 0x26: "9", 0x27: "0",
    0x28: "Enter", 0x29: "Esc", 0x2A: "Backspace", 0x2B: "Tab", 0x2C: "Space",
    0x2D: "-", 0x2E: "=", 0x2F: "[", 0x30: "]", 0x31: "\\",
    0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".", 0x38: "/",
    0x39: "CapsLock",
    0x3A: "F1", 0x3B: "F2", 0x3C: "F3", 0x3D: "F4", 0x3E: "F5", 0x3F: "F6",
    0x40: "F7", 0x41: "F8", 0x42: "F9", 0x43: "F10", 0x44: "F11", 0x45: "F12",
    0x46: "PrtSc", 0x47: "ScrLk", 0x48: "Pause",
    0x49: "Insert", 0x4A: "Home", 0x4B: "PgUp",
    0x4C: "Delete", 0x4D: "End", 0x4E: "PgDn",
    0x4F: "→", 0x50: "←", 0x51: "↓", 0x52: "↑",
    0x53: "NumLock",
    0x54: "Num/", 0x55: "Num*", 0x56: "Num-", 0x57: "Num+", 0x58: "NumEnter",
    0x59: "Num1", 0x5A: "Num2", 0x5B: "Num3", 0x5C: "Num4", 0x5D: "Num5",
    0x5E: "Num6", 0x5F: "Num7", 0x60: "Num8", 0x61: "Num9", 0x62: "Num0",
    0x63: "Num.", 0x65: "Menu",
    0xE0: "LCtrl", 0xE1: "LShift", 0xE2: "LAlt", 0xE3: "LWin",
    0xE4: "RCtrl", 0xE5: "RShift", 0xE6: "RAlt", 0xE7: "RWin",
}

MODIFIER_BIT_MAP: dict[int, int] = {
    0xE0: 0x01,  # LCtrl
    0xE1: 0x02,  # LShift
    0xE2: 0x04,  # LAlt
    0xE3: 0x08,  # LWin
    0xE4: 0x10,  # RCtrl
    0xE5: 0x20,  # RShift
    0xE6: 0x40,  # RAlt
    0xE7: 0x80,  # RWin
}

MODIFIER_LABELS: list[tuple[int, str]] = [
    (0x01, "Ctrl"),
    (0x02, "Shift"),
    (0x04, "Alt"),
    (0x08, "Win"),
    (0x10, "RCtrl"),
    (0x20, "RShift"),
    (0x40, "RAlt"),
    (0x80, "RWin"),
]

# 多媒体 / Consumer Control 常用键码（Usage Page 0x0C）
CONSUMER_ACTIONS: list[dict[str, Any]] = [
    {"usage": 0x00CD, "label": "播放/暂停", "short": "播放"},
    {"usage": 0x00B7, "label": "停止播放", "short": "停止"},
    {"usage": 0x00B6, "label": "上一曲", "short": "上曲"},
    {"usage": 0x00B5, "label": "下一曲", "short": "下曲"},
    {"usage": 0x00E9, "label": "音量 +", "short": "音+"},
    {"usage": 0x00EA, "label": "音量 -", "short": "音-"},
    {"usage": 0x00E2, "label": "静音", "short": "静音"},
    {"usage": 0x006F, "label": "屏幕亮度 +", "short": "亮+"},
    {"usage": 0x0070, "label": "屏幕亮度 -", "short": "亮-"},
    {"usage": 0x0192, "label": "计算器", "short": "计算器"},
    {"usage": 0x0194, "label": "我的电脑", "short": "电脑"},
    {"usage": 0x0223, "label": "浏览器主页", "short": "浏览器"},
    {"usage": 0x018A, "label": "邮件", "short": "邮件"},
    {"usage": 0x0183, "label": "音乐播放器", "short": "音乐"},
    {"usage": 0x0221, "label": "搜索", "short": "搜索"},
]
CONSUMER_BY_USAGE: dict[int, dict[str, Any]] = {c["usage"]: c for c in CONSUMER_ACTIONS}

# 常用系统快捷指令（以普通组合键形式写入）
SHORTCUT_PRESETS: list[dict[str, Any]] = [
    {"label": "复制 (Ctrl+C)", "mods": 0x01, "usage": 0x06, "short": "复制"},
    {"label": "粘贴 (Ctrl+V)", "mods": 0x01, "usage": 0x19, "short": "粘贴"},
    {"label": "撤销 (Ctrl+Z)", "mods": 0x01, "usage": 0x1D, "short": "撤销"},
    {"label": "保存 (Ctrl+S)", "mods": 0x01, "usage": 0x16, "short": "保存"},
    {"label": "关闭窗口 (Alt+F4)", "mods": 0x04, "usage": 0x3D, "short": "关闭"},
    {"label": "切换窗口 (Alt+Tab)", "mods": 0x04, "usage": 0x2B, "short": "切窗"},
    {"label": "显示桌面 (Win+D)", "mods": 0x08, "usage": 0x07, "short": "桌面"},
    {"label": "锁定电脑 (Win+L)", "mods": 0x08, "usage": 0x0F, "short": "锁屏"},
    {"label": "文件管理器 (Win+E)", "mods": 0x08, "usage": 0x08, "short": "文件"},
    {"label": "截图工具 (Win+Shift+S)", "mods": 0x0A, "usage": 0x16, "short": "截图"},
    {"label": "任务管理器 (Ctrl+Shift+Esc)", "mods": 0x03, "usage": 0x29, "short": "任务"},
]

# 鼠标键动作（AULA 协议 type = 0x01）
MOUSE_ACTIONS: list[dict[str, Any]] = [
    {"code": [0x01, 0x00, 0x00, 0x01], "label": "鼠标左键", "short": "左键"},
    {"code": [0x01, 0x00, 0x00, 0x02], "label": "鼠标右键", "short": "右键"},
    {"code": [0x01, 0x00, 0x00, 0x04], "label": "鼠标中键", "short": "中键"},
    {"code": [0x01, 0x00, 0x00, 0x08], "label": "鼠标后退", "short": "后退"},
    {"code": [0x01, 0x00, 0x00, 0x10], "label": "鼠标前进", "short": "前进"},
]

# AULA 固件内置特殊功能码 (type = 0x07 / 0x08)
SPECIAL_ACTIONS: dict[tuple[int, int, int, int], str] = {
    (0x07, 0x00, 0x00, 0x01): "锁Win",
    (0x07, 0x00, 0x00, 0x04): "恢复出厂",
    (0x07, 0x00, 0x00, 0x05): "蓝牙1",
    (0x07, 0x00, 0x00, 0x06): "蓝牙2",
    (0x07, 0x00, 0x00, 0x07): "蓝牙3",
    (0x07, 0x00, 0x00, 0x08): "2.4G",
    (0x07, 0x00, 0x00, 0x0C): "电量查询",
    (0x07, 0x00, 0x00, 0x18): "Win模式",
    (0x07, 0x00, 0x00, 0x19): "Android",
    (0x07, 0x00, 0x00, 0x1A): "Mac模式",
    (0x07, 0x00, 0x00, 0x1B): "iOS模式",
    (0x08, 0x00, 0x00, 0x00): "切换灯效",
    (0x08, 0x00, 0x00, 0x01): "切换侧灯",
    (0x08, 0x00, 0x00, 0x02): "切换侧灯",
    (0x08, 0x02, 0x00, 0x00): "切换灯色",
    (0x08, 0x02, 0x00, 0x01): "侧灯换色",
    (0x08, 0x02, 0x00, 0x02): "侧灯换色",
    (0x08, 0x03, 0x00, 0x01): "侧灯亮度",
    (0x08, 0x03, 0x01, 0x00): "亮度+",
    (0x08, 0x03, 0x02, 0x00): "亮度-",
    (0x08, 0x04, 0x00, 0x01): "侧灯速度",
    (0x08, 0x04, 0x00, 0x02): "侧灯速度",
    (0x08, 0x04, 0x01, 0x00): "速度+",
    (0x08, 0x04, 0x02, 0x00): "速度-",
}


def decode_slot(raw4: bytes | list[int]) -> dict[str, Any]:
    """将 4 字节固件按键槽位解码为前端可读结构。"""
    b0, b1, b2, b3 = raw4[0], raw4[1], raw4[2], raw4[3]
    hex_code = f"{b0:02x}{b1:02x}{b2:02x}{b3:02x}"

    if (b0, b1, b2, b3) == (0, 0, 0, 0):
        return {"kind": "none", "label": "无功能", "short": "—", "raw": [b0, b1, b2, b3], "hex": hex_code}

    if b0 == 0x0D:
        return {"kind": "fn", "label": "Fn 层切换", "short": "Fn", "raw": [b0, b1, b2, b3], "hex": hex_code}

    if b0 == 0x00:
        mods = b1
        usage = b3
        mod_parts = [name for bit, name in MODIFIER_LABELS if mods & bit]
        if usage == 0 and mod_parts:
            lbl = "+".join(mod_parts)
            return {"kind": "key", "mods": mods, "usage": 0, "label": lbl, "short": mod_parts[0], "raw": [b0, b1, b2, b3], "hex": hex_code}
        key_name = HID_KEY_NAMES.get(usage, f"0x{usage:02X}")
        short_aliases = {"Delete": "Del", "Insert": "Ins", "CapsLock": "Caps", "Backspace": "Bksp", "NumLock": "NumLk", "NumEnter": "NumEnt"}
        short_name = short_aliases.get(key_name, key_name)
        lbl = "+".join(mod_parts + [key_name]) if mod_parts else key_name
        short = short_name if not mod_parts else (f"C+{short_name}" if mods == 0x01 else f"{mod_parts[0][0]}+{short_name}")
        return {"kind": "key", "mods": mods, "usage": usage, "label": lbl, "short": short, "raw": [b0, b1, b2, b3], "hex": hex_code}

    if b0 == 0x01:
        for m in MOUSE_ACTIONS:
            if m["code"] == [b0, b1, b2, b3]:
                return {"kind": "mouse", "button": b3, "label": m["label"], "short": m["short"], "raw": [b0, b1, b2, b3], "hex": hex_code}
        return {"kind": "mouse", "button": b3, "label": f"鼠标 0x{b3:02X}", "short": "鼠标", "raw": [b0, b1, b2, b3], "hex": hex_code}

    if b0 == 0x02:
        c_usage = (b2 << 8) | b3
        c = CONSUMER_BY_USAGE.get(c_usage)
        lbl = c["label"] if c else f"媒体 0x{c_usage:04X}"
        short = c["short"] if c else "媒体"
        return {"kind": "consumer", "usage": c_usage, "label": lbl, "short": short, "raw": [b0, b1, b2, b3], "hex": hex_code}

    if b0 == 0x03:
        mode_map = {1: "once", 2: "hold", 4: "toggle"}
        mode_str = mode_map.get(b1, "once")
        return {
            "kind": "macro",
            "macro_mode": mode_str,
            "count": b2,
            "macro_index": b3,
            "label": f"宏 #{b3 + 1}",
            "short": f"M{b3 + 1}",
            "raw": [b0, b1, b2, b3],
            "hex": hex_code,
        }

    if (b0, b1, b2, b3) in SPECIAL_ACTIONS:
        name = SPECIAL_ACTIONS[(b0, b1, b2, b3)]
        return {"kind": "special", "label": name, "short": name[:4], "raw": [b0, b1, b2, b3], "hex": hex_code}

    return {"kind": "raw", "label": f"特殊 {hex_code.upper()}", "short": "特殊", "raw": [b0, b1, b2, b3], "hex": hex_code}


def _as_int(value: Any, field: str, *, min_val: int, max_val: int) -> int:
    """严格整数转换与范围校验：拒绝布尔值、空值、浮点及容器类型，统一抛出 ValueError。"""
    if isinstance(value, bool):
        raise ValueError(f"{field} 不能为布尔值: {value!r}")
    if isinstance(value, int):
        val = value
    elif isinstance(value, str):
        try:
            val = int(value.strip(), 10)
        except ValueError as exc:
            raise ValueError(f"{field} 必须为整数: {value!r}") from exc
    else:
        raise ValueError(f"{field} 必须为整数: {value!r}")
    if not (min_val <= val <= max_val):
        raise ValueError(f"{field} 超出有效范围 ({min_val}..{max_val}): {val}")
    return val


def encode_slot(spec: dict[str, Any]) -> bytes:
    """将前端提交的改键规范编码为 4 字节固件键槽。"""
    if not isinstance(spec, dict):
        raise ValueError("按键映射规范必须是 JSON 对象")
    kind = spec.get("kind", "none")
    if not isinstance(kind, str):
        raise ValueError(f"不支持的按键映射类型: {kind!r}")
    if kind == "none":
        return bytes([0, 0, 0, 0])
    if kind == "fn":
        return bytes([0x0D, 0, 0, 0])
    if kind == "key":
        usage = _as_int(spec.get("usage", 0), "usage", min_val=0, max_val=0xFF)
        mods = _as_int(spec.get("mods", 0), "mods", min_val=0, max_val=0xFF)
        # 如果单独映射修饰键（0xE0..0xE7），固件要求写入 mods 字节且 usage=0
        if usage in MODIFIER_BIT_MAP:
            mods |= MODIFIER_BIT_MAP[usage]
            usage = 0
        return bytes([0x00, mods, 0x00, usage])
    if kind == "consumer":
        c_usage = _as_int(spec.get("usage", 0), "usage", min_val=0, max_val=0xFFFF)
        return bytes([0x02, 0x00, (c_usage >> 8) & 0xFF, c_usage & 0xFF])
    if kind == "mouse":
        btn = _as_int(spec.get("button", 1), "button", min_val=0, max_val=0xFF)
        return bytes([0x01, 0x00, 0x00, btn])
    if kind == "macro":
        mode_map = {"once": 1, "hold": 2, "toggle": 4}
        macro_mode = spec.get("macro_mode", "once")
        if not isinstance(macro_mode, str) or macro_mode not in mode_map:
            raise ValueError(f"不支持的宏触发模式: {macro_mode!r}")
        m_byte = mode_map[macro_mode]
        count = _as_int(spec.get("count", 1), "count", min_val=1, max_val=255)
        idx = _as_int(spec.get("macro_index", 0), "macro_index", min_val=0, max_val=31)
        return bytes([0x03, m_byte, count, idx])
    if kind in ("special", "raw"):
        raw = spec.get("raw")
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise ValueError("special/raw 类型的 raw 字段必须是长度为 4 的列表或元组")
        out = [_as_int(x, "raw 字节元素", min_val=0, max_val=255) for x in raw]
        return bytes(out)
    raise ValueError(f"不支持的按键映射类型: {kind}")
