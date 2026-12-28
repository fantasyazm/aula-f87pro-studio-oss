"""AULA F87 Pro 协议编解码与安全护栏单元测试。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from backend.hid_transport import DeviceError, F87DeviceManager
from backend.keycodes import decode_slot, encode_slot
from backend.layout import F87_KEYS
from backend.profiles import ProfileStore
from backend.protocol import (
    CUSTOM_EFFECT_HW,
    KEYMAP_BYTES,
    LED_BLOCK_LEN,
    LED_MAGIC,
    PALETTE_LEN,
    WIRED_REALTIME_HEADER,
    assert_safe_wired_packet,
    assert_safe_wireless_packet,
    build_wired_realtime_frame,
    build_wireless_realtime_solid,
    parse_led_block,
    parse_palette,
    patch_led_block,
    patch_palette,
    sign_keymap,
    wired_build_packets,
    wired_parse_reply,
    wireless_build_packet,
    wireless_checksum,
    wireless_parse_packet,
    wireless_split_write,
)
from backend.server import (
    BREATHE_COLOR_PRESETS,
    LightingPatchReq,
    NINE_COLOR_PRESETS,
    StudioModeReq,
    ToggleReq,
    _BREATHE_COUNT,
    _COLOR_LUT_MASK,
    _COLOR_LUT_RAW,
    _COLOR_LUT_SIZE,
    _sample_color,
    create_app,
)


class ProtocolTest(unittest.TestCase):
    def test_87_keys_unique_matrix(self):
        self.assertEqual(len(F87_KEYS), 87)
        matrices = [k.matrix for k in F87_KEYS]
        self.assertEqual(len(set(matrices)), 87)

    def test_wireless_framing_and_checksum(self):
        payload = bytes(range(30))
        pkts = wireless_split_write(0x04, 0, payload)
        self.assertEqual(len(pkts), 3)
        for i, pkt in enumerate(pkts):
            self.assertEqual(len(pkt), 20)
            self.assertEqual(pkt[19], wireless_checksum(pkt))
            rep = wireless_parse_packet(pkt)
            self.assertIsNotNone(rep)
            self.assertEqual(rep.index, i)
            self.assertEqual(rep.total, 3)

    def test_wired_framing_520_bytes(self):
        data = bytes([0xAB] * 128)
        pkts = wired_build_packets(0x04, 0, len(data), data)
        self.assertEqual(len(pkts), 1)
        self.assertEqual(len(pkts[0]), 520)
        parsed = wired_parse_reply(pkts[0], 0x04, 0, 128)
        self.assertEqual(parsed, data)

    def test_led_block_read_modify_write_preserves_unknown_bytes(self):
        raw = bytearray(LED_BLOCK_LEN)
        raw[1] = 0x03
        raw[30] = 0x04
        raw[31] = 0x01
        raw[10] = 1
        raw[24] = 10  # 300s
        raw[126:128] = LED_MAGIC

        patched = patch_led_block(bytes(raw), effect_hw=2, brightness=3, speed=4, color_index=5, sleep_seconds=600)
        # 未知字节必须原样保留
        self.assertEqual(patched[1], 0x03)
        self.assertEqual(patched[30], 0x04)
        self.assertEqual(patched[31], 0x01)
        self.assertEqual(patched[-2:], LED_MAGIC)

        parsed = parse_led_block(patched)
        self.assertEqual(parsed["effect_hw"], 2)
        self.assertEqual(parsed["brightness"], 3)
        self.assertEqual(parsed["speed"], 4)
        self.assertEqual(parsed["color_index"], 5)
        self.assertEqual(parsed["sleep_seconds"], 600)

        custom = patch_led_block(patched, effect_hw=CUSTOM_EFFECT_HW)
        self.assertEqual(custom[9], 1)
        self.assertEqual(custom[10], CUSTOM_EFFECT_HW)

        ambient = patch_led_block(
            patched,
            side_mode=2,
            side_color=5,
            side_brightness=3,
            side_speed=1,
            ambient_mode=4,
            ambient_color=3,
            ambient_brightness=2,
            ambient_speed=0,
        )
        parsed_amb = parse_led_block(ambient)
        self.assertEqual(parsed_amb["side_mode"], 2)
        self.assertEqual(parsed_amb["side_color"], 5)
        self.assertEqual(parsed_amb["side_brightness"], 3)
        self.assertEqual(parsed_amb["side_speed"], 1)
        self.assertEqual(parsed_amb["ambient_mode"], 4)
        self.assertEqual(parsed_amb["ambient_color"], 3)
        self.assertEqual(parsed_amb["ambient_brightness"], 2)
        self.assertEqual(parsed_amb["ambient_speed"], 0)

    def test_keymap_signature(self):
        raw = bytes(504)
        signed = sign_keymap(raw)
        self.assertEqual(len(signed), KEYMAP_BYTES)
        self.assertEqual(signed[-4:], b"\x00\x00\x5a\xa5")

    def test_slot_roundtrip(self):
        for spec in [
            {"kind": "key", "mods": 0x01, "usage": 0x06},
            {"kind": "consumer", "usage": 0x00CD},
            {"kind": "mouse", "button": 0x02},
            {"kind": "macro", "macro_mode": "once", "count": 1, "macro_index": 2},
            {"kind": "none"},
            {"kind": "fn"},
        ]:
            enc = encode_slot(spec)
            dec = decode_slot(enc)
            self.assertEqual(dec["kind"], spec["kind"])

    def test_palette_patch_roundtrip(self):
        pal = bytes(PALETTE_LEN)
        p2 = patch_palette(pal, 1, 0, "#0ea5e9")
        parsed = parse_palette(p2)
        self.assertEqual(parsed[1][0], "#0ea5e9")

    def test_realtime_ram_frames(self):
        wired = build_wired_realtime_frame({0: (255, 235, 210), 101: (94, 234, 212)})
        self.assertEqual(len(wired), 520)
        self.assertEqual(wired[:8], WIRED_REALTIME_HEADER)
        self.assertEqual(tuple(wired[8:11]), (255, 235, 210))
        self.assertEqual(tuple(wired[8 + 101 * 3: 8 + 101 * 3 + 3]), (94, 234, 212))

        wireless = build_wireless_realtime_solid(125, 211, 252)
        self.assertEqual(len(wireless), 20)
        self.assertEqual(wireless[0], 0x13)
        self.assertEqual(wireless[1], 0x88)
        self.assertEqual(wireless[4], (2 << 4) | 3)
        self.assertEqual(tuple(wireless[5:8]), (125, 211, 252))
        self.assertEqual(wireless[19], wireless_checksum(wireless))


class _FakeDevice:
    def __init__(self) -> None:
        raw = bytearray(LED_BLOCK_LEN)
        raw[10] = 2
        raw[18] = 2
        raw[20] = 4
        raw[28] = 4
        raw[30] = 4
        raw[58 + 2] = 4
        raw[126:128] = LED_MAGIC
        self._raw_led = bytes(raw)
        self._cached_lighting = parse_led_block(self._raw_led)
        self._rt_buf = bytearray(520)
        self._mode = "wired"
        self._online = True
        self._connect_seq = 1
        self._battery: int | None = None
        self.palette_calls: list[tuple[int, int, str]] = []
        self.led_patches: list[dict] = []
        self.rt_frames = 0

    def get_connection_summary(self, rescan: bool = False) -> dict:
        return {
            "connected": self._online,
            "online": self._online,
            "mode": self._mode if self._online else None,
            "mode_label": ("USB-C 有线" if self._mode == "wired" else "2.4G 无线") if self._online else "未连接",
            "battery": self._battery if (self._online and self._mode == "wireless") else None,
            "error": None if self._online else "未连接",
        }

    def read_fast_state(self, force_refresh: bool = False) -> dict:
        return {"connection": self.get_connection_summary(), "lighting": self._cached_lighting}

    def read_keymaps(self, force: bool = False) -> dict:
        return {"0": {}, "1": {}}

    def read_full_state(self, force_refresh: bool = True) -> dict:
        return {**self.read_fast_state(force_refresh), "keymaps": self.read_keymaps(force_refresh)}

    def apply_profile_snapshot(self, snapshot: dict) -> dict:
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
        return self.read_fast_state(True)

    def ensure_palette_color(self, effect_hw: int, color_index: int, hex_color: str) -> None:
        self.palette_calls.append((effect_hw, color_index, hex_color))

    def update_lighting_and_settings(self, *, force_write: bool = False, **kwargs) -> dict:
        self.led_patches.append({**kwargs, "_force_write": force_write})
        self._raw_led = patch_led_block(self._raw_led, **kwargs)
        self._cached_lighting = parse_led_block(self._raw_led)
        return self._cached_lighting

    def factory_reset(self) -> dict:
        return self.read_fast_state(True)

    def send_realtime_buffer(self, _fallback) -> bool:
        self.rt_frames += 1
        return True

    def close(self) -> None:
        pass


class ServerBehaviorTest(unittest.IsolatedAsyncioTestCase):
    async def test_three_channels_fully_independent_and_tray_toggle_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "frontend" / "dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            (root / "secret.txt").write_text("SECRET", encoding="utf-8")

            dev = _FakeDevice()
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles, wired_prime_sec=0.0)  # type: ignore[arg-type]

            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}

            # 1. 首次连上固定默认：9 色呼吸(100%/档位2/5) + 开 RGB + 关侧灯
            st = await routes["/api/state"](refresh=False)
            self.assertEqual(st["studio_light"]["mode"], "breathe")
            self.assertEqual(st["studio_light"]["brightness"], 4)
            self.assertEqual(st["studio_light"]["speed"], 1)
            self.assertTrue(st["studio_light"]["ambient_enabled"])
            self.assertFalse(st["studio_light"]["side_enabled"])

            # 手动打开侧灯，验证可独立开启
            res = await routes["/api/studio-mode"](StudioModeReq(side_enabled=True))
            self.assertTrue(res["studio_light"]["side_enabled"])

            # 2. 单独关闭 RGB 氛围灯：有线模式下主背光保持固件原生呼吸(effect_hw=2)不发 0x08，侧灯不变
            res = await routes["/api/studio-mode"](StudioModeReq(ambient_enabled=False))
            self.assertEqual(res["studio_light"]["mode"], "breathe")
            self.assertFalse(res["studio_light"]["ambient_enabled"])
            self.assertTrue(res["studio_light"]["side_enabled"])
            self.assertEqual(res["lighting"]["effect_hw"], 2)
            self.assertEqual(res["lighting"]["ambient_mode"], 0)
            self.assertNotEqual(res["lighting"]["side_mode"], 0)

            # 3. 仅关主灯（all_off=False）：侧灯保持开启，RGB 保持关闭
            res = await routes["/api/studio-mode"](StudioModeReq(mode="off", all_off=False))
            self.assertEqual(res["studio_light"]["mode"], "off")
            self.assertFalse(res["studio_light"]["ambient_enabled"])
            self.assertTrue(res["studio_light"]["side_enabled"])
            self.assertEqual(res["lighting"]["effect_hw"], 0)
            self.assertNotEqual(res["lighting"]["side_mode"], 0)

            # 4. 托盘一键全关 -> 全部恢复（应恢复到 mode=off, ambient=False, side=True）
            res_off = await routes["/api/tray/toggle-all"]()
            self.assertEqual(res_off["studio_light"]["mode"], "off")
            self.assertFalse(res_off["studio_light"]["ambient_enabled"])
            self.assertFalse(res_off["studio_light"]["side_enabled"])

            res_on = await routes["/api/tray/toggle-all"]()
            self.assertEqual(res_on["studio_light"]["mode"], "off")
            self.assertFalse(res_on["studio_light"]["ambient_enabled"])
            self.assertTrue(res_on["studio_light"]["side_enabled"])

            # 5. 恢复出厂必须返回完整状态（包含 profiles 与 studio_light）
            reset_res = await routes["/api/factory-reset"]()
            self.assertIn("profiles", reset_res)
            self.assertIn("studio_light", reset_res)
            self.assertIn("autostart", reset_res)

            # 6. 开机自启接口必须传入 project_root，不报 TypeError
            with patch("backend.server.set_autostart", return_value=True) as mock_auto:
                auto_res = routes["/api/autostart"](ToggleReq(enabled=True))
                self.assertTrue(auto_res["enabled"])
                mock_auto.assert_called_once_with(True, root)

            # 7. SPA 静态路由防路径穿越并注入会话令牌
            spa_resp = routes["/{full_path:path}"]("../../secret.txt")
            self.assertIsInstance(spa_resp, HTMLResponse)
            body = spa_resp.body.decode("utf-8")
            self.assertIn("<html>ok</html>", body)
            self.assertIn('<meta name="studio-token"', body)
            self.assertNotIn("SECRET", body)

    async def test_headless_boot_auto_applies_default_and_reconnect_preserves_manual(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._online = False  # 模拟开机时键盘还未连上或尚未唤醒
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles, start_minimized=True, wired_prime_sec=0.05)  # type: ignore[arg-type]
            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}

            async with app.router.lifespan_context(app):
                await asyncio.sleep(0.1)
                self.assertEqual(dev.rt_frames, 0)

                # 模拟键盘连上电脑（后台静默状态，无任何前端请求）
                dev._online = True
                # 有线模式首次连上自动写入 effect_hw=2 底态并启动 0x08 9 色呼吸推流（与独立 RGB/侧灯共存）
                for _ in range(35):
                    if dev.rt_frames > 0 and dev._cached_lighting["effect_hw"] == 2:
                        break
                    await asyncio.sleep(0.1)
                self.assertGreater(dev.rt_frames, 0)
                self.assertEqual(dev._cached_lighting["effect_hw"], 2)
                self.assertEqual(dev._cached_lighting["brightness"], 4)
                self.assertEqual(dev._cached_lighting["ambient_mode"], 3)
                self.assertEqual(dev._cached_lighting["ambient_color"], 6)
                self.assertEqual(dev._cached_lighting["side_mode"], 0)

                # 用户手动切到常亮且开启侧灯、关闭 RGB
                await routes["/api/studio-mode"](
                    StudioModeReq(mode="static", color_index=2, ambient_enabled=False, side_enabled=True)
                )

                # 模拟再次查状态与中途掉线重连：不应被重置回默认呼吸
                st2 = await routes["/api/state"](refresh=False)
                self.assertEqual(st2["studio_light"]["mode"], "static")
                self.assertFalse(st2["studio_light"]["ambient_enabled"])
                self.assertTrue(st2["studio_light"]["side_enabled"])

    async def test_wired_charging_retains_previous_wireless_battery_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._mode = "wireless"
            dev._battery = 45  # 30%–80% -> 浅绿 hw_color=1
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles)  # type: ignore[arg-type]
            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}

            st1 = await routes["/api/state"](refresh=False)
            self.assertEqual(st1["studio_light"]["battery_tier"]["hw_color"], 1)
            self.assertEqual(profiles.get_last_battery(), 45)

            # 切到有线充电（battery=None）：应沿用 45% 的浅绿呼吸 (hw_color=1)，而非硬切暖白(6)
            dev._mode = "wired"
            dev._battery = None
            res = await routes["/api/studio-mode"](StudioModeReq(ambient_enabled=True))
            self.assertEqual(res["studio_light"]["battery_tier"]["hw_color"], 1)
            self.assertEqual(res["lighting"]["ambient_color"], 1)

            # 新建实例重启后也应从 profiles 读取并沿用上次记录的 45% 浅绿
            profiles2 = ProfileStore(root / "data")
            app2 = create_app(root, dev, profiles2, wired_prime_sec=0.0)  # type: ignore[arg-type]
            routes2 = {r.path: r.endpoint for r in app2.routes if hasattr(r, "endpoint")}
            st2 = await routes2["/api/state"](refresh=False)
            self.assertEqual(st2["studio_light"]["battery_tier"]["hw_color"], 1)
            self.assertEqual(st2["lighting"]["ambient_color"], 1)

    async def test_sleep_display_off_turns_off_lights_and_blocks_auto_wake_until_unlocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._mode = "wireless"
            dev._battery = 90
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles, enable_power_monitor=False)  # type: ignore[arg-type]

            async with app.router.lifespan_context(app):
                for _ in range(30):
                    if dev.rt_frames > 0:
                        break
                    await asyncio.sleep(0.1)
                self.assertGreater(dev.rt_frames, 0)

                # 1. 进入睡眠 / 息屏 / 锁屏：立即全灭并停止实时呼吸帧
                await app.state.handle_system_inactive(True)
                self.assertEqual(dev._cached_lighting["effect_hw"], 0)
                self.assertEqual(dev._cached_lighting["ambient_mode"], 0)
                self.assertEqual(dev._cached_lighting["side_mode"], 0)
                frames_at_sleep = dev.rt_frames

                # 2. 睡眠期间键盘充满电触发掉线重连：绝不能自启亮灯，必须维持全灭
                dev._online = False
                await asyncio.sleep(0.2)
                dev._online = True
                await asyncio.sleep(0.3)
                self.assertEqual(dev.rt_frames, frames_at_sleep)
                self.assertEqual(dev._cached_lighting["effect_hw"], 0)

                # 3. 亮屏解锁唤醒：自动恢复睡前的 9 色呼吸 + 开 RGB + 关侧灯
                await app.state.handle_system_inactive(False)
                await asyncio.sleep(0.35)
                self.assertGreater(dev.rt_frames, frames_at_sleep)
                self.assertEqual(dev._cached_lighting["effect_hw"], 2)
                self.assertNotEqual(dev._cached_lighting["ambient_mode"], 0)
                self.assertEqual(dev._cached_lighting["side_mode"], 0)

    async def test_wake_restore_failure_retains_snapshot_and_recovers_on_replug(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._mode = "wired"
            profiles = ProfileStore(root / "data")
            app = create_app(
                root, dev, profiles, enable_power_monitor=False, wired_replug_settle_sec=0.0, wired_prime_sec=0.0
            )  # type: ignore[arg-type]
            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}

            orig_update = dev.update_lighting_and_settings

            def guarded_update(**kwargs):
                if not dev._online:
                    raise DeviceError("未检测到 AULA F87 Pro")
                return orig_update(**kwargs)

            dev.update_lighting_and_settings = guarded_update  # type: ignore[method-assign]

            async with app.router.lifespan_context(app):
                for _ in range(30):
                    if dev.rt_frames > 0:
                        break
                    await asyncio.sleep(0.1)
                # 开启侧灯，确认睡前为 呼吸 + RGB开 + 侧灯开
                await routes["/api/studio-mode"](StudioModeReq(side_enabled=True))

                # 1. 息屏熄灯
                await app.state.handle_system_inactive(True)
                self.assertEqual(dev._cached_lighting["effect_hw"], 0)

                # 2. 息屏期间拔线 -> 亮屏解锁时恢复失败，但不能污染 studio["mode"] 或丢失睡前快照
                dev._online = False
                await app.state.handle_system_inactive(False)
                st_offline = await routes["/api/state"](refresh=False)
                self.assertEqual(st_offline["studio_light"]["mode"], "breathe")
                self.assertTrue(st_offline["studio_light"]["ambient_enabled"])
                self.assertTrue(st_offline["studio_light"]["side_enabled"])

                # 3. 随后重新插回线（模拟 WM_DEVICECHANGE 热插拔唤醒） -> 后台自动恢复睡前的呼吸 + RGB + 侧灯
                dev._online = True
                app.state.notify_device_change()
                for _ in range(30):
                    if (
                        dev._cached_lighting["effect_hw"] == 2
                        and dev._cached_lighting["ambient_mode"] != 0
                        and dev._cached_lighting["side_mode"] != 0
                    ):
                        break
                    await asyncio.sleep(0.1)
                self.assertEqual(dev._cached_lighting["effect_hw"], 2)
                self.assertNotEqual(dev._cached_lighting["ambient_mode"], 0)
                self.assertNotEqual(dev._cached_lighting["side_mode"], 0)

    async def test_fast_replug_without_offline_window_triggers_force_write_via_connect_seq(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._mode = "wired"
            profiles = ProfileStore(root / "data")
            app = create_app(
                root, dev, profiles, enable_power_monitor=False, wired_replug_settle_sec=0.0, wired_prime_sec=0.05
            )  # type: ignore[arg-type]

            async with app.router.lifespan_context(app):
                for _ in range(30):
                    if dev.rt_frames > 0:
                        break
                    await asyncio.sleep(0.1)
                dev.led_patches.clear()

                # 模拟极速拔插：status_watcher 未看到 online=False，仅底层重建了句柄导致 _connect_seq 递增
                dev._connect_seq += 1
                app.state.notify_device_change()
                for _ in range(30):
                    if len(dev.led_patches) >= 2:
                        break
                    await asyncio.sleep(0.05)
                # 必须走两段式稳态唤醒：先下发常亮 (effect_hw=1, ambient_mode=3) 稳态停留，再切呼吸底态 (effect_hw=2, ambient_mode=3)
                self.assertGreaterEqual(len(dev.led_patches), 2)
                self.assertEqual(dev.led_patches[0].get("effect_hw"), 1)
                self.assertEqual(dev.led_patches[0].get("ambient_mode"), 3)
                self.assertTrue(dev.led_patches[0].get("_force_write"))
                self.assertEqual(dev.led_patches[1].get("effect_hw"), 2)
                self.assertEqual(dev.led_patches[1].get("ambient_mode"), 3)
                self.assertTrue(dev.led_patches[1].get("_force_write"))

    async def test_static_7_slot_palette_mapping_and_atomic_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles, enable_power_monitor=False, wired_prime_sec=0.0)  # type: ignore[arg-type]
            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
            await routes["/api/state"](refresh=False)
            dev.palette_calls.clear()
            dev.led_patches.clear()

            # 1. 前 6 色 (0..5) 各自独占调色板槽位 0..5；后 3 色 (6..8) 共享槽位 6
            for idx, exp_slot in [(0, 0), (1, 1), (3, 3), (5, 5), (6, 6), (8, 6)]:
                res = await routes["/api/studio-mode"](StudioModeReq(mode="static", color_index=idx))
                self.assertEqual(res["studio_light"]["mode"], "static")
                self.assertEqual(res["studio_light"]["color_index"], idx)
                self.assertEqual(dev.palette_calls[-1][:2], (1, exp_slot))
                self.assertEqual(res["lighting"]["color_index"], exp_slot)

            # 2. 硬件写入失败时必须原子回滚内存 studio 状态（模式/亮度/侧灯/色号全部保持失败前原值）
            orig_update = dev.update_lighting_and_settings

            def fail_once(**_kwargs):
                raise DeviceError("2.4G 写入无确认")

            dev.update_lighting_and_settings = fail_once  # type: ignore[method-assign]
            with self.assertRaises(Exception):
                await routes["/api/studio-mode"](
                    StudioModeReq(mode="breathe", brightness=2, side_enabled=True, ambient_enabled=False)
                )
            dev.update_lighting_and_settings = orig_update  # type: ignore[method-assign]

            st_after_err = await routes["/api/state"](refresh=False)
            self.assertEqual(st_after_err["studio_light"]["mode"], "static")
            self.assertEqual(st_after_err["studio_light"]["color_index"], 8)
            self.assertEqual(st_after_err["studio_light"]["brightness"], 4)
            self.assertTrue(st_after_err["studio_light"]["ambient_enabled"])
            self.assertFalse(st_after_err["studio_light"]["side_enabled"])

            # 3. 新建配置档并保存 studio 快照，切回默认后再应用该配置档应完整恢复色号与三灯参数
            created = await routes["/api/profiles"](
                type("Req", (), {"name": "薄荷静谧", "snapshot": None, "payload": None})()
            )
            pid = created["profile"]["id"]
            self.assertEqual(created["profile"]["snapshot"]["studio"]["color_index"], 8)
            await routes["/api/studio-mode"](StudioModeReq(mode="breathe", side_enabled=True))
            applied = await routes["/api/profiles/{pid}/apply"](pid)
            self.assertEqual(applied["studio_light"]["mode"], "static")
            self.assertEqual(applied["studio_light"]["color_index"], 8)
            self.assertFalse(applied["studio_light"]["side_enabled"])

    def test_wireless_led_write_skips_redundant_readback(self):
        mgr = F87DeviceManager()
        mgr._mode = "wireless"
        mgr._online = True
        mgr._dev = object()  # type: ignore[assignment]
        raw = bytearray(LED_BLOCK_LEN)
        raw[10] = 1
        raw[18] = 3
        raw[28] = 3
        raw[-2:] = LED_MAGIC

        with patch.object(mgr, "ensure_connected", return_value="wireless"), patch.object(
            mgr, "_w_write"
        ) as mock_write, patch.object(mgr, "_w_read") as mock_read:
            lt = mgr._write_led_block(bytes(raw))
            mock_write.assert_called_once()
            mock_read.assert_not_called()
            self.assertEqual(lt["effect_hw"], 1)
            self.assertEqual(lt["side_mode"], 3)
            self.assertEqual(lt["ambient_mode"], 3)


class HidEndpointSelectionTest(unittest.TestCase):
    def test_wired_endpoint_prefers_col06_and_probes_valid_led_block(self):
        fake_devs = [
            {"vendor_id": 0x258A, "product_id": 0x010C, "usage_page": 0xFF00, "path": b"\\\\?\\HID#VID_258A&PID_010C&MI_01&Col05#1"},
            {"vendor_id": 0x258A, "product_id": 0x010C, "usage_page": 0xFF00, "path": b"\\\\?\\HID#VID_258A&PID_010C&MI_01&Col03#2"},
            {"vendor_id": 0x258A, "product_id": 0x010C, "usage_page": 0xFF00, "path": b"\\\\?\\HID#VID_258A&PID_010C&MI_01&Col06#3"},
        ]
        valid_led = bytearray(LED_BLOCK_LEN)
        valid_led[10] = 2
        valid_led[-2:] = LED_MAGIC
        valid_reply = bytearray(8 + LED_BLOCK_LEN)
        valid_reply[0] = 0x06
        valid_reply[1] = 0x84
        valid_reply[2] = 0x00
        valid_reply[8:] = valid_led

        class FakeHidDevice:
            def __init__(self) -> None:
                self.path = b""

            def open_path(self, path: bytes) -> None:
                self.path = path

            def send_feature_report(self, _pkt: bytes) -> int:
                return 520

            def get_feature_report(self, _rid: int, _length: int) -> bytes:
                if b"Col06" in self.path:
                    return bytes(valid_reply)
                raise OSError("read error")

            def close(self) -> None:
                pass

        with patch("backend.hid_transport.hid.enumerate", return_value=fake_devs), patch(
            "backend.hid_transport.hid.device", side_effect=FakeHidDevice
        ):
            cands = F87DeviceManager.scan_candidate_endpoints()
            self.assertIn(b"Col06", cands[0][1]["path"])

            mgr = F87DeviceManager()
            mode = mgr.ensure_connected(force_scan=True)
            self.assertEqual(mode, "wired")
            self.assertIn(b"Col06", mgr._path or b"")

            # 模拟句柄中途出现底层 OSError：应关闭句柄并包装为 DeviceError，而非裸抛 OSError
            with patch.object(mgr._dev, "get_feature_report", side_effect=OSError("read error")):
                with self.assertRaises(DeviceError):
                    mgr._c_read(0x04, 0, LED_BLOCK_LEN)
                self.assertIsNone(mgr._dev)

    def test_seamless_dual_mode_switch_wired_wireless(self):
        wired_dev = {"vendor_id": 0x258A, "product_id": 0x010C, "usage_page": 0xFF00, "path": b"\\\\?\\HID#VID_258A&PID_010C&MI_01&Col06#w"}
        wireless_dev = {"vendor_id": 0x3554, "product_id": 0xFA09, "usage_page": 0xFF02, "path": b"\\\\?\\HID#VID_3554&PID_FA09&MI_01#wl"}

        valid_led = bytearray(LED_BLOCK_LEN)
        valid_led[10] = 2
        valid_led[-2:] = LED_MAGIC
        valid_reply = bytearray(8 + LED_BLOCK_LEN)
        valid_reply[0], valid_reply[1], valid_reply[2] = 0x06, 0x84, 0x00
        valid_reply[8:] = valid_led

        state = {"wired_present": False, "wired_ready": False, "closed": []}

        class FakeDualHid:
            def __init__(self) -> None:
                self.path = b""

            def open_path(self, path: bytes) -> None:
                self.path = path

            def set_nonblocking(self, _flag: int) -> None:
                pass

            def send_feature_report(self, _pkt: bytes) -> int:
                return 520

            def get_feature_report(self, _rid: int, _length: int) -> bytes:
                if state["wired_ready"] and b"Col06" in self.path:
                    return bytes(valid_reply)
                raise OSError("charging only")

            def close(self) -> None:
                state["closed"].append(self.path)

        def fake_enum(vid=0, pid=0):
            if vid == 0x258A:
                return [wired_dev] if state["wired_present"] else []
            if vid == 0x3554:
                return [wireless_dev]
            return []

        with patch("backend.hid_transport.hid.enumerate", side_effect=fake_enum), patch(
            "backend.hid_transport.hid.device", side_effect=FakeDualHid
        ):
            mgr = F87DeviceManager()
            self.assertEqual(mgr.ensure_connected(force_scan=True), "wireless")
            wl_handle = mgr._dev

            # 插线但仅充电（有线不响应）：必须保留原无线句柄，不能误关闭
            state["wired_present"] = True
            state["wired_ready"] = False
            self.assertEqual(mgr.ensure_connected(force_scan=True), "wireless")
            self.assertIs(mgr._dev, wl_handle)

            # 键盘拨到有线且响应握手：无缝切到 wired 并关闭旧无线句柄
            state["wired_ready"] = True
            self.assertEqual(mgr.ensure_connected(force_scan=True), "wired")
            self.assertIn(wireless_dev["path"], state["closed"])

            # 拔掉有线：无缝切回 wireless
            state["wired_present"] = False
            self.assertEqual(mgr.ensure_connected(force_scan=True), "wireless")

    def test_wired_connect_enforces_power_on_cooldown_and_closes_stale_handle(self):
        wired_dev = {
            "vendor_id": 0x258A,
            "product_id": 0x010C,
            "usage_page": 0xFF00,
            "path": b"\\\\?\\HID#VID_258A&PID_010C&MI_01&Col06#replug",
        }
        valid_led = bytearray(LED_BLOCK_LEN)
        valid_led[10] = 2
        valid_led[-2:] = LED_MAGIC
        valid_reply = bytearray(8 + LED_BLOCK_LEN)
        valid_reply[0], valid_reply[1], valid_reply[2] = 0x06, 0x84, 0x00
        valid_reply[8:] = valid_led

        class FakeWiredHid:
            def __init__(self) -> None:
                self.rt_sent = 0
                self.closed = False
                self.fail_rt = False

            def open_path(self, _path: bytes) -> None:
                pass

            def send_feature_report(self, pkt: bytes) -> int:
                if pkt[1] == 0x08:
                    if self.fail_rt:
                        raise OSError("unplugged")
                    self.rt_sent += 1
                return 520

            def get_feature_report(self, _rid: int, _length: int) -> bytes:
                return bytes(valid_reply)

            def close(self) -> None:
                self.closed = True

        with patch("backend.hid_transport.hid.enumerate", return_value=[wired_dev]), patch(
            "backend.hid_transport.hid.device", side_effect=FakeWiredHid
        ):
            mgr = F87DeviceManager()
            self.assertEqual(mgr.ensure_connected(force_scan=True), "wired")
            mgr._online = True
            # 有线刚连上必须立即处于冷静期，严禁 0x08 实时帧抢跑
            self.assertFalse(mgr.send_realtime_buffer((255, 255, 255)))
            self.assertEqual(mgr._dev.rt_sent, 0)

            # 冷静期结束后允许推流；若拔线导致连续 3 次异常，应自动关闭失效句柄
            mgr._flash_busy_until = 0.0
            self.assertTrue(mgr.send_realtime_buffer((255, 255, 255)))
            self.assertEqual(mgr._dev.rt_sent, 1)

            # 验证 force_write：配置完全相同时，默认跳过写 Flash，force_write=True 则强制下发 0x04
            written_blocks = []
            with patch.object(mgr, "_write_led_block", side_effect=lambda b: (written_blocks.append(b) or parse_led_block(b))):
                mgr.update_lighting_and_settings(effect_hw=2)
                self.assertEqual(len(written_blocks), 0)
                mgr.update_lighting_and_settings(effect_hw=2, force_write=True)
                self.assertEqual(len(written_blocks), 1)

            old_handle = mgr._dev
            old_handle.fail_rt = True
            for _ in range(3):
                self.assertFalse(mgr.send_realtime_buffer((255, 255, 255)))
            self.assertTrue(old_handle.closed)
            self.assertIsNone(mgr._dev)
            self.assertFalse(mgr._online)


class SecurityAndOptimizationTest(unittest.IsolatedAsyncioTestCase):
    async def test_security_token_and_origin_enforcement(self):
        async def asgi_http(app, method: str, path: str, headers: list[tuple[bytes, bytes]] | None = None, body: bytes = b""):
            sent = []
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "headers": headers or [],
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 18787),
            }
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(msg):
                sent.append(msg)

            await app(scope, receive, send)
            start = next(m for m in sent if m["type"] == "http.response.start")
            raw_body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
            return start["status"], raw_body

        async def asgi_ws(app, query: str, origin: str | None = None):
            sent = []
            headers = [(b"host", b"127.0.0.1:18787")]
            if origin:
                headers.append((b"origin", origin.encode("ascii")))
            scope = {
                "type": "websocket",
                "asgi": {"version": "3.0"},
                "path": "/ws/events",
                "raw_path": b"/ws/events",
                "query_string": query.encode("ascii"),
                "headers": headers,
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 18787),
                "subprotocols": [],
            }
            events = [{"type": "websocket.connect"}, {"type": "websocket.disconnect", "code": 1000}]

            async def receive():
                if events:
                    return events.pop(0)
                await asyncio.sleep(0.05)
                return {"type": "websocket.disconnect", "code": 1000}

            async def send(msg):
                sent.append(msg)

            await app(scope, receive, send)
            return sent

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "frontend" / "dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<html><head></head><body>ok</body></html>", encoding="utf-8")
            dev = _FakeDevice()
            profiles = ProfileStore(root / "data")
            prof = profiles.create_profile("测试档", {"lighting": {"effect_hw": 1}})
            app = create_app(root, dev, profiles, enable_power_monitor=False, session_token="tok-secret-123")  # type: ignore[arg-type]

            # 1. 无 Token 的 POST /api/factory-reset 必须 403
            st, _ = await asgi_http(app, "POST", "/api/factory-reset")
            self.assertEqual(st, 403)

            # 2. 外部恶意 Origin 即使碰巧带 Token 也必须 403
            st, _ = await asgi_http(
                app, "POST", "/api/factory-reset",
                headers=[(b"origin", b"https://evil.example"), (b"x-studio-token", b"tok-secret-123")],
            )
            self.assertEqual(st, 403)

            # 3. 合法本机 Origin + Token 放行 200
            st, _ = await asgi_http(
                app, "POST", "/api/factory-reset",
                headers=[(b"origin", b"http://127.0.0.1:18787"), (b"x-studio-token", b"tok-secret-123")],
            )
            self.assertEqual(st, 200)

            # 4. 配置档导出同样受 Token 保护
            st, _ = await asgi_http(app, "GET", f"/api/profiles/{prof['id']}/export")
            self.assertEqual(st, 403)
            st, _ = await asgi_http(
                app, "GET", f"/api/profiles/{prof['id']}/export",
                headers=[(b"x-studio-token", b"tok-secret-123")],
            )
            self.assertEqual(st, 200)

            # 5. SPA index.html 注入 meta token
            st, html_bytes = await asgi_http(app, "GET", "/")
            self.assertEqual(st, 200)
            self.assertIn('<meta name="studio-token" content="tok-secret-123">', html_bytes.decode("utf-8"))

            # 6. WS 无 Token 被 1008 拒绝；正确 Token 正常接受并退出清理
            ws_bad = await asgi_ws(app, "")
            self.assertTrue(any(m["type"] == "websocket.close" and m.get("code") == 1008 for m in ws_bad))
            ws_evil = await asgi_ws(app, "token=tok-secret-123", origin="https://evil.example")
            self.assertTrue(any(m["type"] == "websocket.close" and m.get("code") == 1008 for m in ws_evil))
            ws_ok = await asgi_ws(app, "token=tok-secret-123", origin="http://127.0.0.1:18787")
            self.assertTrue(any(m["type"] == "websocket.accept" for m in ws_ok))

    def test_hardware_safety_gates(self):
        # 1. 非法 effect_hw 被 Pydantic 和 patch_led_block 双重拦截
        with self.assertRaises(ValidationError):
            LightingPatchReq(effect_hw=99)
        raw = bytearray(LED_BLOCK_LEN)
        raw[-2:] = LED_MAGIC
        with self.assertRaises(ValueError):
            patch_led_block(bytes(raw), effect_hw=99)

        # 2. 有线命令白名单（含已删除的宏 0x05 / 自定义 0x06 命令拦截）与包头/签名校验
        for bad_op in (0x55, 0x05, 0x06):
            bad_cmd = bytearray(wired_build_packets(0x04, 0, 128, bytes(raw))[0])
            bad_cmd[1] = bad_op
            with self.assertRaises(ValueError):
                assert_safe_wired_packet(bad_cmd)

        bad_rt = bytearray(build_wired_realtime_frame({0: (255, 255, 255)}))
        bad_rt[7] = 0x99  # 破坏 WIRED_REALTIME_HEADER
        with self.assertRaises(ValueError):
            assert_safe_wired_packet(bad_rt)

        bad_led = bytearray(wired_build_packets(0x04, 0, 128, bytes(raw))[0])
        bad_led[8 + 127] = 0x00  # 破坏 5A A5
        with self.assertRaises(ValueError):
            assert_safe_wired_packet(bad_led)

        # 3. 无线命令白名单（含已删除的宏 0x03 / 自定义 0x02 拦截）与 0x88 实时帧特殊放行校验
        rt_wl = build_wireless_realtime_solid(100, 150, 200)
        assert_safe_wireless_packet(rt_wl)
        for bad_op in (0x55, 0x02, 0x03):
            bad_wl = wireless_build_packet(bad_op, 1, 0, 0, b"")
            with self.assertRaises(ValueError):
                assert_safe_wireless_packet(bad_wl)

        # 4. 非法 raw 键码与非 87 键矩阵号拦截
        with self.assertRaises(ValueError):
            encode_slot({"kind": "raw", "raw": [0, 1]})
        mgr = F87DeviceManager()
        with patch.object(mgr, "read_keymaps", return_value={"0": {}, "1": {}}):
            with self.assertRaises(ValueError):
                mgr.set_keymap_entries(0, {"125": {"kind": "none"}})

    def test_profile_store_atomic_backup_recovery_and_import_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            store = ProfileStore(data_dir)
            store.create_profile("A", {"lighting": {"effect_hw": 1}})
            store.create_profile("B", {"lighting": {"effect_hw": 2}})
            self.assertTrue((data_dir / "profiles.json.bak").is_file())

            # 破坏主文件，新实例必须从 .bak 自动回滚恢复出之前保存的档案
            (data_dir / "profiles.json").write_text("{corrupted json", encoding="utf-8")
            recovered = ProfileStore(data_dir)
            self.assertGreaterEqual(len(recovered.list_profiles()), 1)

            # 兼容历史含 macros 字段的旧导出文件（自动清洗只保留 lighting + keymaps）
            imported = recovered.import_profile(
                {"name": "旧备份", "snapshot": {"lighting": {"effect_hw": 2}, "keymaps": {"0": {}}, "macros": []}}
            )
            self.assertEqual(set(imported["snapshot"].keys()), {"lighting", "keymaps"})

            # 超大导入或缺少有效字段导入必须拦截
            with self.assertRaises(ValueError):
                recovered.import_profile({"name": "bad", "snapshot": {"unknown": 1}})
            with self.assertRaises(ValueError):
                recovered.import_profile({"name": "huge", "snapshot": {"lighting": {"blob": "x" * (300 * 1024)}}})

    async def test_color_lut_accuracy_and_wireless_breathe(self):
        # 1. 验证 20 色呼吸闭合环完整保留原有 9 色，且索引连续、Hex 与 RGB 严格一致
        self.assertEqual(len(NINE_COLOR_PRESETS), 9)
        self.assertEqual(len(BREATHE_COLOR_PRESETS), 20)
        self.assertEqual(_BREATHE_COUNT, 20)
        self.assertEqual(_COLOR_LUT_SIZE, 1024)
        self.assertEqual([p["index"] for p in BREATHE_COLOR_PRESETS], list(range(20)))
        for p in BREATHE_COLOR_PRESETS:
            r, g, b = p["rgb"]
            self.assertEqual(p["hex"], f"#{r:02X}{g:02X}{b:02X}")
        breathe_sigs = {(p["name"], p["hex"], p["rgb"]) for p in BREATHE_COLOR_PRESETS}
        for orig in NINE_COLOR_PRESETS:
            self.assertIn((orig["name"], orig["hex"], orig["rgb"]), breathe_sigs)

        # 2. 验证 1024 项 20 色 LUT 量化步长误差在理论半格范围内，视觉无可见断层
        for step in range(_BREATHE_COUNT * 4):
            pos = step * 0.25
            idx = int(pos * (_COLOR_LUT_SIZE / float(_BREATHE_COUNT))) & _COLOR_LUT_MASK
            ref = _sample_color(pos)
            lut_val = _COLOR_LUT_RAW[idx]
            for c_ref, c_lut in zip(ref, lut_val):
                self.assertLess(abs(c_ref - c_lut), 4.0)

        # 3. 验证 /api/meta 同时返回 9 色常亮与 20 色呼吸表，且 2.4G 无线呼吸正常推流
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = _FakeDevice()
            dev._mode = "wireless"
            dev._battery = 88
            profiles = ProfileStore(root / "data")
            app = create_app(root, dev, profiles, enable_power_monitor=False)  # type: ignore[arg-type]
            routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
            meta = routes["/api/meta"]()
            self.assertEqual(len(meta["studio_colors"]), 9)
            self.assertEqual(len(meta["breathe_colors"]), 20)

            async with app.router.lifespan_context(app):
                for _ in range(25):
                    if dev.rt_frames > 0:
                        break
                    await asyncio.sleep(0.1)
                self.assertGreater(dev.rt_frames, 0)


if __name__ == "__main__":
    unittest.main()
