"""系统托盘常驻控制器（pystray）：实时电量、一键开关灯、调亮度、切配置档、唤起/退出。"""

from __future__ import annotations

import json
import logging
import threading
import urllib.request
from typing import TYPE_CHECKING, Any, Callable

import pystray
from PIL import Image, ImageDraw

from .profiles import ProfileStore

if TYPE_CHECKING:
    from .hid_transport import F87DeviceManager

logger = logging.getLogger("f87.tray")


def create_tray_icon_image(connected: bool = True) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 8, 60, 56], radius=12, fill=(24, 24, 27, 255) if connected else (113, 113, 122, 255))
    d.rounded_rectangle([9, 12, 55, 48], radius=8, fill=(250, 250, 250, 255) if connected else (228, 228, 231, 255))
    accent = (14, 165, 233, 255) if connected else (161, 161, 170, 255)
    key = (24, 24, 27, 255)
    for box, col in (([14, 18, 22, 24], accent), ([25, 18, 33, 24], key), ([36, 18, 44, 24], key),
                     ([46, 18, 50, 24], key), ([14, 28, 24, 34], key), ([27, 28, 37, 34], key),
                     ([40, 28, 50, 34], key), ([18, 38, 46, 43], key)):
        d.rounded_rectangle(box, radius=2, fill=col)
    return img


class TrayController:
    def __init__(
        self,
        device: F87DeviceManager,
        profiles: ProfileStore,
        on_show_window: Callable[[], None],
        on_quit: Callable[[], None],
        api_base: str = "http://127.0.0.1:18787",
        get_snapshot: Callable[[], dict[str, Any]] | None = None,
        session_token: str = "",
    ) -> None:
        self.device, self.profiles, self.on_show_window, self.on_quit = device, profiles, on_show_window, on_quit
        self.api_base = api_base.rstrip("/")
        self._get_snapshot = get_snapshot
        self.session_token = session_token
        self._icon_online = create_tray_icon_image(True)
        self._icon_offline = create_tray_icon_image(False)
        self._icon: pystray.Icon | None = None

    def _read_snapshot(self) -> dict[str, Any]:
        if self._get_snapshot is not None:
            try:
                return self._get_snapshot()
            except Exception:
                pass
        c = self.device.get_connection_summary()
        return {"connection": c, "battery_tier": None, "profiles": None, "active_profile_id": None}

    def _post_api(self, path: str, payload: dict[str, Any] | None = None) -> None:
        body = json.dumps(payload or {}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.session_token:
            headers["X-Studio-Token"] = self.session_token
        req = urllib.request.Request(
            f"{self.api_base}{path}",
            data=body,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            resp.read()

    def _status_text(self, _item=None) -> str:
        c = self._read_snapshot().get("connection") or {}
        if not c.get("connected"):
            return "状态：未连接键盘"
        if not c.get("online"):
            return "状态：2.4G 已休眠（按键唤醒）"
        return f"状态：{c.get('mode_label', '已连接')}"

    def _battery_text(self, _item=None) -> str:
        snap = self._read_snapshot()
        c = snap.get("connection") or {}
        if not c.get("connected"):
            return "实时电量：未连接键盘"
        if not c.get("online"):
            return "实时电量：2.4G 已休眠"
        tier = snap.get("battery_tier")
        if c.get("mode") == "wired" or c.get("battery") is None:
            if isinstance(tier, dict) and tier.get("desc"):
                return f"实时电量：{tier['desc']}"
            return "实时电量：USB-C 供电中（暖白常亮）"
        b = int(c["battery"])
        tag = "低电量 · 浅粉红常亮" if b < 30 else ("浅绿常亮" if b <= 80 else "暖白常亮")
        return f"实时电量：{b}%（{tag}）"

    def _bg(self, fn: Callable[[], None]) -> None:
        def job():
            try:
                fn()
                self.refresh()
            except Exception as exc:
                logger.warning("托盘操作失败: %s", exc)
        threading.Thread(target=job, daemon=True).start()

    def _toggle_backlight(self) -> None:
        # 经由服务端统一状态机执行，受 flash_lock 保护且同步前端与呼吸引擎
        self._bg(lambda: self._post_api("/api/tray/toggle-all"))

    def _set_brightness(self, level: int) -> None:
        self._bg(lambda: self._post_api("/api/studio-mode", {"brightness": level}))

    def _make_profile_action(self, pid: str):
        def _act(_i, _it):
            self._bg(lambda: self._post_api(f"/api/profiles/{pid}/apply"))
        return _act

    def _make_profile_checked(self, pid: str, active_id: str | None):
        return lambda _it: pid == active_id

    def _build_menu(self, snap: dict[str, Any] | None = None) -> pystray.Menu:
        s = snap if snap is not None else self._read_snapshot()
        active_id = s.get("active_profile_id") if s.get("profiles") is not None else self.profiles.get_active_id()
        prof_list = s.get("profiles") if s.get("profiles") is not None else self.profiles.list_profiles()
        profs = [
            pystray.MenuItem(p["name"], self._make_profile_action(p["id"]), checked=self._make_profile_checked(p["id"], active_id), radio=True)
            for p in prof_list
        ] or [pystray.MenuItem("暂无本地配置档", None, enabled=False)]
        br_menu = pystray.Menu(*(
            pystray.MenuItem(lb, (lambda lv: lambda _i, _it: self._set_brightness(lv))(lv))
            for lv, lb in ((0, "关闭背光 (0%)"), (1, "低亮 (25%)"), (2, "中亮 (50%)"), (3, "高亮 (75%)"), (4, "最亮 (100%)"))
        ))
        return pystray.Menu(
            pystray.MenuItem("打开 F87 Pro 工作台", lambda _i, _it: self.on_show_window(), default=True),
            pystray.MenuItem(self._status_text, None, enabled=False),
            pystray.MenuItem(self._battery_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("一键开关全部灯光", lambda _i, _it: self._toggle_backlight()),
            pystray.MenuItem("调节背光亮度", br_menu),
            pystray.MenuItem("切换配置档", pystray.Menu(*profs)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("彻底退出", lambda _i, _it: (self.stop(), self.on_quit())),
        )

    def start(self) -> None:
        snap = self._read_snapshot()
        c = snap.get("connection") or {}
        is_online = bool(c.get("connected") and c.get("online"))
        icon_img = self._icon_online if is_online else self._icon_offline
        self._icon = pystray.Icon(
            "AULA_F87Pro_Studio",
            icon_img,
            f"AULA F87 Pro Studio\n{self._battery_text()}",
            self._build_menu(snap),
        )
        threading.Thread(target=self._icon.run, daemon=True, name="TrayThread").start()

    def refresh(self) -> None:
        if self._icon is None:
            return
        try:
            snap = self._read_snapshot()
            c = snap.get("connection") or {}
            is_online = bool(c.get("connected") and c.get("online"))
            self._icon.icon = self._icon_online if is_online else self._icon_offline
            self._icon.title = f"AULA F87 Pro Studio\n{self._battery_text()}"
            self._icon.menu = self._build_menu(snap)
            self._icon.update_menu()
        except Exception:
            pass

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
