"""AULA F87 Pro Studio 通用异常定义（无第三方硬件依赖）。"""

from __future__ import annotations


class DeviceError(RuntimeError):
    """设备通信或连接状态异常。"""
