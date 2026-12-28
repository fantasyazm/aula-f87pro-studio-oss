"""全局实时按键监听（驱动前端 87 键实时高亮，延迟加载 pynput，无图形环境优雅降级）。"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from typing import Any, Callable

from .layout import F87_KEYS

logger = logging.getLogger("f87.keys")

VK_TO_HID: dict[int, int] = {
    0x1B: 0x29, 0x70: 0x3A, 0x71: 0x3B, 0x72: 0x3C, 0x73: 0x3D, 0x74: 0x3E, 0x75: 0x3F,
    0x76: 0x40, 0x77: 0x41, 0x78: 0x42, 0x79: 0x43, 0x7A: 0x44, 0x7B: 0x45, 0x2C: 0x46,
    0x91: 0x47, 0x13: 0x48, 0xC0: 0x35, 0x31: 0x1E, 0x32: 0x1F, 0x33: 0x20, 0x34: 0x21,
    0x35: 0x22, 0x36: 0x23, 0x37: 0x24, 0x38: 0x25, 0x39: 0x26, 0x30: 0x27, 0xBD: 0x2D,
    0xBB: 0x2E, 0x08: 0x2A, 0x2D: 0x49, 0x24: 0x4A, 0x21: 0x4B, 0x09: 0x2B, 0x51: 0x14,
    0x57: 0x1A, 0x45: 0x08, 0x52: 0x15, 0x54: 0x17, 0x59: 0x1C, 0x55: 0x18, 0x49: 0x0C,
    0x4F: 0x12, 0x50: 0x13, 0xDB: 0x2F, 0xDD: 0x30, 0xDC: 0x31, 0x2E: 0x4C, 0x23: 0x4D,
    0x22: 0x4E, 0x14: 0x39, 0x41: 0x04, 0x53: 0x16, 0x44: 0x07, 0x46: 0x09, 0x47: 0x0A,
    0x48: 0x0B, 0x4A: 0x0D, 0x4B: 0x0E, 0x4C: 0x0F, 0xBA: 0x33, 0xDE: 0x34, 0x0D: 0x28,
    0xA0: 0xE1, 0x5A: 0x1D, 0x58: 0x1B, 0x43: 0x06, 0x56: 0x19, 0x42: 0x05, 0x4E: 0x11,
    0x4D: 0x10, 0xBC: 0x36, 0xBE: 0x37, 0xBF: 0x38, 0xA1: 0xE5, 0x26: 0x52, 0xA2: 0xE0,
    0x5B: 0xE3, 0xA4: 0xE2, 0x20: 0x2C, 0xA5: 0xE6, 0x5D: 0x65, 0xA3: 0xE4, 0x25: 0x50,
    0x28: 0x51, 0x27: 0x4F, 0x5C: 0xE7, 0x10: 0xE1, 0x11: 0xE0, 0x12: 0xE2,
}
HID_TO_MATRIX: dict[int, int] = {k.hid_default: k.matrix for k in F87_KEYS if k.hid_default != 0xFF}


def _vk(key: Any) -> int | None:
    if key is None:
        return None
    vk = getattr(key, "vk", None)
    if isinstance(vk, int):
        return vk
    val = getattr(key, "value", None)
    val_vk = getattr(val, "vk", None)
    return val_vk if isinstance(val_vk, int) else None


class RealtimeKeyListener:
    def __init__(self, on_event: Callable[[dict], None]) -> None:
        self._on_event = on_event
        self._lock = threading.Lock()
        self._listener: Any = None
        self._pressed: set[int] = set()

    def start(self) -> None:
        with self._lock:
            if self._listener is not None:
                return
            if sys.platform.startswith("linux") and not (
                os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
            ):
                logger.warning("未检测到图形显示环境，跳过全局按键监听启动")
                return
            try:
                from pynput import keyboard

                listener = keyboard.Listener(
                    on_press=lambda k: self._emit(k, True),
                    on_release=lambda k: self._emit(k, False),
                )
                listener.daemon = True
                listener.start()
                self._listener = listener
                logger.info("Realtime key listener started")
            except Exception as exc:
                self._listener = None
                logger.warning("全局按键监听不可用，已优雅降级: %s", exc)

    def stop(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
            self._pressed.clear()
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    def _emit(self, key: Any, down: bool) -> None:
        vk = _vk(key)
        usage = VK_TO_HID.get(vk) if vk is not None else None
        if usage is None:
            return
        with self._lock:
            if self._listener is None:
                return
            if down and usage in self._pressed:
                return
            self._pressed.add(usage) if down else self._pressed.discard(usage)
            event = {
                "type": "key_event",
                "down": down,
                "usage": usage,
                "matrix": HID_TO_MATRIX.get(usage),
                "ts": int(time.monotonic() * 1000),
            }
        self._on_event(event)
