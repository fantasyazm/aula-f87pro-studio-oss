"""AULA F87 Pro Studio 精简高性能本地服务（按需懒加载 + 1024 项颜色 LUT + 事件驱动 + Token 鉴权）。"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .autostart import is_autostart_enabled, set_autostart
from .errors import DeviceError
from .key_listener import RealtimeKeyListener
from .keycodes import CONSUMER_ACTIONS, HID_KEY_NAMES, MOUSE_ACTIONS, SHORTCUT_PRESETS
from .layout import (
    AMBIENT_SPEED_MAX, BRIGHTNESS_MAX, EFFECT_BY_HW, F87_KEYS, OS_MODES, SLEEP_OPTIONS, SPEED_MAX,
)
from .power_monitor import PowerStateMonitor
from .profiles import ProfileStore

logger = logging.getLogger("f87.server")

ALLOWED_ORIGINS: set[str] = {
    "http://127.0.0.1:18787",
    "http://localhost:18787",
}
DEV_ORIGINS: set[str] = {
    "http://127.0.0.1:5173",
    "http://localhost:5173",
}


def _resolve_allowed_origins(allowed_origins: set[str] | None = None) -> set[str]:
    """构建同源白名单：默认仅放行当前服务端口，仅在显式配置环境变量时放行前端 dev server。"""
    origins = set(allowed_origins) if allowed_origins is not None else set(ALLOWED_ORIGINS)
    if os.environ.get("AULA_ALLOW_DEV_ORIGINS", "").strip().lower() in ("1", "true", "yes", "on"):
        origins.update(DEV_ORIGINS)
    extra = os.environ.get("AULA_DEV_ORIGINS", "").strip()
    if extra:
        for item in extra.split(","):
            val = item.strip().rstrip("/")
            if val:
                origins.add(val)
    return origins

# 9 色清冷高级常亮预设（独立于呼吸色环，保持 7 槽硬件调色板缓存映射与配置档兼容）
NINE_COLOR_PRESETS: list[dict[str, Any]] = [
    {"index": 0, "name": "纯白",   "hex": "#F8FAFC", "rgb": (248, 250, 252), "hw_color": 6},
    {"index": 1, "name": "暖白",   "hex": "#FFEBD2", "rgb": (255, 235, 210), "hw_color": 6},
    {"index": 2, "name": "奶油黄", "hex": "#FDE68A", "rgb": (253, 230, 138), "hw_color": 3},
    {"index": 3, "name": "琥珀橘", "hex": "#FB923C", "rgb": (251, 146, 60),  "hw_color": 3},
    {"index": 4, "name": "丁香紫", "hex": "#E9D5FF", "rgb": (233, 213, 255), "hw_color": 4},
    {"index": 5, "name": "柔和紫", "hex": "#C4B5FD", "rgb": (196, 181, 253), "hw_color": 4},
    {"index": 6, "name": "晴空蓝", "hex": "#93C5FD", "rgb": (147, 197, 253), "hw_color": 2},
    {"index": 7, "name": "冰蓝",   "hex": "#7DD3FC", "rgb": (125, 211, 252), "hw_color": 5},
    {"index": 8, "name": "薄荷青", "hex": "#5EEAD4", "rgb": (94, 234, 212),  "hw_color": 5},
]

# 20 色清冷柔光呼吸闭合色环（完整保留常亮 9 色，按色相平滑补入 11 种过渡色）
BREATHE_COLOR_PRESETS: list[dict[str, Any]] = [
    {"index": 0,  "name": "纯白",   "hex": "#F8FAFC", "rgb": (248, 250, 252), "hw_color": 6},
    {"index": 1,  "name": "暖白",   "hex": "#FFEBD2", "rgb": (255, 235, 210), "hw_color": 6},
    {"index": 2,  "name": "香草米", "hex": "#FEF3C7", "rgb": (254, 243, 199), "hw_color": 3},
    {"index": 3,  "name": "奶油黄", "hex": "#FDE68A", "rgb": (253, 230, 138), "hw_color": 3},
    {"index": 4,  "name": "暖杏黄", "hex": "#FDBA74", "rgb": (253, 186, 116), "hw_color": 3},
    {"index": 5,  "name": "琥珀橘", "hex": "#FB923C", "rgb": (251, 146, 60),  "hw_color": 3},
    {"index": 6,  "name": "蜜桃橘", "hex": "#FDA986", "rgb": (253, 169, 134), "hw_color": 0},
    {"index": 7,  "name": "柔珊瑚", "hex": "#FDA4AF", "rgb": (253, 164, 175), "hw_color": 4},
    {"index": 8,  "name": "樱花粉", "hex": "#FBCFE8", "rgb": (251, 207, 232), "hw_color": 4},
    {"index": 9,  "name": "浅梅紫", "hex": "#F5D0FE", "rgb": (245, 208, 254), "hw_color": 4},
    {"index": 10, "name": "丁香紫", "hex": "#E9D5FF", "rgb": (233, 213, 255), "hw_color": 4},
    {"index": 11, "name": "柔和紫", "hex": "#C4B5FD", "rgb": (196, 181, 253), "hw_color": 4},
    {"index": 12, "name": "雾蓝紫", "hex": "#A5B4FC", "rgb": (165, 180, 252), "hw_color": 2},
    {"index": 13, "name": "晴空蓝", "hex": "#93C5FD", "rgb": (147, 197, 253), "hw_color": 2},
    {"index": 14, "name": "冰蓝",   "hex": "#7DD3FC", "rgb": (125, 211, 252), "hw_color": 5},
    {"index": 15, "name": "浅湖青", "hex": "#67E8F9", "rgb": (103, 232, 249), "hw_color": 5},
    {"index": 16, "name": "薄荷青", "hex": "#5EEAD4", "rgb": (94, 234, 212),  "hw_color": 5},
    {"index": 17, "name": "浅碧绿", "hex": "#6EE7B7", "rgb": (110, 231, 183), "hw_color": 1},
    {"index": 18, "name": "清风绿", "hex": "#BBF7D0", "rgb": (187, 247, 208), "hw_color": 1},
    {"index": 19, "name": "晨雾白", "hex": "#E2F8F3", "rgb": (226, 248, 243), "hw_color": 6},
]
_BREATHE_COUNT = len(BREATHE_COLOR_PRESETS)
_BREATHE_RGB = [p["rgb"] for p in BREATHE_COLOR_PRESETS]
_KEY_OFFSETS = [(8 + k.matrix * 3, k.x / 18.25) for k in F87_KEYS]
# 预计算 256 项 Gamma 1.65 查表，彻底消除渲染热循环中的幂运算
_GAMMA_LUT = [((i / 255.0) ** 1.65) * 255.0 for i in range(256)]


def _sample_color(pos: float) -> tuple[float, float, float]:
    n = _BREATHE_COUNT
    p = pos % float(n)
    i0 = int(p) % n
    i1 = (i0 + 1) % n
    t = 0.5 - 0.5 * math.cos(math.pi * (p - int(p)))
    r0, g0, b0 = _BREATHE_RGB[i0]
    r1, g1, b1 = _BREATHE_RGB[i1]
    return (r0 + (r1 - r0) * t, g0 + (g1 - g0) * t, b0 + (b1 - b0) * t)


# 预计算 1024 项 20 色闭合色环 LUT（原始 RGB 与叠加 Gamma 1.65 后 RGB），热循环零 math.cos() 开销
_COLOR_LUT_SIZE = 1024
_COLOR_LUT_MASK = _COLOR_LUT_SIZE - 1
_COLOR_LUT_RAW: list[tuple[float, float, float]] = [
    _sample_color(i * float(_BREATHE_COUNT) / _COLOR_LUT_SIZE) for i in range(_COLOR_LUT_SIZE)
]
_COLOR_LUT_GAMMA: list[tuple[float, float, float]] = [
    (_GAMMA_LUT[int(r)], _GAMMA_LUT[int(g)], _GAMMA_LUT[int(b)])
    for r, g, b in _COLOR_LUT_RAW
]
_KEY_LUT_OFFSETS = [
    (off, int(round(nx * 0.55 * (_COLOR_LUT_SIZE / float(_BREATHE_COUNT))))) for off, nx in _KEY_OFFSETS
]
_CENTER_LUT_OFF = int(round(0.275 * (_COLOR_LUT_SIZE / float(_BREATHE_COUNT))))
_RIGHT_LUT_OFF = int(round(0.55 * (_COLOR_LUT_SIZE / float(_BREATHE_COUNT))))


def _rgb_hex(rgb: tuple[float, float, float]) -> str:
    return f"#{int(rgb[0]):02X}{int(rgb[1]):02X}{int(rgb[2]):02X}"


def _static_palette_slot(color_index: int) -> int:
    """将 9 种常亮预设映射到硬件 effect_hw=1 的 7 个独立调色板槽位 (0..6)。

    前 6 种常用色 (0..5) 独占硬件槽位，写过一次后互相切换彻底零调色板 Flash 擦写；
    后 3 种青蓝色系 (6..8) 共享槽位 6，兼顾 2.4G 切色速度与 Flash 寿命。
    """
    return color_index if 0 <= color_index < 6 else 6


def _battery_tier(
    battery: int | None,
    conn_mode: str | None,
    fallback_battery: int | None = None,
) -> dict[str, Any]:
    effective = battery if battery is not None else fallback_battery
    if effective is None:
        return {
            "tier": "wired",
            "hw_color": 6,
            "hex": "#FFEBD2",
            "color_name": "暖白",
            "desc": "USB-C 供电 · 暖白常亮（充电中硬件可能接管流光）",
        }
    prefix = "USB-C 供电 · 沿用电量" if conn_mode == "wired" or battery is None else "电量"
    suffix = "（充电中硬件可能接管流光）" if conn_mode == "wired" else ""
    if effective < 30:
        return {
            "tier": "low",
            "hw_color": 4,
            "hex": "#F9A8D4",
            "color_name": "浅粉红",
            "desc": f"{prefix} {effective}% (<30%) · 浅粉红常亮{suffix}",
        }
    if effective <= 80:
        return {
            "tier": "mid",
            "hw_color": 1,
            "hex": "#86EFAC",
            "color_name": "浅绿",
            "desc": f"{prefix} {effective}% (30%–80%) · 浅绿常亮{suffix}",
        }
    return {
        "tier": "high",
        "hw_color": 6,
        "hex": "#FFEBD2",
        "color_name": "暖白",
        "desc": f"{prefix} {effective}% (>80%) · 暖白常亮{suffix}",
    }


_MAX_REQUEST_BODY_BYTES = 512 * 1024
_VALID_SLEEP_SECONDS = frozenset(int(opt["seconds"]) for opt in SLEEP_OPTIONS)


def _reject_bool_for_int(v: Any) -> Any:
    if isinstance(v, bool):
        raise ValueError("整数字段不接受布尔值")
    return v


class _BodySizeLimitMiddleware:
    """前置请求体字节上限守卫（512 KB），在 JSON 反序列化前流式拦断超大载荷。"""

    def __init__(self, app: Any, max_bytes: int = _MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        if scope.get("type") != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return

        for k, v in scope.get("headers", ()):
            if k.lower() == b"content-length":
                try:
                    if int(v.decode("ascii").strip()) > self.max_bytes:
                        resp = JSONResponse({"detail": "请求体大小超过 512 KB 限制"}, status_code=413)
                        await resp(scope, receive, send)
                        return
                except ValueError:
                    pass
                break

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                resp = JSONResponse({"detail": "请求体大小超过 512 KB 限制"}, status_code=413)
                await resp(scope, receive, send)
                return
            if chunk:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        full_body = b"".join(chunks)
        sent_body = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


class LightingPatchReq(BaseModel):
    effect_hw: int | None = None
    brightness: int | None = Field(default=None, ge=0, le=BRIGHTNESS_MAX)
    speed: int | None = Field(default=None, ge=0, le=SPEED_MAX)
    color_index: int | None = Field(default=None, ge=0, le=7)
    win_lock: bool | None = None
    os_mode: int | None = Field(default=None, ge=0, le=2)
    sleep_seconds: int | None = Field(default=None, ge=0, le=1200)

    @field_validator("effect_hw", "brightness", "speed", "color_index", "os_mode", "sleep_seconds", mode="before")
    @classmethod
    def _reject_bool_ints(cls, v: Any) -> Any:
        return _reject_bool_for_int(v)

    @field_validator("effect_hw")
    @classmethod
    def _validate_effect_hw(cls, v: int | None) -> int | None:
        if v is not None and v not in EFFECT_BY_HW:
            raise ValueError(f"不支持的硬件灯效 ID: {v}")
        return v

    @field_validator("sleep_seconds")
    @classmethod
    def _validate_sleep_seconds(cls, v: int | None) -> int | None:
        if v is not None and v not in _VALID_SLEEP_SECONDS:
            raise ValueError(f"不支持的休眠时长档位（秒）: {v}")
        return v


class StudioModeReq(BaseModel):
    mode: Literal["breathe", "static", "off"] | None = None
    all_off: bool = False
    color_index: int | None = Field(default=None, ge=0, le=8)
    brightness: int | None = Field(default=None, ge=0, le=BRIGHTNESS_MAX)
    speed: int | None = Field(default=None, ge=0, le=SPEED_MAX)
    ambient_enabled: bool | None = None
    side_enabled: bool | None = None

    @field_validator("color_index", "brightness", "speed", mode="before")
    @classmethod
    def _reject_bool_ints(cls, v: Any) -> Any:
        return _reject_bool_for_int(v)


class KeymapUpdateReq(BaseModel):
    layer: int = Field(ge=0, le=1)
    updates: dict[str, dict[str, Any]]

    @field_validator("layer", mode="before")
    @classmethod
    def _reject_bool_layer(cls, v: Any) -> Any:
        return _reject_bool_for_int(v)


class ProfileReq(BaseModel):
    name: str = ""
    snapshot: dict[str, Any] | None = None
    payload: dict[str, Any] | None = None


class ToggleReq(BaseModel):
    enabled: bool


class EventHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def has_clients(self) -> bool:
        return bool(self._clients)

    async def _send_all(self, payload: dict[str, Any]) -> None:
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def publish(self, payload: dict[str, Any]) -> None:
        if self._loop and not self._loop.is_closed() and self._clients:
            asyncio.run_coroutine_threadsafe(self._send_all(payload), self._loop)


def create_app(
    project_root: Path,
    device: Any,
    profiles: ProfileStore,
    on_tray_refresh: Callable[[], None] | None = None,
    on_show_window: Callable[[], None] | None = None,
    start_minimized: bool = False,
    enable_power_monitor: bool = True,
    session_token: str | None = None,
    on_quit_request: Callable[[], None] | None = None,
    wired_replug_settle_sec: float = 2.5,
    wired_prime_sec: float = 1.8,
    allowed_origins: set[str] | None = None,
    is_mock: bool = False,
) -> FastAPI:
    token = session_token or secrets.token_urlsafe(24)
    origins = _resolve_allowed_origins(allowed_origins)
    mock_enabled = bool(is_mock or getattr(device, "is_mock", False))
    mock_autostart_enabled = False

    def _get_autostart_state() -> bool:
        if mock_enabled:
            return mock_autostart_enabled
        return is_autostart_enabled()

    def _set_autostart_state(enabled: bool) -> bool:
        nonlocal mock_autostart_enabled
        if mock_enabled:
            mock_autostart_enabled = bool(enabled)
            return mock_autostart_enabled
        return set_autostart(enabled, project_root)
    hub = EventHub()
    key_listener = RealtimeKeyListener(on_event=hub.publish)
    tasks: list[asyncio.Task[None]] = []
    flash_lock = asyncio.Lock()
    boot_lock = asyncio.Lock()
    breathe_wake = asyncio.Event()
    device_event = asyncio.Event()
    studio_initialized = False
    boot_default_applied = False
    stream_paused = False
    system_inactive = False
    pre_sleep_snapshot: dict[str, Any] | None = None
    last_known_battery: int | None = profiles.get_last_battery()
    last_conn_summary: dict[str, Any] = {
        "connected": False,
        "online": False,
        "mode": None,
        "mode_label": "未连接",
        "battery": None,
        "error": None,
    }
    studio: dict[str, Any] = {
        "mode": "breathe", "color_index": 1, "brightness": 4, "speed": 1,
        "live_left_hex": "#F8FAFC", "live_right_hex": "#FFEBD2", "live_color_index": 0,
        "ambient_enabled": True, "side_enabled": False,
        "battery_tier": _battery_tier(None, "wired", last_known_battery),
    }
    # 独立缓存最近一次真实呼吸相位预览色，避免从常亮切回呼吸时首秒错显常亮单色
    last_breathe_live: dict[str, Any] = {
        "live_left_hex": "#F8FAFC",
        "live_right_hex": "#FFEBD2",
        "live_color_index": 0,
    }
    # 记住一键全灭前的三灯状态，供托盘「一键开关全部灯光」无损恢复
    last_all_state: dict[str, Any] = {
        "mode": "breathe", "brightness": 4, "ambient_enabled": True, "side_enabled": False,
    }

    def get_tray_snapshot() -> dict[str, Any]:
        """纯内存托盘快照：零 HID 同步锁竞争，供托盘菜单与图标即时刷新。"""
        return {
            "connection": dict(last_conn_summary),
            "studio_light": dict(studio),
            "battery_tier": dict(studio["battery_tier"]),
            "profiles": _brief_profiles(),
            "active_profile_id": profiles.get_active_id(),
        }

    @asynccontextmanager
    async def flash_guard():
        """所有写 Flash 操作统一串行化并可靠暂停 0x08 呼吸实时流，彻底杜绝并发撞车。"""
        nonlocal stream_paused
        async with flash_lock:
            stream_paused = True
            try:
                await asyncio.sleep(0.06)
                yield
            finally:
                stream_paused = False
                breathe_wake.set()

    def _resolve_battery_tier(conn: dict[str, Any] | None) -> dict[str, Any]:
        nonlocal last_known_battery
        c = conn or {}
        bat = c.get("battery")
        if bat is not None:
            last_known_battery = int(bat)
            profiles.set_last_battery(last_known_battery)
        return _battery_tier(bat, c.get("mode"), last_known_battery)

    def _sync_studio_from_lighting(lt: dict[str, Any] | None, conn: dict[str, Any] | None = None) -> None:
        nonlocal studio_initialized, last_conn_summary
        if conn is not None:
            last_conn_summary = dict(conn)
            studio["battery_tier"] = _resolve_battery_tier(conn)
        if not lt:
            return
        studio_initialized = True
        hw = int(lt.get("effect_hw", 2))
        studio["brightness"] = int(lt.get("brightness", 4))
        studio["speed"] = int(lt.get("speed", 2))
        studio["ambient_enabled"] = int(lt.get("ambient_mode", 0)) != 0
        studio["side_enabled"] = int(lt.get("side_mode", 0)) != 0
        studio["mode"] = "off" if hw == 0 else ("static" if hw == 1 else "breathe")
        if studio["mode"] == "static":
            p = NINE_COLOR_PRESETS[int(studio["color_index"])]
            studio["live_left_hex"] = studio["live_right_hex"] = p["hex"]
            studio["live_color_index"] = int(studio["color_index"])
        breathe_wake.set()

    def _snapshot_active_lights() -> None:
        if studio["mode"] != "off" or studio["ambient_enabled"] or studio["side_enabled"]:
            last_all_state.update(
                mode=studio["mode"],
                brightness=max(1, int(studio["brightness"]) or 4),
                ambient_enabled=bool(studio["ambient_enabled"]),
                side_enabled=bool(studio["side_enabled"]),
            )

    def notify_tray() -> None:
        if on_tray_refresh:
            try:
                on_tray_refresh()
            except Exception:
                pass

    def _build_strip_kw(
        tamb: bool,
        tside: bool,
        *,
        side_mode_on: int,
        tier_hw_color: int,
        side_hw_color: int,
        strip_br: int,
        strip_sp: int,
    ) -> dict[str, Any]:
        """统一构建方向键 RGB 氛围灯（电量常亮）与机身侧翼灯下发参数。"""
        out: dict[str, Any] = {}
        if tamb:
            out.update(ambient_mode=3, ambient_color=tier_hw_color, ambient_brightness=strip_br, ambient_speed=strip_sp)
        else:
            out["ambient_mode"] = 0
        if tside:
            out.update(side_mode=side_mode_on, side_color=side_hw_color, side_brightness=strip_br, side_speed=strip_sp)
        else:
            out["side_mode"] = 0
        return out

    async def _apply_snapshot(
        snap: dict[str, Any],
        *,
        force_write: bool = True,
        settle_sec: float = 0.0,
        prime_sec: float = 0.0,
    ) -> dict[str, Any]:
        """安全下发完整灯光快照；失败时无损回滚内存模式，防止状态被污染。"""
        prev_mode = studio["mode"]
        target_mode = snap["mode"]
        if target_mode == "breathe":
            studio["mode"] = "off"
        try:
            return await _apply_studio_patch(
                StudioModeReq(
                    mode=target_mode,
                    all_off=(target_mode == "off" and not snap["ambient_enabled"] and not snap["side_enabled"]),
                    color_index=int(snap.get("color_index", studio["color_index"])),
                    brightness=int(snap["brightness"]),
                    speed=int(snap["speed"]),
                    ambient_enabled=bool(snap["ambient_enabled"]),
                    side_enabled=bool(snap["side_enabled"]),
                ),
                force_write=force_write,
                settle_sec=settle_sec,
                prime_sec=prime_sec,
            )
        except Exception:
            studio["mode"] = prev_mode
            raise

    async def _ensure_boot_default(conn: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """每次软件启动后首次连上键盘时，固定应用「9 色呼吸(100%/2档) + 开 RGB 电量常亮 + 关侧灯」。"""
        nonlocal boot_default_applied, studio_initialized, last_conn_summary
        async with boot_lock:
            if boot_default_applied:
                return None
            boot_snap = {
                "mode": "breathe",
                "color_index": int(studio["color_index"]),
                "brightness": BRIGHTNESS_MAX,
                "speed": 1,
                "ambient_enabled": True,
                "side_enabled": False,
            }
            res = await _apply_snapshot(
                boot_snap,
                force_write=True,
                prime_sec=wired_prime_sec,
            )
            boot_default_applied = True
            studio_initialized = True
            if conn is not None:
                last_conn_summary = dict(conn)
                studio["battery_tier"] = _resolve_battery_tier(conn)
            breathe_wake.set()
            return res

    async def _restore_runtime_state_on_reconnect(*, is_wired_replug: bool = False) -> None:
        """运行中途休眠唤醒或换线重连时，保留用户当前软件状态并恢复硬件显示。"""
        nonlocal pre_sleep_snapshot
        settle = wired_replug_settle_sec if is_wired_replug else 0.0
        prime = wired_prime_sec if is_wired_replug else 0.0
        if pre_sleep_snapshot is not None:
            await _apply_snapshot(pre_sleep_snapshot, force_write=True, settle_sec=settle, prime_sec=prime)
            pre_sleep_snapshot = None
            return
        if not studio_initialized:
            return
        cur_snap = {
            "mode": studio["mode"],
            "color_index": int(studio["color_index"]),
            "brightness": int(studio["brightness"]),
            "speed": int(studio["speed"]),
            "ambient_enabled": bool(studio["ambient_enabled"]),
            "side_enabled": bool(studio["side_enabled"]),
        }
        await _apply_snapshot(cur_snap, force_write=True, settle_sec=settle, prime_sec=prime)

    async def status_watcher() -> None:
        """事件驱动双模监控：USB 热插拔 0ms 瞬时唤醒，稳态 30s/60s 低开销巡检，零空转。"""
        nonlocal last_conn_summary
        last_sig: tuple[Any, ...] | None = None
        last_tier: str | None = None
        last_err_msg: str | None = None
        was_online = False
        prev_mode: str | None = None
        last_connect_seq = 0
        backoff = 2.0
        while True:
            # 在探测前先 clear，防止探测窗口期内到来的热插拔事件丢失
            device_event.clear()
            try:
                conn = await asyncio.to_thread(device.get_connection_summary, True)
                last_conn_summary = dict(conn)
                tier = _resolve_battery_tier(conn)
                studio["battery_tier"] = tier
                online = bool(conn.get("online"))
                cur_mode = conn.get("mode")
                cur_seq = int(getattr(device, "_connect_seq", 0))

                if online:
                    if system_inactive:
                        # 睡眠/息屏/锁屏期间禁止任何开机亮灯或重连恢复，若发生重连/充满电状态跳变则强制补发熄灯
                        if (not was_online) or (prev_mode is not None and cur_mode != prev_mode) or (cur_seq != last_connect_seq):
                            async with flash_guard():
                                await asyncio.to_thread(
                                    device.update_lighting_and_settings, force_write=True, effect_hw=0, ambient_mode=0, side_mode=0
                                )
                        last_connect_seq = cur_seq
                        last_tier = tier["tier"]
                    elif not boot_default_applied:
                        await asyncio.to_thread(device.read_fast_state, False)
                        await _ensure_boot_default(conn)
                        last_connect_seq = int(getattr(device, "_connect_seq", cur_seq))
                        last_tier = tier["tier"]
                    elif (
                        (not was_online)
                        or (prev_mode is not None and cur_mode != prev_mode)
                        or (cur_seq != last_connect_seq)
                        or (pre_sleep_snapshot is not None)
                    ):
                        logger.info(
                            "Device reconnected (mode=%s, seq=%d->%d), restoring lighting",
                            cur_mode, last_connect_seq, cur_seq,
                        )
                        await _restore_runtime_state_on_reconnect(is_wired_replug=(cur_mode == "wired"))
                        last_connect_seq = int(getattr(device, "_connect_seq", cur_seq))
                        last_tier = tier["tier"]
                        hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": device._cached_lighting})
                was_online = online
                if online and cur_mode:
                    prev_mode = cur_mode

                sig = (conn["connected"], conn["online"], conn["mode"], conn["battery"])
                if sig != last_sig:
                    last_sig = sig
                    hub.publish({"type": "connection_change", "connection": conn, "studio_light": dict(studio)})
                    notify_tray()
                if online and not system_inactive and tier["tier"] != last_tier:
                    last_tier = tier["tier"]
                    if studio_initialized and studio["ambient_enabled"]:
                        async with flash_guard():
                            lt = await asyncio.to_thread(
                                device.update_lighting_and_settings,
                                ambient_mode=3, ambient_color=tier["hw_color"],
                            )
                            hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": lt})
                last_err_msg = None
            except Exception as exc:
                msg = str(exc)
                if msg != last_err_msg:
                    logger.warning("Status watcher error: %s", exc)
                    last_err_msg = msg

            if pre_sleep_snapshot is not None and not system_inactive:
                wait_timeout = backoff
                backoff = min(8.0, backoff * 2.0)
            elif device._online and device._mode == "wired" and boot_default_applied:
                wait_timeout = 60.0
                backoff = 2.0
            elif device._online and device._mode == "wireless":
                wait_timeout = 30.0
                backoff = 2.0
            else:
                wait_timeout = backoff
                backoff = min(8.0, backoff * 2.0)

            try:
                await asyncio.wait_for(device_event.wait(), timeout=wait_timeout)
            except asyncio.TimeoutError:
                pass

    async def breathe_loop() -> None:
        """零拷贝 20 FPS 20 色清冷系丝滑渐层呼吸引擎（1024 项颜色 LUT + 零空转挂起 + 无线跳过 87 键）。"""
        c_rates = (0.10, 0.16, 0.24, 0.36, 0.52)
        b_rates = (0.55, 0.80, 1.15, 1.60, 2.20)
        c_pos = b_phase = last_ws = 0.0
        loop = asyncio.get_running_loop()
        last_t = loop.time()
        buf = device._rt_buf
        lut_gamma = _COLOR_LUT_GAMMA
        lut_raw = _COLOR_LUT_RAW
        lut_scale = _COLOR_LUT_SIZE / float(_BREATHE_COUNT)
        lut_mask = _COLOR_LUT_MASK
        logged_stream_active = False

        while True:
            if (
                not studio_initialized
                or stream_paused
                or system_inactive
                or studio["mode"] != "breathe"
                or studio["brightness"] <= 0
            ):
                logged_stream_active = False
                breathe_wake.clear()
                await breathe_wake.wait()
                last_t = loop.time()
                continue

            now = loop.time()
            dt = max(0.005, min(0.2, now - last_t))
            last_t = now
            sp = max(0, min(SPEED_MAX, int(studio["speed"])))
            scale = (0.68 + 0.32 * math.sin(b_phase)) * (int(studio["brightness"]) / float(BRIGHTNESS_MAX))
            c_pos = (c_pos + dt * c_rates[sp]) % float(_BREATHE_COUNT)
            b_phase += dt * b_rates[sp]

            base_idx = int(c_pos * lut_scale) & lut_mask
            cr, cg, cb = lut_gamma[(base_idx + _CENTER_LUT_OFF) & lut_mask]
            center = (int(cr * scale), int(cg * scale), int(cb * scale))

            # 冷静期与离线期直接剪枝，避免无谓的 20 FPS 线程池调度
            if hasattr(device, "is_realtime_ready") and not device.is_realtime_ready():
                logged_stream_active = False
                await asyncio.sleep(0.05)
                continue

            # 2.4G 无线仅发送整盘单色帧，彻底跳过 87 键缓冲填充循环
            if device._mode != "wireless":
                # 原地写入预分配的 520B 缓冲区，零对象分配与零三角函数运算
                for off, k_off in _KEY_LUT_OFFSETS:
                    gr, gg, gb = lut_gamma[(base_idx + k_off) & lut_mask]
                    buf[off] = int(gr * scale)
                    buf[off + 1] = int(gg * scale)
                    buf[off + 2] = int(gb * scale)

            sent_rt = await asyncio.to_thread(device.send_realtime_buffer, center)
            # 线程返回后二次复查：若期间已进入 flash_guard 或切离呼吸模式，严禁广播过期帧
            if stream_paused or system_inactive or studio["mode"] != "breathe" or studio["brightness"] <= 0:
                logged_stream_active = False
                continue

            if sent_rt and not logged_stream_active:
                logged_stream_active = True
                logger.info("Realtime breathe stream active (mode=%s)", device._mode)

            if hub.has_clients and now - last_ws >= 0.25:
                last_ws = now
                left_hex = _rgb_hex(lut_raw[base_idx])
                right_hex = _rgb_hex(lut_raw[(base_idx + _RIGHT_LUT_OFF) & lut_mask])
                live_idx = int(round(c_pos)) % _BREATHE_COUNT
                last_breathe_live["live_left_hex"] = left_hex
                last_breathe_live["live_right_hex"] = right_hex
                last_breathe_live["live_color_index"] = live_idx
                studio["live_left_hex"] = left_hex
                studio["live_right_hex"] = right_hex
                studio["live_color_index"] = live_idx
                # 仅推送轻量实时色字段，绝不覆盖前端模式/开关等业务状态，根治切模式闪回竞态
                hub.publish({"type": "studio_frame", "live": dict(last_breathe_live)})

            await asyncio.sleep(0.05)

    async def handle_system_inactive(inactive: bool) -> None:
        """系统睡眠 / 息屏 / 锁屏时自动熄灭全部灯光并暂停推流；亮屏解锁后恢复睡前灯效。"""
        nonlocal system_inactive, pre_sleep_snapshot
        if inactive:
            if system_inactive:
                return
            system_inactive = True
            if studio_initialized:
                pre_sleep_snapshot = {
                    "mode": studio["mode"],
                    "color_index": int(studio["color_index"]),
                    "brightness": int(studio["brightness"]),
                    "speed": int(studio["speed"]),
                    "ambient_enabled": bool(studio["ambient_enabled"]),
                    "side_enabled": bool(studio["side_enabled"]),
                }
            else:
                pre_sleep_snapshot = None
            try:
                async with flash_guard():
                    if device._online:
                        lt = await asyncio.to_thread(
                            device.update_lighting_and_settings, effect_hw=0, ambient_mode=0, side_mode=0
                        )
                        hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": lt})
            except Exception as exc:
                logger.warning("Sleep light-off failed: %s", exc)
        else:
            if not system_inactive:
                return
            system_inactive = False
            snap = pre_sleep_snapshot
            try:
                if snap is not None:
                    await _apply_snapshot(snap, force_write=True, prime_sec=wired_prime_sec)
                    pre_sleep_snapshot = None
                elif not boot_default_applied and device._online:
                    await _ensure_boot_default()
            except Exception as exc:
                logger.warning("Wake light-restore failed: %s", exc)
                if pre_sleep_snapshot is not None:
                    device_event.set()
            finally:
                breathe_wake.set()

    def _on_power_inactive(inactive: bool) -> None:
        loop = hub._loop
        if loop and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(handle_system_inactive(inactive), loop)

    def _on_device_change() -> None:
        loop = hub._loop
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(device_event.set)

    power_monitor = PowerStateMonitor(
        on_inactive_change=_on_power_inactive,
        on_device_change=_on_device_change,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        hub.attach(asyncio.get_running_loop())
        if not start_minimized:
            key_listener.start()
        if enable_power_monitor:
            power_monitor.start()
        tasks.extend([asyncio.create_task(status_watcher()), asyncio.create_task(breathe_loop())])
        try:
            yield
        finally:
            power_monitor.stop()
            for t in tasks:
                t.cancel()
            key_listener.stop()
            device.close()

    app = FastAPI(title="AULA F87 Pro Studio", lifespan=lifespan)
    app.state.handle_system_inactive = handle_system_inactive
    app.state.notify_device_change = _on_device_change
    app.state.session_token = token
    app.state.is_mock = mock_enabled
    app.state.get_tray_snapshot = get_tray_snapshot
    app.state.on_quit_request = on_quit_request
    # 仅允许本机前端来源，阻止任意外部网页跨站调用本地硬件驱动 API
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(_BodySizeLimitMiddleware, max_bytes=_MAX_REQUEST_BODY_BYTES)

    @app.middleware("http")
    async def verify_local_session(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS") or "/export" in request.url.path:
            origin = request.headers.get("origin")
            if origin and origin not in origins:
                return JSONResponse({"detail": "未授权的本地请求"}, status_code=403)
            req_token = request.headers.get("x-studio-token") or ""
            if not secrets.compare_digest(req_token, token):
                return JSONResponse({"detail": "未授权的本地请求"}, status_code=403)
        return await call_next(request)

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
        return {
            "ok": True,
            "mock": mock_enabled,
            "device_online": bool(getattr(device, "_online", False)),
            "mode": getattr(device, "_mode", None),
        }

    @app.get("/api/meta")
    def get_meta() -> dict[str, Any]:
        return {
            "device_name": "AULA F87 Pro",
            "mock": mock_enabled,
            "keys": [k.to_dict() for k in F87_KEYS],
            "sleep_options": SLEEP_OPTIONS,
            "os_modes": OS_MODES,
            "brightness_max": BRIGHTNESS_MAX,
            "speed_max": SPEED_MAX,
            "studio_colors": [{k: v for k, v in p.items() if k != "rgb"} for p in NINE_COLOR_PRESETS],
            "breathe_colors": [{k: v for k, v in p.items() if k != "rgb"} for p in BREATHE_COLOR_PRESETS],
            "hid_keys": {str(k): v for k, v in HID_KEY_NAMES.items() if k != 0},
            "consumer_actions": CONSUMER_ACTIONS,
            "shortcut_presets": SHORTCUT_PRESETS,
            "mouse_actions": MOUSE_ACTIONS,
        }

    @app.get("/api/state")
    async def get_state(refresh: bool = False) -> dict[str, Any]:
        nonlocal last_conn_summary
        try:
            state = await asyncio.to_thread(device.read_fast_state, refresh)
            conn = state.get("connection") or {}
            last_conn_summary = dict(conn)
            studio["battery_tier"] = _resolve_battery_tier(conn)
            if conn.get("online") and state.get("lighting"):
                if not boot_default_applied:
                    res = await _ensure_boot_default(conn)
                    if res and res.get("lighting"):
                        state["lighting"] = res["lighting"]
                elif not studio_initialized:
                    _sync_studio_from_lighting(state["lighting"], conn)
            profiles.ensure_default({**state, "studio_light": dict(studio)})
            notify_tray()
            return {
                **state,
                "profiles": _brief_profiles(),
                "active_profile_id": profiles.get_active_id(),
                "autostart": _get_autostart_state(),
                "studio_light": dict(studio),
            }
        except DeviceError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/keymaps")
    async def get_keymaps(refresh: bool = False) -> dict[str, Any]:
        try:
            # 缓存命中直接零锁返回；真正读设备时暂停 0x88 实时呼吸流，防 2.4G 无线通道抢占超时
            if not refresh and getattr(device, "_cached_keymaps", None) is not None:
                return {"keymaps": device._cached_keymaps}
            async with flash_guard():
                return {"keymaps": await asyncio.to_thread(device.read_keymaps, refresh)}
        except DeviceError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/lighting")
    async def patch_lighting(req: LightingPatchReq) -> dict[str, Any]:
        try:
            kw = req.model_dump(exclude_none=True)
            async with flash_guard():
                if kw.get("effect_hw") == 0:
                    studio["mode"] = "off"
                lt = await asyncio.to_thread(device.update_lighting_and_settings, **kw)
            breathe_wake.set()
            notify_tray()
            hub.publish({"type": "lighting_updated", "lighting": lt, "studio_light": dict(studio)})
            return {"ok": True, "lighting": lt, "studio_light": dict(studio)}
        except (DeviceError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def _apply_studio_patch(
        req: StudioModeReq,
        *,
        force_write: bool = False,
        settle_sec: float = 0.0,
        prime_sec: float = 0.0,
    ) -> dict[str, Any]:
        """核心三灯独立控制逻辑：主背光、方向键 RGB 氛围灯、机身侧灯互不干扰。"""
        nonlocal studio_initialized, last_conn_summary
        async with flash_guard():
            prev_studio = dict(studio)
            prev_initialized = studio_initialized
            try:
                if settle_sec > 0:
                    logger.info("Wired settle start (%.2fs)", settle_sec)
                    await asyncio.sleep(settle_sec)
                    logger.info("Wired settle done")
                studio_initialized = True
                if settle_sec == 0 and hasattr(device, "get_fast_connection_summary"):
                    conn = await asyncio.to_thread(device.get_fast_connection_summary)
                else:
                    conn = await asyncio.to_thread(device.get_connection_summary, False)
                last_conn_summary = dict(conn)
                tier = _resolve_battery_tier(conn)
                studio["battery_tier"] = tier

                pm, pbr, psp = studio["mode"], int(studio["brightness"]), int(studio["speed"])
                tm = req.mode if req.mode is not None else pm
                tidx = req.color_index if req.color_index is not None else int(studio["color_index"])
                tbr = req.brightness if req.brightness is not None else pbr
                tsp = req.speed if req.speed is not None else psp
                if tm in ("breathe", "static") and req.mode is not None and tbr == 0:
                    tbr = 4

                # 三灯完全独立：仅当显式 all_off=True 时才一键全灭；普通切模式绝不篡改独立 RGB/侧灯开关
                if req.mode == "off" and req.all_off:
                    _snapshot_active_lights()
                    tamb = False
                    tside = False
                else:
                    tamb = req.ambient_enabled if req.ambient_enabled is not None else bool(studio["ambient_enabled"])
                    tside = req.side_enabled if req.side_enabled is not None else bool(studio["side_enabled"])

                studio.update(color_index=tidx, brightness=tbr, speed=tsp, ambient_enabled=tamb, side_enabled=tside)
                strip_sp = max(1, min(AMBIENT_SPEED_MAX, round(tsp / 2)))
                prev_strip_sp = max(1, min(AMBIENT_SPEED_MAX, round(psp / 2)))
                strip_br = tbr or 4
                preset = NINE_COLOR_PRESETS[tidx]
                pal_slot = _static_palette_slot(tidx)
                lt = device._cached_lighting

                only_toggle = all(v is None for v in (req.mode, req.color_index, req.brightness, req.speed)) and (
                    req.ambient_enabled is not None or req.side_enabled is not None
                )
                if only_toggle:
                    kw: dict[str, Any] = {}
                    if req.ambient_enabled is not None:
                        kw["ambient_mode"] = 3 if tamb else 0
                        if tamb:
                            kw.update(ambient_color=tier["hw_color"], ambient_brightness=strip_br, ambient_speed=strip_sp)
                    if req.side_enabled is not None:
                        kw["side_mode"] = (3 if tm == "static" else 2) if tside else 0
                        if tside:
                            kw.update(side_color=preset["hw_color"] if tm == "static" else 6, side_brightness=strip_br, side_speed=strip_sp)
                    # 保活呼吸底态：统一使用 effect_hw=2，确保有线 0x08 9 色呼吸与独立 RGB/侧灯完美共存
                    if tm == "breathe" and tbr > 0:
                        cur_hw = int((lt or {}).get("effect_hw", 0))
                        cur_br = int((lt or {}).get("brightness", 0))
                        if cur_hw != 2 or cur_br != tbr:
                            kw.update(effect_hw=2, color_index=0, brightness=tbr, speed=tsp)
                    if kw:
                        lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, **kw)
                elif tm == "breathe":
                    studio["mode"] = "breathe"
                    studio.update(last_breathe_live)
                    if pm != "breathe":
                        # 有线首次连接 / 拔插重连 / 亮屏唤醒进入呼吸前，先下发常亮 effect_hw=1 并稳定停留 prime_sec（1.8s），
                        # 让固件完整拉起并点亮独立 RGB / 侧灯，再切回呼吸底态 effect_hw=2，彻底杜绝刚连上不亮问题
                        if conn.get("mode") == "wired" and prime_sec > 0 and (tamb or tside):
                            await asyncio.to_thread(device.ensure_palette_color, 1, pal_slot, preset["hex"])
                            prime_kw = {
                                "effect_hw": 1, "color_index": pal_slot, "brightness": tbr,
                                **_build_strip_kw(
                                    tamb, tside, side_mode_on=3, tier_hw_color=tier["hw_color"],
                                    side_hw_color=preset["hw_color"], strip_br=strip_br, strip_sp=strip_sp,
                                ),
                            }
                            logger.info("Wired prime write effect_hw=1 (hold=%.2fs, amb=%s, side=%s)", prime_sec, tamb, tside)
                            await asyncio.to_thread(device.update_lighting_and_settings, force_write=True, **prime_kw)
                            await asyncio.sleep(prime_sec)
                            logger.info("Wired prime hold done, switching to effect_hw=2")
                        # 呼吸模式统一写入 effect_hw=2 底态，待冷静期后由 0x08/0x88 9 色实时帧接管，三灯完美共存
                        kw = {
                            "effect_hw": 2, "color_index": 0, "brightness": tbr, "speed": tsp,
                            **_build_strip_kw(
                                tamb, tside, side_mode_on=2, tier_hw_color=tier["hw_color"],
                                side_hw_color=6, strip_br=strip_br, strip_sp=strip_sp,
                            ),
                        }
                        lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, **kw)
                        if prime_sec > 0 or force_write:
                            logger.info("Breathe base write effect_hw=2 done (amb_mode=%s, side_mode=%s)", lt.get("ambient_mode") if lt else None, lt.get("side_mode") if lt else None)
                    else:
                        kw = {}
                        if tbr != pbr:
                            kw["brightness"] = tbr
                            if tamb:
                                kw["ambient_brightness"] = strip_br
                            if tside:
                                kw["side_brightness"] = strip_br
                        if strip_sp != prev_strip_sp:
                            if tamb:
                                kw["ambient_speed"] = strip_sp
                            if tside:
                                kw["side_speed"] = strip_sp
                        if req.ambient_enabled is not None:
                            kw["ambient_mode"] = 3 if tamb else 0
                            if tamb:
                                kw.update(ambient_color=tier["hw_color"], ambient_brightness=strip_br, ambient_speed=strip_sp)
                        if req.side_enabled is not None:
                            kw["side_mode"] = 2 if tside else 0
                            if tside:
                                kw.update(side_color=6, side_brightness=strip_br, side_speed=strip_sp)
                        if kw or force_write:
                            lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, **kw)
                elif tm == "static":
                    studio["mode"] = "static"
                    await asyncio.to_thread(device.ensure_palette_color, 1, pal_slot, preset["hex"])
                    kw = {
                        "effect_hw": 1, "color_index": pal_slot, "brightness": tbr,
                        **_build_strip_kw(
                            tamb, tside, side_mode_on=3, tier_hw_color=tier["hw_color"],
                            side_hw_color=preset["hw_color"], strip_br=strip_br, strip_sp=strip_sp,
                        ),
                    }
                    lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, **kw)
                    studio.update(live_left_hex=preset["hex"], live_right_hex=preset["hex"], live_color_index=tidx)
                else:
                    studio["mode"] = "off"
                    if req.all_off:
                        lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, effect_hw=0, ambient_mode=0, side_mode=0)
                    else:
                        # 仅关闭主背光，保留独立 RGB 氛围灯与机身侧灯状态
                        lt = await asyncio.to_thread(device.update_lighting_and_settings, force_write=force_write, effect_hw=0)
            except Exception:
                # 硬件写入异常时原子回滚内存态，杜绝 UI 与真实键盘状态撕裂
                studio.clear()
                studio.update(prev_studio)
                studio_initialized = prev_initialized
                raise

            _snapshot_active_lights()
            breathe_wake.set()
            notify_tray()
            hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": lt})
            return {"ok": True, "studio_light": dict(studio), "lighting": lt}

    @app.post("/api/studio-mode")
    async def set_studio_mode(req: StudioModeReq) -> dict[str, Any]:
        try:
            return await _apply_studio_patch(req)
        except (DeviceError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/tray/toggle-all")
    async def tray_toggle_all() -> dict[str, Any]:
        """托盘一键开关全部灯光：等同于「关闭全部灯光 / 全部恢复」。"""
        try:
            any_on = (studio["mode"] != "off" and int(studio["brightness"]) > 0) or bool(studio["ambient_enabled"]) or bool(studio["side_enabled"])
            if any_on:
                return await _apply_studio_patch(StudioModeReq(mode="off", all_off=True))
            restore_mode = last_all_state.get("mode", "breathe")
            if restore_mode == "off" and not last_all_state.get("ambient_enabled") and not last_all_state.get("side_enabled"):
                restore_mode = "breathe"
            return await _apply_studio_patch(
                StudioModeReq(
                    mode=restore_mode,
                    brightness=max(1, int(last_all_state.get("brightness", 4)) or 4),
                    ambient_enabled=bool(last_all_state.get("ambient_enabled", True)),
                    side_enabled=bool(last_all_state.get("side_enabled", True)),
                )
            )
        except (DeviceError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/keymap")
    async def set_keymap(req: KeymapUpdateReq) -> dict[str, Any]:
        try:
            async with flash_guard():
                return {"ok": True, **(await asyncio.to_thread(device.set_keymap_entries, req.layer, req.updates))}
        except (DeviceError, ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/factory-reset")
    async def factory_reset() -> dict[str, Any]:
        try:
            async with flash_guard():
                st = await asyncio.to_thread(device.factory_reset)
                _sync_studio_from_lighting(st.get("lighting"), st.get("connection"))
            notify_tray()
            hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": st.get("lighting")})
            return {
                "ok": True,
                **st,
                "profiles": _brief_profiles(),
                "active_profile_id": profiles.get_active_id(),
                "autostart": _get_autostart_state(),
                "studio_light": dict(studio),
            }
        except DeviceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _brief_profiles() -> list[dict[str, Any]]:
        return [{"id": p["id"], "name": p["name"], "created_at": p["created_at"], "updated_at": p["updated_at"]} for p in profiles.list_profiles()]

    @app.post("/api/profiles")
    async def create_profile(req: ProfileReq) -> dict[str, Any]:
        try:
            if req.snapshot is not None:
                prof = profiles.create_profile(req.name, req.snapshot, set_active=True, require_all_keys=True)
            else:
                async with flash_guard():
                    full = await asyncio.to_thread(device.read_full_state, False)
                snap = ProfileStore._extract_snapshot({**full, "studio_light": dict(studio)})
                prof = profiles.create_profile(req.name, snap, set_active=True)
        except (DeviceError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        notify_tray()
        return {"ok": True, "profile": prof, "profiles": _brief_profiles(), "active_profile_id": profiles.get_active_id()}

    @app.post("/api/profiles/{pid}/save-current")
    async def save_current_profile(pid: str) -> dict[str, Any]:
        async with flash_guard():
            full = await asyncio.to_thread(device.read_full_state, False)
        snap = ProfileStore._extract_snapshot({**full, "studio_light": dict(studio)})
        try:
            profiles.update_profile_snapshot(pid, snap)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "profiles": _brief_profiles()}

    @app.post("/api/profiles/{pid}/apply")
    async def apply_profile(pid: str) -> dict[str, Any]:
        prof = profiles.get_profile(pid)
        if not prof:
            raise HTTPException(status_code=404, detail="配置档不存在")
        try:
            snap = profiles.sanitize_snapshot(prof.get("snapshot"), require_all_keys=False)
            st_meta = snap.get("studio") if isinstance(snap.get("studio"), dict) else None
            async with flash_guard():
                if (
                    isinstance(st_meta, dict)
                    and isinstance(st_meta.get("color_index"), int)
                    and not isinstance(st_meta.get("color_index"), bool)
                ):
                    cidx = max(0, min(len(NINE_COLOR_PRESETS) - 1, int(st_meta["color_index"])))
                    studio["color_index"] = cidx
                    if st_meta.get("mode") == "static" or (snap.get("lighting") or {}).get("effect_hw") == 1:
                        pal_slot = _static_palette_slot(cidx)
                        await asyncio.to_thread(device.ensure_palette_color, 1, pal_slot, NINE_COLOR_PRESETS[cidx]["hex"])
                        if isinstance(snap.get("lighting"), dict):
                            snap["lighting"] = {**snap["lighting"], "color_index": pal_slot}
                st = await asyncio.to_thread(device.apply_profile_snapshot, snap)
                _sync_studio_from_lighting(st.get("lighting"), st.get("connection"))
                if studio["mode"] == "breathe":
                    studio.update(last_breathe_live)
            profiles.set_active(pid)
            notify_tray()
            hub.publish({"type": "studio_updated", "studio_light": dict(studio), "lighting": st.get("lighting")})
            return {"ok": True, **st, "profiles": _brief_profiles(), "active_profile_id": pid, "autostart": _get_autostart_state(), "studio_light": dict(studio)}
        except (DeviceError, ValueError, TypeError, AttributeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/profiles/{pid}")
    def rename_profile(pid: str, req: ProfileReq) -> dict[str, Any]:
        try:
            profiles.rename_profile(pid, req.name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        notify_tray()
        return {"ok": True, "profiles": _brief_profiles()}

    @app.delete("/api/profiles/{pid}")
    def delete_profile(pid: str) -> dict[str, Any]:
        profiles.delete_profile(pid)
        notify_tray()
        return {"ok": True, "profiles": _brief_profiles(), "active_profile_id": profiles.get_active_id()}

    @app.get("/api/profiles/{pid}/export")
    def export_profile(pid: str) -> dict[str, Any]:
        prof = profiles.get_profile(pid)
        if not prof:
            raise HTTPException(status_code=404, detail="配置档不存在")
        return prof

    @app.post("/api/profiles/import")
    def import_profile(req: ProfileReq) -> dict[str, Any]:
        try:
            profiles.import_profile(req.payload or {})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        notify_tray()
        return {"ok": True, "profiles": _brief_profiles()}

    @app.get("/api/autostart")
    def get_autostart() -> dict[str, Any]:
        return {"ok": True, "enabled": _get_autostart_state()}

    @app.post("/api/autostart")
    def toggle_autostart(req: ToggleReq) -> dict[str, Any]:
        return {"ok": True, "enabled": _set_autostart_state(req.enabled)}

    @app.post("/api/window/show")
    def show_window() -> dict[str, Any]:
        if on_show_window:
            on_show_window()
        return {"ok": True}

    @app.post("/api/window/active")
    def set_window_active(req: ToggleReq) -> dict[str, Any]:
        # 关窗隐藏到托盘时卸载全局按键钩子，开窗时秒级恢复
        if req.enabled:
            key_listener.start()
        else:
            key_listener.stop()
        return {"ok": True}

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket) -> None:
        ws_token = ws.query_params.get("token") or ""
        origin = ws.headers.get("origin")
        if not secrets.compare_digest(ws_token, token) or (origin and origin not in origins):
            await ws.close(code=1008)
            return
        await ws.accept()
        hub._clients.add(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub._clients.discard(ws)

    dist = project_root / "frontend" / "dist"
    if dist.is_dir():
        dist_root = dist.resolve()
        index_path = (dist_root / "index.html").resolve()
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path:
                try:
                    target = (dist_root / full_path).resolve()
                    if target.is_relative_to(dist_root) and target.is_file() and target != index_path:
                        return FileResponse(target)
                except (OSError, ValueError):
                    pass
            html = index_path.read_text(encoding="utf-8")
            meta_tag = f'<meta name="studio-token" content="{token}">'
            if "</head>" in html:
                html = html.replace("</head>", f"  {meta_tag}\n  </head>", 1)
            else:
                html = f"{meta_tag}\n{html}"
            return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})

    return app
