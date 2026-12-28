"""AULA F87 Pro 无硬件预览模式（Mock HID 设备管理器）。

完全在内存中模拟双模协议数据结构（128B LED 配置块、490B 调色板、512B 双层 87 键映射、
520B 实时帧缓冲区与电量/连接状态），不导入 hidapi，也不访问任何真实 USB/2.4G HID 设备句柄。
"""

from __future__ import annotations

import threading
import time
from typing import Any

from .keycodes import MODIFIER_BIT_MAP, decode_slot, encode_slot
from .layout import F87_KEYS, KEY_BY_MATRIX
from .protocol import (
    C_REPORT_LEN,
    KEYMAP_BYTES,
    LED_BLOCK_LEN,
    LED_MAGIC,
    PALETTE_LEN,
    WIRED_REALTIME_HEADER,
    parse_led_block,
    parse_palette,
    patch_led_block,
    patch_palette,
    sign_keymap,
)


def _build_default_led_block() -> bytes:
    raw = bytearray(LED_BLOCK_LEN)
    raw[10] = 2   # 呼吸模式
    raw[15] = 0   # Win 未锁定
    raw[18] = 0   # 侧灯默认关
    raw[19] = 6
    raw[20] = 4
    raw[21] = 1
    raw[24] = 10  # 300s 休眠
    raw[27] = 0   # Windows 模式
    raw[28] = 3   # 方向键 RGB 氛围灯常亮（电量联动）
    raw[29] = 6
    raw[30] = 4
    raw[31] = 1
    raw[58 + 2] = 4            # 呼吸亮度 4
    raw[58 + 3] = (1 << 4) | 0 # 呼吸速度 1, 色号 0
    raw[126:128] = LED_MAGIC
    return bytes(raw)


def _build_default_keymap(layer: int) -> bytes:
    buf = bytearray(KEYMAP_BYTES)
    for k in F87_KEYS:
        if layer == 0:
            if k.is_fn or k.hid_default == 0xFF:
                spec: dict[str, Any] = {"kind": "fn"}
            elif k.hid_default in MODIFIER_BIT_MAP:
                spec = {"kind": "key", "mods": MODIFIER_BIT_MAP[k.hid_default], "usage": 0}
            elif k.hid_default:
                spec = {"kind": "key", "mods": 0, "usage": k.hid_default}
            else:
                spec = {"kind": "none"}
        else:
            # FN1 层默认保留基础多媒体演示映射，其余为空槽
            fn1_consumer = {
                48: 0x00B6,  # F7 上一曲
                54: 0x00CD,  # F8 播放/暂停
                60: 0x00B5,  # F9 下一曲
                66: 0x00E2,  # F10 静音
                72: 0x00EA,  # F11 音量-
                78: 0x00E9,  # F12 音量+
            }
            if k.matrix in fn1_consumer:
                spec = {"kind": "consumer", "usage": fn1_consumer[k.matrix]}
            else:
                spec = {"kind": "none"}
        buf[k.matrix * 4 : k.matrix * 4 + 4] = encode_slot(spec)
    return sign_keymap(bytes(buf))


