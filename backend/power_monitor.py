"""Windows 电源睡眠、显示器息屏、锁屏与 HID 设备热插拔原生监听器（零第三方依赖，非 Windows 提供无害空实现）。"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable

logger = logging.getLogger("f87.power")

if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes as wt

    WM_POWERBROADCAST = 0x0218
    WM_DEVICECHANGE = 0x0219
    WM_WTSSESSION_CHANGE = 0x02B1
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010

    PBT_APMSUSPEND = 0x0004
    PBT_APMRESUMESUSPEND = 0x0007
    PBT_APMRESUMEAUTOMATIC = 0x0012
    PBT_POWERSETTINGCHANGE = 0x8013

    DBT_DEVNODES_CHANGED = 0x0007
    DBT_DEVICEARRIVAL = 0x8000
    DBT_DEVICEREMOVECOMPLETE = 0x8004
    DBT_DEVTYP_DEVICEINTERFACE = 5

    WTS_SESSION_LOCK = 0x7
    WTS_SESSION_UNLOCK = 0x8
    NOTIFY_FOR_THIS_SESSION = 0
    DEVICE_NOTIFY_WINDOW_HANDLE = 0

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_ulong),
            ("Data2", ctypes.c_ushort),
            ("Data3", ctypes.c_ushort),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class POWERBROADCAST_SETTING(ctypes.Structure):
        _fields_ = [
            ("PowerSetting", GUID),
            ("DataLength", ctypes.c_ulong),
            ("Data", ctypes.c_ubyte * 4),
        ]

    class DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
        _fields_ = [
            ("dbcc_size", wt.DWORD),
            ("dbcc_devicetype", wt.DWORD),
            ("dbcc_reserved", wt.DWORD),
            ("dbcc_classguid", GUID),
            ("dbcc_name", wt.WCHAR * 1),
        ]

    # GUID_CONSOLE_DISPLAY_STATE = {6FE69556-704A-47A0-8F24-C28D936FDA47}
    GUID_CONSOLE_DISPLAY_STATE = GUID(
        0x6FE69556, 0x704A, 0x47A0, (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47)
    )

    # GUID_DEVINTERFACE_HID = {4D1E55B2-F16F-11CF-88CB-001111000030}
    GUID_DEVINTERFACE_HID = GUID(
        0x4D1E55B2, 0xF16F, 0x11CF, (ctypes.c_ubyte * 8)(0x88, 0xCB, 0x00, 0x11, 0x11, 0x00, 0x00, 0x30)
    )

    class PowerStateMonitor:
        """监听系统睡眠、显示器息屏、锁屏与 HID 热插拔事件。"""

        def __init__(
            self,
            on_inactive_change: Callable[[bool], None],
            on_device_change: Callable[[], None] | None = None,
        ) -> None:
            self._on_change = on_inactive_change
            self._on_device_change = on_device_change
            self._thread: threading.Thread | None = None
            self._hwnd: int = 0
            self._stop_event = threading.Event()
            self._suspended = False
            self._display_off = False
            self._locked = False
            self._last_inactive = False
            self._wndproc_ref = None
            self._debounce_lock = threading.Lock()
            self._debounce_timer: threading.Timer | None = None

        def _evaluate(self) -> None:
            inactive = self._suspended or self._display_off or self._locked
            if inactive != self._last_inactive:
                self._last_inactive = inactive
                logger.info(
                    "电源状态变更 -> inactive=%s (suspended=%s, display_off=%s, locked=%s)",
                    inactive, self._suspended, self._display_off, self._locked,
                )
                try:
                    self._on_change(inactive)
                except Exception as exc:
                    logger.warning("电源状态回调执行失败: %s", exc)

        def _emit_device_change(self) -> None:
            if self._stop_event.is_set() or self._on_device_change is None:
                return
            try:
                self._on_device_change()
            except Exception as exc:
                logger.warning("设备热插拔回调执行失败: %s", exc)

        def _schedule_device_change(self) -> None:
            """150ms 节流防抖，避免单次 USB 插拔连续触发多次状态扫描。"""
            if self._on_device_change is None or self._stop_event.is_set():
                return
            with self._debounce_lock:
                if self._debounce_timer is not None:
                    self._debounce_timer.cancel()
                timer = threading.Timer(0.15, self._emit_device_change)
                timer.daemon = True
                timer.start()
                self._debounce_timer = timer

        def _cancel_debounce_timer(self) -> None:
            with self._debounce_lock:
                if self._debounce_timer is not None:
                    self._debounce_timer.cancel()
                    self._debounce_timer = None

        def start(self) -> None:
            if self._thread is not None:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, daemon=True, name="PowerMonitor")
            self._thread.start()

        def stop(self) -> None:
            self._stop_event.set()
            self._cancel_debounce_timer()
            if self._hwnd:
                try:
                    ctypes.windll.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
                except Exception:
                    pass
            self._thread = None

        def _run_loop(self) -> None:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            wtsapi32 = ctypes.windll.wtsapi32

            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

            user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wt.HMODULE
            user32.CreateWindowExW.argtypes = [
                wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
            ]
            user32.CreateWindowExW.restype = wt.HWND
            user32.DestroyWindow.argtypes = [wt.HWND]
            user32.DestroyWindow.restype = wt.BOOL
            user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            user32.PostMessageW.restype = wt.BOOL
            user32.RegisterClassW.argtypes = [ctypes.c_void_p]
            user32.RegisterClassW.restype = wt.ATOM
            user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
            user32.UnregisterClassW.restype = wt.BOOL
            user32.GetMessageW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.UINT]
            user32.GetMessageW.restype = wt.BOOL
            user32.TranslateMessage.argtypes = [ctypes.c_void_p]
            user32.TranslateMessage.restype = wt.BOOL
            user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
            user32.DispatchMessageW.restype = LRESULT
            user32.RegisterDeviceNotificationW.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
            user32.RegisterDeviceNotificationW.restype = wt.HANDLE
            user32.UnregisterDeviceNotification.argtypes = [wt.HANDLE]
            user32.UnregisterDeviceNotification.restype = wt.BOOL
            user32.RegisterPowerSettingNotification.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
            user32.RegisterPowerSettingNotification.restype = wt.HANDLE
            user32.UnregisterPowerSettingNotification.argtypes = [wt.HANDLE]
            user32.UnregisterPowerSettingNotification.restype = wt.BOOL
            wtsapi32.WTSRegisterSessionNotification.argtypes = [wt.HWND, wt.DWORD]
            wtsapi32.WTSRegisterSessionNotification.restype = wt.BOOL
            wtsapi32.WTSUnRegisterSessionNotification.argtypes = [wt.HWND]
            wtsapi32.WTSUnRegisterSessionNotification.restype = wt.BOOL

            def wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
                try:
                    if msg == WM_POWERBROADCAST:
                        if wparam == PBT_APMSUSPEND:
                            self._suspended = True
                            self._evaluate()
                        elif wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                            self._suspended = False
                            self._evaluate()
                        elif wparam == PBT_POWERSETTINGCHANGE and lparam:
                            setting = ctypes.cast(lparam, ctypes.POINTER(POWERBROADCAST_SETTING)).contents
                            if setting.DataLength >= 1:
                                # 0 = 显示器关闭, 1 = 开启, 2 = 变暗
                                self._display_off = (setting.Data[0] == 0)
                                self._evaluate()
                        return 1
                    if msg == WM_DEVICECHANGE:
                        if wparam in (DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE, DBT_DEVNODES_CHANGED):
                            self._schedule_device_change()
                        return 1
                    if msg == WM_WTSSESSION_CHANGE:
                        if wparam == WTS_SESSION_LOCK:
                            self._locked = True
                            self._evaluate()
                        elif wparam == WTS_SESSION_UNLOCK:
                            self._locked = False
                            self._evaluate()
                        return 0
                    if msg == WM_CLOSE:
                        user32.DestroyWindow(hwnd)
                        return 0
                    if msg == WM_DESTROY:
                        user32.PostQuitMessage(0)
                        return 0
                except Exception as exc:
                    logger.warning("PowerMonitor 窗口消息处理异常 (msg=0x%X): %s", msg, exc)
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC(wnd_proc)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wt.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wt.HANDLE),
                    ("hIcon", wt.HANDLE),
                    ("hCursor", wt.HANDLE),
                    ("hbrBackground", wt.HANDLE),
                    ("lpszMenuName", wt.LPCWSTR),
                    ("lpszClassName", wt.LPCWSTR),
                ]

            hinst = kernel32.GetModuleHandleW(None)
            cls_name = "AULA_F87Pro_PowerMonitor"
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, 0, 0, hinst, None)
            if not hwnd:
                logger.warning("创建电源与热插拔监听隐藏窗口失败")
                try:
                    user32.UnregisterClassW(cls_name, hinst)
                except Exception:
                    pass
                return
            self._hwnd = hwnd

            dev_notify = None
            power_notify = None
            try:
                dbi = DEV_BROADCAST_DEVICEINTERFACE_W()
                dbi.dbcc_size = ctypes.sizeof(DEV_BROADCAST_DEVICEINTERFACE_W)
                dbi.dbcc_devicetype = DBT_DEVTYP_DEVICEINTERFACE
                dbi.dbcc_reserved = 0
                dbi.dbcc_classguid = GUID_DEVINTERFACE_HID
                dev_notify = user32.RegisterDeviceNotificationW(
                    hwnd, ctypes.byref(dbi), DEVICE_NOTIFY_WINDOW_HANDLE
                )
                power_notify = user32.RegisterPowerSettingNotification(
                    hwnd, ctypes.byref(GUID_CONSOLE_DISPLAY_STATE), DEVICE_NOTIFY_WINDOW_HANDLE
                )
                wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
            except Exception as exc:
                logger.warning("电源/设备/会话通知注册告警: %s", exc)

            msg = wt.MSG()
            while not self._stop_event.is_set() and user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            self._cancel_debounce_timer()
            try:
                if dev_notify:
                    user32.UnregisterDeviceNotification(dev_notify)
            except Exception:
                pass
            try:
                if power_notify:
                    user32.UnregisterPowerSettingNotification(power_notify)
            except Exception:
                pass
            try:
                wtsapi32.WTSUnRegisterSessionNotification(hwnd)
            except Exception:
                pass
            try:
                user32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass
            self._hwnd = 0
else:
    class PowerStateMonitor:
        """非 Windows 平台的无害空实现。"""

        def __init__(
            self,
            on_inactive_change: Callable[[bool], None],
            on_device_change: Callable[[], None] | None = None,
        ) -> None:
            self._on_change = on_inactive_change
            self._on_device_change = on_device_change

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None
