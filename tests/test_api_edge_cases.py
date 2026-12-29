"""AULA F87 Pro Studio Mock 模式 FastAPI 边界输入 (422)、越界参数、幂等性与异常隔离单测。

全程基于 MockF87DeviceManager + TestClient 无头运行，零 hidapi / 零注册表写入 / 零工作区污染。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.errors import DeviceError
from backend.mock_device import MockF87DeviceManager
from backend.profiles import ProfileStore
from backend.server import create_app


class ApiEdgeCasesTest(unittest.TestCase):
    def _build_env(
        self,
        tmp_dir: str,
        *,
        mode: str = "wireless",
        battery: int = 86,
        token: str = "edge-case-test-token",
    ) -> tuple[MockF87DeviceManager, ProfileStore, TestClient, dict[str, str]]:
        root = Path(tmp_dir)
        dev = MockF87DeviceManager(mode=mode, battery=battery)
        profiles = ProfileStore(root / "profiles")
        app = create_app(
            project_root=root,
            device=dev,
            profiles=profiles,
            start_minimized=True,
            enable_power_monitor=False,
            session_token=token,
            wired_replug_settle_sec=0.0,
            wired_prime_sec=0.0,
            allowed_origins={"http://127.0.0.1:18421", "http://localhost:18421"},
            is_mock=True,
        )
        headers = {"X-Studio-Token": token, "Origin": "http://127.0.0.1:18421"}
        client = TestClient(app)
        return dev, profiles, client, headers

    def test_invalid_inputs_and_out_of_range_params_return_422_without_mutating_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _dev, _profiles, client, headers = self._build_env(tmp)
            with client:
                before = client.get("/api/state").json()

                # 1. /api/lighting 越界灯效、亮度、速度、色号、系统模式、休眠时长与非法类型均返回 422
                bad_lighting_payloads = [
                    {"effect_hw": -1},
                    {"effect_hw": 19},
                    {"effect_hw": 20},
                    {"effect_hw": 99},
                    {"effect_hw": "rainbow"},
                    {"brightness": -1},
                    {"brightness": 5},
                    {"brightness": 255},
                    {"speed": -1},
                    {"speed": 5},
                    {"color_index": -1},
                    {"color_index": 8},
                    {"os_mode": -1},
                    {"os_mode": 3},
                    {"sleep_seconds": -30},
                    {"sleep_seconds": 1201},
                    {"win_lock": "not-a-bool"},
                ]
                for payload in bad_lighting_payloads:
                    r = client.post("/api/lighting", json=payload, headers=headers)
                    self.assertEqual(r.status_code, 422, msg=f"/api/lighting payload={payload} 应返回 422，实际 {r.status_code}")

                # 2. /api/studio-mode 非法模式与越界色号/亮度/速度均返回 422
                bad_studio_payloads = [
                    {"mode": "rainbow"},
                    {"mode": ""},
                    {"mode": 123},
                    {"color_index": -1},
                    {"color_index": 9},
                    {"color_index": 999},
                    {"brightness": -1},
                    {"brightness": 5},
                    {"speed": -1},
                    {"speed": 5},
                    {"ambient_enabled": "maybe"},
                    {"side_enabled": []},
                ]
                for payload in bad_studio_payloads:
                    r = client.post("/api/studio-mode", json=payload, headers=headers)
                    self.assertEqual(r.status_code, 422, msg=f"/api/studio-mode payload={payload} 应返回 422，实际 {r.status_code}")

                # 3. /api/keymap 越界键层与缺字段返回 422
                for payload in (
                    {"layer": -1, "updates": {}},
                    {"layer": 2, "updates": {}},
                    {"layer": "zero", "updates": {}},
                    {"layer": 0},
                    {"updates": {}},
                ):
                    r = client.post("/api/keymap", json=payload, headers=headers)
                    self.assertEqual(r.status_code, 422, msg=f"/api/keymap payload={payload} 应返回 422")

                # 4. /api/autostart 与 /api/window/active 缺字段或非法类型返回 422
                for ep in ("/api/autostart", "/api/window/active"):
                    r_missing = client.post(ep, json={}, headers=headers)
                    self.assertEqual(r_missing.status_code, 422)
                    r_bad_type = client.post(ep, json={"enabled": "invalid_bool"}, headers=headers)
                    self.assertEqual(r_bad_type.status_code, 422)

                # 5. 非法 JSON 语法体返回 422
                r_malformed = client.post(
                    "/api/studio-mode",
                    content=b"{bad-json",
                    headers={**headers, "Content-Type": "application/json"},
                )
                self.assertEqual(r_malformed.status_code, 422)

                # 所有 422 拦截后设备灯光与 Studio 状态必须保持原样未被污染
                after = client.get("/api/state").json()
                self.assertEqual(after["lighting"], before["lighting"])
                self.assertEqual(after["studio_light"], before["studio_light"])

    def test_business_validation_bounds_for_keymap_profiles_and_mock_rgb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dev, _profiles, client, headers = self._build_env(tmp)
            with client:
                # 1. 合法 Pydantic layer=0 但非法矩阵号/覆盖 Fn/越界 raw 字节 -> 400 且原键层无损
                km_before = client.get("/api/keymaps").json()["keymaps"]
                for bad_updates in (
                    {"59": {"kind": "key", "mods": 0, "usage": 0x04}},  # 禁止覆盖基础层 Fn
                    {"125": {"kind": "none"}},                          # 不在 87 键白名单
                    {"-1": {"kind": "none"}},
                    {"not_int": {"kind": "none"}},
                    {"0": {"kind": "unknown_kind"}},
                    {"0": {"kind": "raw", "raw": [256, 0, 0, 0]}},      # 越界字节
                    {"0": {"kind": "raw", "raw": [1, 2]}},              # 长度不足 4
                ):
                    r = client.post("/api/keymap", json={"layer": 0, "updates": bad_updates}, headers=headers)
                    self.assertEqual(r.status_code, 400, msg=f"bad_updates={bad_updates} 应返回 400")
                self.assertEqual(client.get("/api/keymaps").json()["keymaps"], km_before)

                # 2. 不存在的配置档 ID 返回 404
                self.assertEqual(client.post("/api/profiles/nonexistent/apply", headers=headers).status_code, 404)
                self.assertEqual(client.post("/api/profiles/nonexistent/save-current", headers=headers).status_code, 404)
                self.assertEqual(client.put("/api/profiles/nonexistent", json={"name": "x"}, headers=headers).status_code, 404)
                self.assertEqual(client.get("/api/profiles/nonexistent/export", headers=headers).status_code, 404)

                # 3. 非法配置档导入（缺字段 / 超 256KB）返回 400 而非 500
                r_bad_imp = client.post(
                    "/api/profiles/import",
                    json={"payload": {"name": "broken", "snapshot": {"only_unknown": 1}}},
                    headers=headers,
                )
                self.assertEqual(r_bad_imp.status_code, 400)

                r_huge_imp = client.post(
                    "/api/profiles/import",
                    json={"payload": {"name": "huge", "snapshot": {"lighting": {"pad": "A" * (300 * 1024)}, "keymaps": {}}}},
                    headers=headers,
                )
                self.assertEqual(r_huge_imp.status_code, 400)

                # 4. Mock 设备电量越界值自动钳位至 [0, 100]，非法连接模式抛 ValueError
                self.assertEqual(dev.set_mock_connection(battery=-50)["battery"], 0)
                self.assertEqual(dev.set_mock_connection(battery=250)["battery"], 100)
                with self.assertRaises(ValueError):
                    dev.set_mock_connection(mode="bluetooth")

    def test_state_transition_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _dev, _profiles, client, headers = self._build_env(tmp)
            with client:
                client.get("/api/state")

                # 1. 重复切换同一 Studio 模式/参数必须幂等
                transitions = [
                    {"mode": "static", "color_index": 4, "brightness": 3, "ambient_enabled": True, "side_enabled": True},
                    {"mode": "breathe", "brightness": 2, "speed": 3, "ambient_enabled": False, "side_enabled": True},
                    {"mode": "off", "all_off": False},
                    {"mode": "off", "all_off": True},
                    {"mode": "static", "color_index": 0, "brightness": 4, "ambient_enabled": True, "side_enabled": False},
                ]
                for patch_body in transitions:
                    r1 = client.post("/api/studio-mode", json=patch_body, headers=headers)
                    r2 = client.post("/api/studio-mode", json=patch_body, headers=headers)
                    self.assertEqual(r1.status_code, 200)
                    self.assertEqual(r2.status_code, 200)
                    self.assertEqual(r1.json()["studio_light"], r2.json()["studio_light"])
                    self.assertEqual(r1.json()["lighting"], r2.json()["lighting"])

                # 2. 重复 /api/lighting 相同补丁幂等
                lt_patch = {"win_lock": True, "os_mode": 2, "sleep_seconds": 600}
                l1 = client.post("/api/lighting", json=lt_patch, headers=headers)
                l2 = client.post("/api/lighting", json=lt_patch, headers=headers)
                self.assertEqual(l1.status_code, 200)
                self.assertEqual(l2.status_code, 200)
                self.assertEqual(l1.json()["lighting"], l2.json()["lighting"])

                # 3. 托盘一键开关全部灯光偶数次调用完整还原三灯状态
                snap_before = client.get("/api/state").json()["studio_light"]
                t1 = client.post("/api/tray/toggle-all", headers=headers)
                self.assertEqual(t1.status_code, 200)
                self.assertEqual(t1.json()["studio_light"]["mode"], "off")
                self.assertFalse(t1.json()["studio_light"]["ambient_enabled"])
                self.assertFalse(t1.json()["studio_light"]["side_enabled"])

                t2 = client.post("/api/tray/toggle-all", headers=headers)
                self.assertEqual(t2.status_code, 200)
                self.assertEqual(t2.json()["studio_light"]["mode"], snap_before["mode"])
                self.assertEqual(t2.json()["studio_light"]["ambient_enabled"], snap_before["ambient_enabled"])
                self.assertEqual(t2.json()["studio_light"]["side_enabled"], snap_before["side_enabled"])

                # 4. 连续两次出厂重置幂等且返回结构完整
                f1 = client.post("/api/factory-reset", headers=headers)
                f2 = client.post("/api/factory-reset", headers=headers)
                self.assertEqual(f1.status_code, 200)
                self.assertEqual(f2.status_code, 200)
                self.assertEqual(f1.json()["lighting"], f2.json()["lighting"])

    def test_exception_isolation_and_atomic_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dev, _profiles, client, headers = self._build_env(tmp)
            with client:
                # 先切到确定态：常亮 + 色号 2 + 亮度 3 + 侧灯关
                ok_init = client.post(
                    "/api/studio-mode",
                    json={"mode": "static", "color_index": 2, "brightness": 3, "ambient_enabled": True, "side_enabled": False},
                    headers=headers,
                )
                self.assertEqual(ok_init.status_code, 200)
                stable_studio = ok_init.json()["studio_light"]

                # 1. 注入写灯光 DeviceError：/api/studio-mode 与 /api/lighting 返回 400 且原子回滚内存状态
                orig_update = dev.update_lighting_and_settings

                def boom_write(**_kwargs):
                    raise DeviceError("模拟 HID 写入超时")

                dev.update_lighting_and_settings = boom_write  # type: ignore[method-assign]
                try:
                    r_studio_err = client.post(
                        "/api/studio-mode",
                        json={"mode": "breathe", "brightness": 1, "side_enabled": True, "ambient_enabled": False},
                        headers=headers,
                    )
                    self.assertEqual(r_studio_err.status_code, 400)
                    self.assertIn("模拟 HID 写入超时", r_studio_err.json()["detail"])

                    r_light_err = client.post("/api/lighting", json={"win_lock": True}, headers=headers)
                    self.assertEqual(r_light_err.status_code, 400)
                finally:
                    dev.update_lighting_and_settings = orig_update  # type: ignore[method-assign]

                # 异常后内存状态必须原子回滚，且后续正常请求不被死锁影响
                st_after_err = client.get("/api/state").json()
                self.assertEqual(st_after_err["studio_light"]["mode"], stable_studio["mode"])
                self.assertEqual(st_after_err["studio_light"]["color_index"], stable_studio["color_index"])
                self.assertEqual(st_after_err["studio_light"]["brightness"], stable_studio["brightness"])
                self.assertEqual(st_after_err["studio_light"]["side_enabled"], stable_studio["side_enabled"])

                # 2. 注入读状态与读键层 DeviceError：/api/state 和 /api/keymaps 返回 503，但 /api/health 与 /api/meta 正常 200
                orig_read_fast = dev.read_fast_state
                orig_read_km = dev.read_keymaps

                def boom_read(*_args, **_kwargs):
                    raise DeviceError("模拟设备瞬时断开")

                dev.read_fast_state = boom_read  # type: ignore[method-assign]
                dev.read_keymaps = boom_read  # type: ignore[method-assign]
                try:
                    self.assertEqual(client.get("/api/state").status_code, 503)
                    self.assertEqual(client.get("/api/keymaps?refresh=true").status_code, 503)
                    # 健康探针与静态元数据必须与设备通信异常隔离
                    self.assertEqual(client.get("/api/health").status_code, 200)
                    self.assertEqual(client.get("/api/meta").status_code, 200)
                finally:
                    dev.read_fast_state = orig_read_fast  # type: ignore[method-assign]
                    dev.read_keymaps = orig_read_km  # type: ignore[method-assign]

                # 3. 恢复后服务与 flash_guard 锁完全健康，可正常执行后续改灯与改键
                r_recover = client.post("/api/studio-mode", json={"mode": "static", "color_index": 5}, headers=headers)
                self.assertEqual(r_recover.status_code, 200)
                self.assertEqual(r_recover.json()["studio_light"]["color_index"], 5)

                r_km_ok = client.post(
                    "/api/keymap",
                    json={"layer": 1, "updates": {"0": {"kind": "consumer", "usage": 0x00CD}}},
                    headers=headers,
                )
                self.assertEqual(r_km_ok.status_code, 200)
                self.assertEqual(r_km_ok.json()["keymap"]["0"]["kind"], "consumer")

                # 4. 注入 factory_reset 异常返回 400，服务不崩溃
                orig_reset = dev.factory_reset
                dev.factory_reset = lambda: (_ for _ in ()).throw(DeviceError("重置失败"))  # type: ignore[method-assign]
                try:
                    self.assertEqual(client.post("/api/factory-reset", headers=headers).status_code, 400)
                finally:
                    dev.factory_reset = orig_reset  # type: ignore[method-assign]
                self.assertEqual(client.post("/api/factory-reset", headers=headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()
