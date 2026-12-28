"""AULA F87 Pro 双模（有线 258A:010C / 2.4G 3554:FA09）极速线程安全 HID 传输层。"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from .errors import DeviceError
from .keycodes import decode_slot, encode_slot
from .layout import F87_KEYS, KEY_BY_MATRIX
from .protocol import (
    C_CMD_KEYMAP, C_CMD_LED, C_CMD_PALETTE, C_CMD_RESET,
    C_READ_FLAG, C_REPORT_LEN, KEYMAP_BYTES, LED_BLOCK_LEN, LED_MAGIC,
    PALETTE_LEN, W_CMD_KEYMAP, W_CMD_LED,
    W_CMD_ONLINE, W_CMD_PALETTE, W_CMD_RESET, W_CMD_STATUS, W_READ_FLAG,
    WIRED_PID, WIRED_REALTIME_HEADER, WIRED_USAGE_PAGE, WIRED_VID,
    WIRELESS_PID, WIRELESS_USAGE_PAGE, WIRELESS_VID,
    assert_safe_wired_packet, assert_safe_wireless_packet,
    build_wireless_realtime_solid,
    parse_led_block, parse_palette, patch_led_block, patch_palette,
    sign_keymap, validate_led_block, wired_build_packets, wired_parse_reply,
    wireless_parse_packet, wireless_read_request, wireless_split_write,
)

logger = logging.getLogger("f87.hid")


class _LazyHidModule:
    """延迟加载 hidapi，保证未调用真机 HID 接口（如 --mock 模式）时零 hidapi 依赖。"""

    def __init__(self) -> None:
        self._mod: Any = None

    def _ensure(self) -> Any:
        if self._mod is None:
            try:
                import hid as real_hid
            except ImportError as exc:
                raise DeviceError(
                    "未安装 hidapi 依赖，无法访问真实 HID 设备（无硬件预览请使用 --mock 模式）"
                ) from exc
            self._mod = real_hid
        return self._mod

    def enumerate(self, *args: Any, **kwargs: Any) -> Any:
        return self._ensure().enumerate(*args, **kwargs)

    def device(self, *args: Any, **kwargs: Any) -> Any:
        return self._ensure().device(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ensure(), name)


hid = _LazyHidModule()


class F87DeviceManager:
    """双模自动连接、按需懒加载、零拷贝实时帧缓冲与 Flash 写冷静期护栏。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dev: Any = None
        self._mode: str | None = None
        self._path: bytes | None = None
        self._online = False
        self._connect_seq = 0
        self._battery: int | None = None
        self._last_error: str | None = None

        self._raw_led: bytes | None = None
        self._raw_palette: bytes | None = None
        self._raw_keymaps: dict[int, bytes] = {}
        self._cached_lighting: dict[str, Any] | None = None
        self._cached_palettes: dict[str, list[str]] | None = None
        self._cached_keymaps: dict[str, dict[str, Any]] | None = None

        # 预分配 520B 有线纯 RAM 实时帧缓冲区（零拷贝原地更新）
        self._rt_buf = bytearray(C_REPORT_LEN)
        self._rt_buf[:8] = WIRED_REALTIME_HEADER
        self._flash_busy_until = 0.0
        self._rt_fail_count = 0
        self._rt_backoff_until = 0.0
        self._last_battery_ts = 0.0

    @staticmethod
    def _wired_sort_key(d: dict[str, Any]) -> tuple[int, str]:
        p = str(d.get("path", b"")).lower()
        # 真机实测 Col06 为 520B Feature Report 真接口，优先探测；其余按后缀降序兜底
        if "col06" in p:
            return (0, p)
        return (1, p)

    @classmethod
    def scan_candidate_endpoints(cls) -> list[tuple[str, dict[str, Any]]]:
        wired_list: list[dict[str, Any]] = []
        wireless_list: list[dict[str, Any]] = []
        # 仅枚举目标 VID/PID，避免全系统 USB 树遍历开销（实测 ~60ms）
        for d in hid.enumerate(WIRED_VID, WIRED_PID):
            if d["usage_page"] == WIRED_USAGE_PAGE:
                wired_list.append(d)
        for d in hid.enumerate(WIRELESS_VID, WIRELESS_PID):
            if d["usage_page"] == WIRELESS_USAGE_PAGE:
                wireless_list.append(d)
        wired_list.sort(key=cls._wired_sort_key)
        candidates: list[tuple[str, dict[str, Any]]] = [("wired", d) for d in wired_list]
        candidates.extend(("wireless", d) for d in wireless_list)
        return candidates

    @classmethod
    def scan_endpoints(cls) -> tuple[str | None, dict[str, Any] | None]:
        cands = cls.scan_candidate_endpoints()
        return cands[0] if cands else (None, None)

    def close(self) -> None:
        with self._lock:
            if self._dev is not None:
                try:
                    self._dev.close()
                except Exception:
                    pass
                self._dev = None
            self._mode = self._path = None
            self._online = False

    def _probe_wired_handle(self, h: Any) -> bytes | None:
        """向有线 0xFF00 候选句柄发送只读 LED 块探针，确认其为支持 520B Feature Report 的真接口。"""
        req_cmd = C_CMD_LED | C_READ_FLAG
        pkt = wired_build_packets(req_cmd, 0, LED_BLOCK_LEN, None)[0]
        assert_safe_wired_packet(pkt)
        for _ in range(2):
            try:
                h.send_feature_report(pkt)
                time.sleep(0.025)
                resp = bytes(h.get_feature_report(0x06, C_REPORT_LEN))
                parsed = wired_parse_reply(resp, req_cmd, 0, LED_BLOCK_LEN)
                if parsed and validate_led_block(parsed):
                    return parsed
            except Exception:
                time.sleep(0.03)
        return None

    def _reset_channel_caches(self) -> None:
        """双模切换通道后重置退避计数与跨通道缓存，确保新通道状态干净一致。"""
        self._rt_fail_count = 0
        self._rt_backoff_until = 0.0
        self._last_battery_ts = 0.0
        self._raw_led = None
        self._raw_palette = None
        self._cached_palettes = None
        self._raw_keymaps.clear()
        self._cached_keymaps = None

    def ensure_connected(self, force_scan: bool = False) -> str:
        with self._lock:
            # 句柄健康且不要求重扫描时直接复用，零 hid.enumerate() 轮询开销
            if not force_scan and self._dev is not None and self._mode is not None:
                return self._mode
            candidates = self.scan_candidate_endpoints()
            if not candidates:
                self.close()
                self._last_error = "未检测到 AULA F87 Pro（请插上 Type-C 有线或 2.4G 接收器）"
                raise DeviceError(self._last_error)

            # 若当前已是有线且在线，且该有线路径仍在枚举列表中：
            # 发一次只读探针验证旧句柄仍存活（避免极速拔插同一 USB 口复用已失效句柄漏掉重连恢复）
            if self._dev is not None and self._online and self._mode == "wired" and any(
                m == "wired" and info["path"] == self._path for m, info in candidates
            ):
                probed_alive = self._probe_wired_handle(self._dev)
                if probed_alive is not None:
                    self._raw_led = probed_alive
                    self._cached_lighting = parse_led_block(probed_alive)
                    return "wired"

            # 若当前已是无线且完全没有有线设备出现，复用现有无线句柄
            has_wired = any(m == "wired" for m, _ in candidates)
            if self._dev is not None and self._mode == "wireless" and not has_wired and any(
                m == "wireless" and info["path"] == self._path for m, info in candidates
            ):
                return "wireless"

            # 若已有无线句柄且检测到有线接口出现：先试探握手有线，成功才切换，失败保留无线
            prev_mode = self._mode
            last_exc: Exception | None = None
            for mode, info in candidates:
                if self._dev is not None and self._mode == mode and self._path == info["path"]:
                    return mode
                h = hid.device()
                try:
                    h.open_path(info["path"])
                    if mode == "wireless":
                        h.set_nonblocking(1)
                        probed = None
                    else:
                        probed = self._probe_wired_handle(h)
                        if probed is None:
                            h.close()
                            continue
                    # 仅当新句柄真正可用后才关闭旧句柄，做到切换零空窗
                    if self._dev is not None:
                        try:
                            self._dev.close()
                        except Exception:
                            pass
                    if prev_mode != mode:
                        self._reset_channel_caches()
                    if probed is not None:
                        self._raw_led = probed
                        self._cached_lighting = parse_led_block(probed)
                    if mode == "wired":
                        # 有线刚建立连接（首次上电或拔插重连）：立刻挂起 3.0s 冷静期，
                        # 覆盖上电稳态等待窗口，彻底阻止 breathe_loop 抢跑发出 0x08 实时帧
                        self._mark_flash_busy(3.0)
                    self._connect_seq += 1
                    self._dev, self._mode, self._path, self._last_error = h, mode, info["path"], None
                    logger.info("Connected AULA F87 Pro via %s (%s, seq=%d)", mode, info["path"], self._connect_seq)
                    return mode
                except Exception as exc:
                    last_exc = exc
                    try:
                        h.close()
                    except Exception:
                        pass
            self.close()
            self._last_error = f"无法打开或握手 HID 接口（请确认已关闭 OemDrv / Aula Hub）: {last_exc}"
            raise DeviceError(self._last_error)

    def _mark_flash_busy(self, cooldown: float = 0.65) -> None:
        self._flash_busy_until = max(self._flash_busy_until, time.monotonic() + cooldown)

    def wait_idle(self, timeout: float = 1.5) -> bool:
        """在给定超时内等待设备事务锁空闲且 Flash 写入冷静期结束，供优雅退出调用。"""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            if self._lock.acquire(blocking=False):
                try:
                    busy_until = self._flash_busy_until
                finally:
                    self._lock.release()
                if time.monotonic() >= busy_until:
                    return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)

    # ---- 无线 20B 收发 ----

    def _w_drain(self) -> None:
        assert self._dev is not None
        for _ in range(64):
            if not self._dev.read(64):
                break

    def _w_online(self) -> bool:
        assert self._dev is not None
        req = wireless_read_request(W_CMD_ONLINE, 0, False)
        assert_safe_wireless_packet(req)
        try:
            self._w_drain()
            self._dev.write(req)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.6:
                r = self._dev.read(64)
                if not r:
                    time.sleep(0.004)
                    continue
                pkt = wireless_parse_packet(r)
                if pkt and pkt.cmd == W_CMD_ONLINE and not pkt.error and pkt.data:
                    return pkt.data[0] == 1
            return False
        except OSError:
            self.close()
            return False

    def _w_read(self, cmd: int, sub: int = 0, timeout: float = 1.6, retries: int = 2) -> bytes:
        assert self._dev is not None
        exp = cmd | W_READ_FLAG
        req = wireless_read_request(cmd, sub, True)
        assert_safe_wireless_packet(req)
        try:
            for _ in range(retries + 1):
                self._w_drain()
                self._dev.write(req)
                chunks: dict[int, bytes] = {}
                total = None
                t0 = time.monotonic()
                while time.monotonic() - t0 < timeout:
                    r = self._dev.read(64)
                    if not r:
                        time.sleep(0.003)
                        continue
                    pkt = wireless_parse_packet(r)
                    if not pkt or pkt.cmd != exp or pkt.error:
                        continue
                    total = pkt.total
                    chunks[pkt.index] = pkt.data
                    if total and len(chunks) >= total:
                        return b"".join(chunks[i] for i in range(total))
        except OSError as exc:
            self.close()
            raise DeviceError(f"2.4G 读取异常 (cmd=0x{cmd:02X}, sub={sub}): {exc}") from exc
        raise DeviceError(f"2.4G 读取超时 (cmd=0x{cmd:02X}, sub={sub})")

    def _w_write(self, cmd: int, sub: int, data: bytes, ack: bool = True) -> None:
        assert self._dev is not None
        try:
            for pkt in wireless_split_write(cmd, sub, data):
                assert_safe_wireless_packet(pkt)
                ok = False
                for _ in range(3):
                    self._w_drain()
                    self._dev.write(pkt)
                    if not ack:
                        ok = True
                        break
                    t0 = time.monotonic()
                    while time.monotonic() - t0 < 0.35:
                        r = self._dev.read(64)
                        if not r:
                            time.sleep(0.003)
                            continue
                        rep = wireless_parse_packet(r)
                        if rep and rep.cmd == cmd and rep.index == pkt[3] and not rep.error:
                            ok = True
                            break
                    if ok:
                        break
                    time.sleep(0.025)
                if not ok:
                    raise DeviceError(f"2.4G 写入无确认 (cmd=0x{cmd:02X}, idx={pkt[3]})")
                time.sleep(0.015)
        except OSError as exc:
            self.close()
            raise DeviceError(f"2.4G 写入异常 (cmd=0x{cmd:02X}, sub={sub}): {exc}") from exc

    # ---- 有线 520B Feature Report 收发 ----

    def _c_read(self, cmd: int, sub: int, length: int) -> bytes:
        assert self._dev is not None
        req_cmd = cmd | C_READ_FLAG
        out = bytearray()
        for pkt in wired_build_packets(req_cmd, sub, length, None):
            assert_safe_wired_packet(pkt)
            plen = int.from_bytes(pkt[6:8], "little")
            ok = False
            last_err: Exception | None = None
            for _ in range(3):
                try:
                    self._dev.send_feature_report(pkt)
                    time.sleep(0.025)
                    resp = bytes(self._dev.get_feature_report(0x06, C_REPORT_LEN))
                    parsed = wired_parse_reply(resp, req_cmd, sub, plen)
                    if parsed is not None:
                        out.extend(parsed)
                        ok = True
                        break
                except OSError as exc:
                    last_err = exc
                time.sleep(0.05)
            if not ok:
                self.close()
                raise DeviceError(f"有线读取失败 (cmd=0x{cmd:02X}, sub={sub}): {last_err or '无响应'}")
        return bytes(out[:length])

    def _c_write(self, cmd: int, sub: int, data: bytes) -> None:
        assert self._dev is not None
        for pkt in wired_build_packets(cmd, sub, len(data), data):
            assert_safe_wired_packet(pkt)
            ok = False
            last_err: Exception | None = None
            for _ in range(3):
                time.sleep(0.02)
                try:
                    if self._dev.send_feature_report(pkt) > 0:
                        ok = True
                        break
                except OSError as exc:
                    last_err = exc
                time.sleep(0.07)
            if not ok:
                self.close()
                raise DeviceError(f"有线写入失败 (cmd=0x{cmd:02X}, sub={sub}): {last_err or '无响应'}")

    # ---- 高层极速业务接口 ----

    def get_connection_summary(self, rescan: bool = False, query_battery: bool = True) -> dict[str, Any]:
        with self._lock:
            try:
                mode = self.ensure_connected(force_scan=rescan or self._dev is None)
                if mode == "wireless":
                    self._online = self._w_online()
                    if not self._online and not rescan:
                        # 无线离线时顺手探测一次是否已插上有线
                        mode = self.ensure_connected(force_scan=True)
                        if mode == "wired":
                            self._online, self._battery = True, None
                            return {
                                "connected": True, "online": True, "mode": "wired",
                                "mode_label": "USB-C 有线", "battery": None, "error": None,
                            }
                        self._online = self._w_online()
                    if self._online:
                        now = time.monotonic()
                        if query_battery and (self._battery is None or now - self._last_battery_ts >= 28.0):
                            try:
                                st = self._w_read(W_CMD_STATUS, 0, timeout=0.7, retries=0)
                                if st and 0 <= st[0] <= 100:
                                    self._battery = st[0]
                                    self._last_battery_ts = now
                            except Exception:
                                pass
                    else:
                        self._last_error = "2.4G 已休眠，请按任意键唤醒"
                else:
                    self._online, self._battery = True, None
                return {
                    "connected": True, "online": self._online, "mode": mode,
                    "mode_label": "USB-C 有线" if mode == "wired" else "2.4G 无线",
                    "battery": self._battery, "error": None if self._online else self._last_error,
                }
            except DeviceError as exc:
                return {
                    "connected": False, "online": False, "mode": None,
                    "mode_label": "未连接", "battery": None, "error": str(exc),
                }

    def _ensure_led_block(self, force: bool = False) -> bytes:
        mode = self.ensure_connected()
        if force or self._raw_led is None or not validate_led_block(self._raw_led):
            raw = self._w_read(W_CMD_LED, 0) if mode == "wireless" else self._c_read(C_CMD_LED, 0, LED_BLOCK_LEN)
            if not validate_led_block(raw):
                raise DeviceError("读取到的 LED 配置块校验失败（缺少 5A A5）")
            self._raw_led = raw
            self._cached_lighting = parse_led_block(raw)
        return self._raw_led

    def read_fast_state(self, force_refresh: bool = False) -> dict[str, Any]:
        """首屏极速状态：仅读 128B LED 块与连接摘要（< 2 KB，耗时 ~25 ms）。"""
        with self._lock:
            conn = self.get_connection_summary(rescan=force_refresh)
            if not conn["connected"] or not conn["online"]:
                return {"connection": conn, "lighting": self._cached_lighting}
            self._ensure_led_block(force=force_refresh)
            return {"connection": conn, "lighting": self._cached_lighting}

    def read_keymaps(self, force: bool = False) -> dict[str, dict[str, Any]]:
        """按需懒加载基础层与 FN1 键层。"""
        with self._lock:
            if not force and self._cached_keymaps is not None:
                return self._cached_keymaps
            mode = self.ensure_connected()
            raw0 = self._w_read(W_CMD_KEYMAP, 0) if mode == "wireless" else self._c_read(C_CMD_KEYMAP, 0, KEYMAP_BYTES)
            raw1 = self._w_read(W_CMD_KEYMAP, 1) if mode == "wireless" else self._c_read(C_CMD_KEYMAP, 1, KEYMAP_BYTES)
            self._raw_keymaps = {0: raw0, 1: raw1}
            dec = lambda raw: {str(k.matrix): decode_slot(raw[k.matrix * 4:k.matrix * 4 + 4]) for k in F87_KEYS if k.matrix * 4 + 4 <= len(raw)}
            self._cached_keymaps = {"0": dec(raw0), "1": dec(raw1)}
            return self._cached_keymaps

    def read_full_state(self, force_refresh: bool = True) -> dict[str, Any]:
        """兼容配置档快照与托盘调用的完整状态读取。"""
        with self._lock:
            base = self.read_fast_state(force_refresh)
            if not base["connection"]["online"]:
                return {**base, "keymaps": self._cached_keymaps}
            return {
                **base,
                "keymaps": self.read_keymaps(force_refresh),
            }

    def is_realtime_ready(self) -> bool:
        """无锁快速判定当前是否适合派发实时帧，冷静期与离线期避免无谓线程池调度。"""
        now = time.monotonic()
        return self._online and self._dev is not None and now >= self._flash_busy_until and now >= self._rt_backoff_until

    def get_fast_connection_summary(self) -> dict[str, Any]:
        """高频交互专用连接摘要：已在线时直接复用缓存状态，避免无线每次改灯多跑一次探活 RTT。"""
        with self._lock:
            if self._dev is not None and self._online and self._mode is not None:
                return {
                    "connected": True,
                    "online": True,
                    "mode": self._mode,
                    "mode_label": "USB-C 有线" if self._mode == "wired" else "2.4G 无线",
                    "battery": self._battery if self._mode == "wireless" else None,
                    "error": None,
                }
        return self.get_connection_summary(rescan=False, query_battery=False)

    def _write_led_block(self, new_block: bytes) -> dict[str, Any]:
        mode = self.ensure_connected()
        self._mark_flash_busy(1.2)
        if mode == "wireless":
            # 2.4G _w_write 已逐包等待硬件 ACK 且写入前通过 5A A5 校验，跳过 10 包冗余回读以大幅提速
            self._w_write(W_CMD_LED, 0, new_block)
            time.sleep(0.08)
            self._raw_led = new_block
            self._mark_flash_busy(0.22)
        else:
            self._c_write(C_CMD_LED, 0, new_block)
            time.sleep(0.35)
            self._raw_led = new_block
            # 写完 0x04 后严守 0.65s 冷静期（合计 1.0s），确保固件完成独立 RGB/侧灯初始化后再推 0x08 实时帧
            self._mark_flash_busy(0.65)
        self._cached_lighting = parse_led_block(self._raw_led)
        return self._cached_lighting

    def update_lighting_and_settings(self, *, force_write: bool = False, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            for attempt in range(2):
                try:
                    orig = self._ensure_led_block()
                    patched = patch_led_block(orig, **kwargs)
                    if patched == orig and not force_write:
                        return self._cached_lighting or parse_led_block(orig)
                    return self._write_led_block(patched)
                except DeviceError:
                    if attempt == 0:
                        self.ensure_connected(force_scan=True)
                        continue
                    raise
            raise DeviceError("更新灯光配置失败")

    def ensure_palette_color(self, effect_hw: int, color_index: int, hex_color: str) -> None:
        """若目标调色板槽位已是该色则直接 0 通信跳过。"""
        with self._lock:
            mode = self.ensure_connected()
            if self._raw_palette is None:
                self._raw_palette = self._w_read(W_CMD_PALETTE, 0) if mode == "wireless" else self._c_read(C_CMD_PALETTE, 0, 512)[:PALETTE_LEN]
            new_pal = patch_palette(self._raw_palette, effect_hw, color_index, hex_color)
            if new_pal == self._raw_palette:
                return
            self._mark_flash_busy(1.2)
            if mode == "wireless":
                self._w_write(W_CMD_PALETTE, 0, new_pal)
                time.sleep(0.25)
            else:
                page = bytearray(512)
                page[:len(new_pal)] = new_pal
                page[506:508] = LED_MAGIC
                self._c_write(C_CMD_PALETTE, 0, bytes(page))
                time.sleep(0.35)
            self._mark_flash_busy(0.65)
            self._raw_palette = new_pal
            self._cached_palettes = {str(k): v for k, v in parse_palette(new_pal).items()}

    def send_realtime_buffer(self, fallback_rgb: tuple[int, int, int]) -> bool:
        """零拷贝推送预分配的 520B 纯 RAM 实时帧（严守 Flash 冷静期与失败退避）。"""
        now = time.monotonic()
        if now < self._flash_busy_until or now < self._rt_backoff_until:
            return False
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if time.monotonic() < self._flash_busy_until or self._dev is None or not self._online:
                return False
            if self._mode == "wired":
                assert_safe_wired_packet(self._rt_buf)
                ok = self._dev.send_feature_report(self._rt_buf) > 0
            elif self._mode == "wireless":
                pkt = build_wireless_realtime_solid(*fallback_rgb)
                assert_safe_wireless_packet(pkt)
                ok = self._dev.write(pkt) > 0
            else:
                ok = False
            if ok:
                self._rt_fail_count = 0
                return True
            self._rt_fail_count += 1
            if self._rt_fail_count >= 3:
                self._rt_backoff_until, self._rt_fail_count = time.monotonic() + 2.0, 0
            return False
        except Exception:
            self._rt_fail_count += 1
            if self._rt_fail_count >= 3:
                self._rt_backoff_until, self._rt_fail_count = time.monotonic() + 2.0, 0
                # 连续底层异常大概率已拔线或切模，关闭失效句柄并标记离线，确保重插时重新握手并触发上电冷静期
                self.close()
            return False
        finally:
            self._lock.release()

    def set_keymap_entries(self, layer: int, updates: dict[str | int, dict[str, Any]]) -> dict[str, Any]:
        if layer not in (0, 1):
            raise ValueError("仅支持基础层 (0) 与 FN1 层 (1)")
        with self._lock:
            self.read_keymaps(force=False)
            buf = bytearray(KEYMAP_BYTES)
            raw_cur = self._raw_keymaps.get(layer, b"")
            buf[:min(len(raw_cur), KEYMAP_BYTES - 4)] = raw_cur[:min(len(raw_cur), KEYMAP_BYTES - 4)]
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
                buf[idx * 4:idx * 4 + 4] = encode_slot(spec)
            signed = sign_keymap(bytes(buf))
            mode = self.ensure_connected()
            self._mark_flash_busy(1.2)
            if mode == "wireless":
                self._w_write(W_CMD_KEYMAP, layer, signed)
                time.sleep(0.25)
            else:
                self._c_write(C_CMD_KEYMAP, layer, signed)
                time.sleep(0.35)
            self._mark_flash_busy(0.65)
            self._raw_keymaps[layer] = signed
            decoded = {str(k.matrix): decode_slot(signed[k.matrix * 4:k.matrix * 4 + 4]) for k in F87_KEYS}
            if self._cached_keymaps is None:
                self._cached_keymaps = {}
            self._cached_keymaps[str(layer)] = decoded
            return {"layer": layer, "keymap": decoded}

    def factory_reset(self) -> dict[str, Any]:
        with self._lock:
            mode = self.ensure_connected()
            self._mark_flash_busy(1.8)
            if mode == "wireless":
                self._w_write(W_CMD_RESET, 0, b"\x00", ack=False)
            else:
                self._c_write(C_CMD_RESET, 0, b"\x00")
            self._raw_led = self._raw_palette = None
            self._cached_lighting = self._cached_palettes = self._cached_keymaps = None
            self._raw_keymaps.clear()
            time.sleep(1.2)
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
                    effect_hw=lt.get("effect_hw"), brightness=lt.get("brightness"),
                    speed=lt.get("speed"), color_index=lt.get("color_index"),
                    win_lock=lt.get("win_lock"),
                    side_mode=lt.get("side_mode"), side_color=lt.get("side_color"),
                    side_brightness=lt.get("side_brightness"), side_speed=lt.get("side_speed"),
                    ambient_mode=lt.get("ambient_mode"), ambient_color=lt.get("ambient_color"),
                    ambient_brightness=lt.get("ambient_brightness"), ambient_speed=lt.get("ambient_speed"),
                    os_mode=lt.get("os_mode"), sleep_seconds=lt.get("sleep_seconds"),
                )
            return self.read_fast_state(force_refresh=True)
