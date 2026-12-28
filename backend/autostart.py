"""Windows 开机自启注册表开关（HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run）。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import winreg
else:
    winreg: Any = None

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "AULA_F87Pro_Studio"


def get_launch_command(project_root: Path) -> str:
    pythonw = project_root / ".venv" / "Scripts" / "pythonw.exe"
    app_py = project_root / "app.py"
    return f'"{pythonw}" -X utf8 "{app_py}" --minimized'


def is_autostart_enabled() -> bool:
    if sys.platform != "win32" or winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_VALUE_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool, project_root: Path) -> bool:
    if sys.platform != "win32" or winreg is None:
        return False
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, get_launch_command(project_root))
        else:
            try:
                winreg.DeleteValue(key, APP_VALUE_NAME)
            except FileNotFoundError:
                pass
    return is_autostart_enabled()