class MockF87DeviceManager:
    """无硬件预览模式的内存态 F87 Pro 设备模拟器，接口与 F87DeviceManager 完全对齐。"""

    is_mock = True

    def __init__(self, *, mode: str = "wireless", battery: int | None = 86, online: bool = True) -> None:
        self._lock = threading.RLock()
        self._mode: str | None = mode if mode in ("wired", "wireless") else "wireless"
        self._online: bool = online
        self._connect_seq: int = 1
        self._battery: int | None = battery if self._mode == "wireless" else None
        self._last_error: str | None = None

        self._raw_led: bytes = _build_default_led_block()
        self._raw_palette: bytes = bytes(PALETTE_LEN)
        self._raw_keymaps: dict[int, bytes] = {
            0: _build_default_keymap(0),
            1: _build_default_keymap(1),
        }
        self._cached_lighting: dict[str, Any] = parse_led_block(self._raw_led)
        self._cached_palettes: dict[str, list[str]] = {
            str(k): v for k, v in parse_palette(self._raw_palette).items()
        }
        self._cached_keymaps: dict[str, dict[str, Any]] = self._decode_all_keymaps()

        self._rt_buf = bytearray(C_REPORT_LEN)
        self._rt_buf[:8] = WIRED_REALTIME_HEADER
        self._rt_frames_sent = 0
        self._last_rt_rgb: tuple[int, int, int] | None = None

    def _decode_layer(self, raw: bytes) -> dict[str, Any]:
        return {
            str(k.matrix): decode_slot(raw[k.matrix * 4 : k.matrix * 4 + 4])
            for k in F87_KEYS
            if k.matrix * 4 + 4 <= len(raw)
        }

    def _decode_all_keymaps(self) -> dict[str, dict[str, Any]]:
        return {
            "0": self._decode_layer(self._raw_keymaps[0]),
            "1": self._decode_layer(self._raw_keymaps[1]),
        }

    def set_mock_connection(
        self,
        *,
        mode: str | None = None,
        battery: int | None = None,
        online: bool | None = None,
    ) -> dict[str, Any]:
        """调整模拟连接模式、电量或在线状态，便于测试与无硬件预览。"""
        with self._lock:
            if mode is not None:
                if mode not in ("wired", "wireless"):
                    raise ValueError(f"不支持的模拟连接模式: {mode}")
                self._mode = mode
                self._connect_seq += 1
            if online is not None:
                self._online = bool(online)
            if battery is not None:
                self._battery = max(0, min(100, int(battery)))
            return self.get_connection_summary()

    def get_connection_summary(self, rescan: bool = False, query_battery: bool = True) -> dict[str, Any]:
        del rescan, query_battery
        with self._lock:
            if not self._online or self._mode is None:
                return {
                    "connected": False,
                    "online": False,
                    "mode": None,
                    "mode_label": "Mock 未连接",
                    "battery": None,
                    "error": "模拟设备处于离线状态",
                    "mock": True,
                }
            label = "USB-C 有线 (Mock)" if self._mode == "wired" else "2.4G 无线 (Mock)"
            return {
                "connected": True,
                "online": True,
                "mode": self._mode,
                "mode_label": label,
                "battery": self._battery if self._mode == "wireless" else None,
                "error": None,
                "mock": True,
            }

    def get_fast_connection_summary(self) -> dict[str, Any]:
        return self.get_connection_summary()

    def read_fast_state(self, force_refresh: bool = False) -> dict[str, Any]:
        del force_refresh
        with self._lock:
            return {
                "connection": self.get_connection_summary(),
                "lighting": dict(self._cached_lighting),
            }

    def read_keymaps(self, force: bool = False) -> dict[str, dict[str, Any]]:
        del force
        with self._lock:
            return {
                "0": dict(self._cached_keymaps["0"]),
                "1": dict(self._cached_keymaps["1"]),
            }

    def read_full_state(self, force_refresh: bool = True) -> dict[str, Any]:
        with self._lock:
            return {
                **self.read_fast_state(force_refresh),
                "keymaps": self.read_keymaps(force_refresh),
            }

    def is_realtime_ready(self) -> bool:
        return self._online

    def update_lighting_and_settings(self, *, force_write: bool = False, **kwargs: Any) -> dict[str, Any]:
        del force_write
        with self._lock:
            self._raw_led = patch_led_block(self._raw_led, **kwargs)
            self._cached_lighting = parse_led_block(self._raw_led)
            return dict(self._cached_lighting)

    def ensure_palette_color(self, effect_hw: int, color_index: int, hex_color: str) -> None:
        with self._lock:
            self._raw_palette = patch_palette(self._raw_palette, effect_hw, color_index, hex_color)
            self._cached_palettes = {str(k): v for k, v in parse_palette(self._raw_palette).items()}

    def send_realtime_buffer(self, fallback_rgb: tuple[int, int, int]) -> bool:
        with self._lock:
            if not self._online:
                return False
            self._rt_frames_sent += 1
            self._last_rt_rgb = fallback_rgb
            return True

    def set_keymap_entries(self, layer: int, updates: dict[str | int, dict[str, Any]]) -> dict[str, Any]:
        if layer not in (0, 1):
            raise ValueError("仅支持基础层 (0) 与 FN1 层 (1)")
        with self._lock:
            buf = bytearray(KEYMAP_BYTES)
            raw_cur = self._raw_keymaps.get(layer, b"")
            buf[: min(len(raw_cur), KEYMAP_BYTES - 4)] = raw_cur[: min(len(raw_cur), KEYMAP_BYTES - 4)]
            for k_str, spec in updates.items():
                if isinstance(k_str, bool):
                    raise ValueError(f"非法按键矩阵索引: {k_str!r}")
                try:
                    idx = int(k_str)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"非法按键矩阵索引: {k_str!r}") from exc
                if idx not in KEY_BY_MATRIX:
                    raise ValueError(f"非法按键矩阵索引（不在 87 键白名单内）: {idx}")
                if layer == 0 and idx == 59 and spec.get("kind") != "fn":
                    raise ValueError("为防止失去切层能力，禁止在基础层覆盖 Fn 键")
                buf[idx * 4 : idx * 4 + 4] = encode_slot(spec)
            signed = sign_keymap(bytes(buf))
            self._raw_keymaps[layer] = signed
            decoded = self._decode_layer(signed)
            self._cached_keymaps[str(layer)] = decoded
            return {"layer": layer, "keymap": decoded}

    def factory_reset(self) -> dict[str, Any]:
        with self._lock:
            self._raw_led = _build_default_led_block()
            self._raw_palette = bytes(PALETTE_LEN)
            self._raw_keymaps = {
                0: _build_default_keymap(0),
                1: _build_default_keymap(1),
            }
            self._cached_lighting = parse_led_block(self._raw_led)
            self._cached_palettes = {str(k): v for k, v in parse_palette(self._raw_palette).items()}
            self._cached_keymaps = self._decode_all_keymaps()
            return self.read_fast_state(force_refresh=True)

    def apply_profile_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if snapshot.get("keymaps"):
                for ls in ("0", "1"):
                    if snapshot["keymaps"].get(ls):
                        self.set_keymap_entries(int(ls), snapshot["keymaps"][ls])
            if snapshot.get("lighting"):
                lt = snapshot["lighting"]
                self.update_lighting_and_settings(
                    effect_hw=lt.get("effect_hw"),
                    brightness=lt.get("brightness"),
                    speed=lt.get("speed"),
                    color_index=lt.get("color_index"),
                    win_lock=lt.get("win_lock"),
                    side_mode=lt.get("side_mode"),
                    side_color=lt.get("side_color"),
                    side_brightness=lt.get("side_brightness"),
                    side_speed=lt.get("side_speed"),
                    ambient_mode=lt.get("ambient_mode"),
                    ambient_color=lt.get("ambient_color"),
                    ambient_brightness=lt.get("ambient_brightness"),
                    ambient_speed=lt.get("ambient_speed"),
                    os_mode=lt.get("os_mode"),
                    sleep_seconds=lt.get("sleep_seconds"),
                )
            return self.read_fast_state(force_refresh=True)

    def wait_idle(self, timeout: float = 1.5) -> bool:
        del timeout
        return True

    def close(self) -> None:
        with self._lock:
            self._online = False
            self._last_rt_rgb = None
            _ = time.monotonic()
