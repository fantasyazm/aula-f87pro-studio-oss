"""AULA F87 Pro Studio 无硬件 --mock 预览模式与跨平台隔离自动化单元测试。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.layout import F87_KEYS
from backend.mock_device import MockF87DeviceManager
from backend.profiles import ProfileStore
from backend.server import ALLOWED_ORIGINS, create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class MockDeviceUnitTest(unittest.TestCase):
    def test_mock_initial_87_keys_and_connection(self) -> None:
        dev = MockF87DeviceManager(mode="wireless", battery=86)
        conn = dev.get_connection_summary()
        self.assertTrue(conn["connected"])
        self.assertTrue(conn["online"])
        self.assertEqual(conn["mode"], "wireless")
        self.assertEqual(conn["battery"], 86)
        self.assertTrue(conn["mock"])

        keymaps = dev.read_keymaps()
        self.assertEqual(len(keymaps["0"]), 87)
        self.assertEqual(len(keymaps["1"]), 87)
        # 基础层 Fn 键 (matrix=59) 必须为 fn 类型
        self.assertEqual(keymaps["0"]["59"]["kind"], "fn")
        # FN1 层 F8 (matrix=54) 默认为播放/暂停多媒体键
        self.assertEqual(keymaps["1"]["54"]["kind"], "consumer")

    def test_mock_keymap_write_and_fn_guard(self) -> None:
        dev = MockF87DeviceManager()
        # 禁止覆盖基础层 Fn 键
        with self.assertRaises(ValueError):
            dev.set_keymap_entries(0, {"59": {"kind": "key", "mods": 0, "usage": 0x04}})

        # 合法修改普通按键 Esc (matrix=0) -> Ctrl+C
        res = dev.set_keymap_entries(0, {"0": {"kind": "key", "mods": 0x01, "usage": 0x06}})
        self.assertEqual(res["layer"], 0)
        self.assertEqual(res["keymap"]["0"]["mods"], 0x01)
        self.assertEqual(res["keymap"]["0"]["usage"], 0x06)

        # 出厂重置恢复默认 Esc
        dev.factory_reset()
        restored = dev.read_keymaps()["0"]["0"]
        self.assertEqual(restored["usage"], 0x29)

    def test_mock_connection_switch_and_realtime_buffer(self) -> None:
        dev = MockF87DeviceManager(mode="wireless", battery=25)
        self.assertTrue(dev.send_realtime_buffer((120, 200, 255)))
        self.assertEqual(dev._rt_frames_sent, 1)

        wired = dev.set_mock_connection(mode="wired")
        self.assertEqual(wired["mode"], "wired")
        self.assertIsNone(wired["battery"])

        offline = dev.set_mock_connection(online=False)
        self.assertFalse(offline["online"])
        self.assertFalse(dev.send_realtime_buffer((0, 0, 0)))


class MockServerApiTest(unittest.TestCase):
    def test_mock_api_endpoints_and_token_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = MockF87DeviceManager(mode="wireless", battery=75)
            profiles = ProfileStore(root / "data")
            token = "mock-test-session-token"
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
            with TestClient(app) as client:
                # 1. 健康检查与元数据
                r_health = client.get("/api/health")
                self.assertEqual(r_health.status_code, 200)
                health = r_health.json()
                self.assertTrue(health["ok"])
                self.assertTrue(health["mock"])
                self.assertTrue(health["device_online"])

                r_meta = client.get("/api/meta")
                self.assertEqual(r_meta.status_code, 200)
                meta = r_meta.json()
                self.assertTrue(meta["mock"])
                self.assertEqual(len(meta["keys"]), len(F87_KEYS))

                # 2. 状态读取与电量档位联动（75% 落在 30%-80% 中电量浅绿档）
                r_state = client.get("/api/state")
                self.assertEqual(r_state.status_code, 200)
                st = r_state.json()
                self.assertEqual(st["connection"]["mode"], "wireless")
                self.assertEqual(st["connection"]["battery"], 75)
                self.assertEqual(st["studio_light"]["mode"], "breathe")
                self.assertEqual(st["studio_light"]["battery_tier"]["tier"], "mid")

                # 3. 鉴权拦截：缺 Token 或非法 Origin 均返回 403
                r_no_tok = client.post("/api/studio-mode", json={"mode": "static", "color_index": 2})
                self.assertEqual(r_no_tok.status_code, 403)

                r_bad_origin = client.post(
                    "/api/studio-mode",
                    json={"mode": "static", "color_index": 2},
                    headers={"X-Studio-Token": token, "Origin": "https://evil.example.com"},
                )
                self.assertEqual(r_bad_origin.status_code, 403)

                # 4. 合法 Token 切换常亮模式、调色与开关侧灯
                r_static = client.post(
                    "/api/studio-mode",
                    json={"mode": "static", "color_index": 3, "brightness": 3, "side_enabled": True},
                    headers=headers,
                )
                self.assertEqual(r_static.status_code, 200)
                body = r_static.json()
                self.assertTrue(body["ok"])
                self.assertEqual(body["studio_light"]["mode"], "static")
                self.assertEqual(body["studio_light"]["color_index"], 3)
                self.assertEqual(body["studio_light"]["brightness"], 3)
                self.assertTrue(body["studio_light"]["side_enabled"])
                self.assertEqual(body["lighting"]["effect_hw"], 1)

                # 5. 读取与修改 87 键映射
                r_km = client.get("/api/keymaps")
                self.assertEqual(r_km.status_code, 200)
                self.assertEqual(len(r_km.json()["keymaps"]["0"]), 87)

                r_set_km = client.post(
                    "/api/keymap",
                    json={"layer": 1, "updates": {"0": {"kind": "consumer", "usage": 0x00E2}}},
                    headers=headers,
                )
                self.assertEqual(r_set_km.status_code, 200)
                self.assertEqual(r_set_km.json()["keymap"]["0"]["kind"], "consumer")

    def test_mock_autostart_is_memory_only_and_never_touches_registry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = MockF87DeviceManager(mode="wireless", battery=82)
            profiles = ProfileStore(root / "mock-profiles")
            token = "mock-autostart-token"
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

            with patch(
                "backend.server.is_autostart_enabled",
                side_effect=AssertionError("mock 模式绝不允许读取真实注册表"),
            ), patch(
                "backend.server.set_autostart",
                side_effect=AssertionError("mock 模式绝不允许写入真实注册表"),
            ):
                with TestClient(app) as client:
                    # 初始内存态为 False
                    r_get0 = client.get("/api/autostart", headers=headers)
                    self.assertEqual(r_get0.status_code, 200)
                    self.assertEqual(r_get0.json(), {"ok": True, "enabled": False})

                    r_st0 = client.get("/api/state")
                    self.assertEqual(r_st0.status_code, 200)
                    self.assertFalse(r_st0.json()["autostart"])

                    # 开启仅修改内存态
                    r_on = client.post("/api/autostart", json={"enabled": True}, headers=headers)
                    self.assertEqual(r_on.status_code, 200)
                    self.assertEqual(r_on.json(), {"ok": True, "enabled": True})

                    self.assertTrue(client.get("/api/autostart", headers=headers).json()["enabled"])
                    self.assertTrue(client.get("/api/state").json()["autostart"])

                    # 出厂重置读取 autostart 同样不碰注册表
                    r_reset = client.post("/api/factory-reset", headers=headers)
                    self.assertEqual(r_reset.status_code, 200)
                    self.assertTrue(r_reset.json()["autostart"])

                    # 关闭回 False
                    r_off = client.post("/api/autostart", json={"enabled": False}, headers=headers)
                    self.assertEqual(r_off.status_code, 200)
                    self.assertEqual(r_off.json(), {"ok": True, "enabled": False})
                    self.assertFalse(client.get("/api/autostart", headers=headers).json()["enabled"])

    def test_allowed_origins_default_same_origin_and_env_dev_opt_in(self) -> None:
        self.assertNotIn("http://127.0.0.1:5173", ALLOWED_ORIGINS)
        self.assertNotIn("http://localhost:5173", ALLOWED_ORIGINS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = MockF87DeviceManager()
            profiles = ProfileStore(root / "p")
            token = "origin-check-token"

            # 1. 默认情况下 dev server 5173 来源必须被拒绝（403）
            with patch.dict(os.environ, {"AULA_ALLOW_DEV_ORIGINS": "", "AULA_DEV_ORIGINS": ""}, clear=False):
                app_strict = create_app(
                    project_root=root,
                    device=dev,
                    profiles=profiles,
                    start_minimized=True,
                    enable_power_monitor=False,
                    session_token=token,
                    allowed_origins={"http://127.0.0.1:18421", "http://localhost:18421"},
                    is_mock=True,
                )
                with TestClient(app_strict) as client:
                    r_5173 = client.post(
                        "/api/autostart",
                        json={"enabled": True},
                        headers={"X-Studio-Token": token, "Origin": "http://127.0.0.1:5173"},
                    )
                    self.assertEqual(r_5173.status_code, 403)

                    r_same = client.post(
                        "/api/autostart",
                        json={"enabled": True},
                        headers={"X-Studio-Token": token, "Origin": "http://127.0.0.1:18421"},
                    )
                    self.assertEqual(r_same.status_code, 200)

            # 2. 显式开启 AULA_ALLOW_DEV_ORIGINS=1 时放行 5173
            with patch.dict(os.environ, {"AULA_ALLOW_DEV_ORIGINS": "1", "AULA_DEV_ORIGINS": ""}, clear=False):
                app_dev = create_app(
                    project_root=root,
                    device=dev,
                    profiles=profiles,
                    start_minimized=True,
                    enable_power_monitor=False,
                    session_token=token,
                    allowed_origins={"http://127.0.0.1:18421", "http://localhost:18421"},
                    is_mock=True,
                )
                with TestClient(app_dev) as client:
                    r_5173_ok = client.post(
                        "/api/autostart",
                        json={"enabled": True},
                        headers={"X-Studio-Token": token, "Origin": "http://127.0.0.1:5173"},
                    )
                    self.assertEqual(r_5173_ok.status_code, 200)

            # 3. 显式配置 AULA_DEV_ORIGINS 时放行自定义来源
            with patch.dict(
                os.environ,
                {"AULA_ALLOW_DEV_ORIGINS": "", "AULA_DEV_ORIGINS": "http://127.0.0.1:4173"},
                clear=False,
            ):
                app_custom = create_app(
                    project_root=root,
                    device=dev,
                    profiles=profiles,
                    start_minimized=True,
                    enable_power_monitor=False,
                    session_token=token,
                    allowed_origins={"http://127.0.0.1:18421", "http://localhost:18421"},
                    is_mock=True,
                )
                with TestClient(app_custom) as client:
                    r_4173_ok = client.post(
                        "/api/autostart",
                        json={"enabled": True},
                        headers={"X-Studio-Token": token, "Origin": "http://127.0.0.1:4173"},
                    )
                    self.assertEqual(r_4173_ok.status_code, 200)

    def test_cross_platform_headless_without_hid_pynput_winreg(self) -> None:
        """模拟非 Windows、无 $DISPLAY 且缺失 hid / pynput / winreg 环境，验证零 ImportError 并正常运行 --mock。"""
        probe_script = textwrap.dedent(
            """
            import os
            import sys
            import tempfile
            from pathlib import Path

            BLOCKED = {"hid", "pynput", "winreg", "ctypes.wintypes"}

            class _BlockFinder:
                def find_spec(self, fullname, path=None, target=None):
                    root = fullname.split(".")[0]
                    if fullname in BLOCKED or root in BLOCKED:
                        raise ModuleNotFoundError(f"Simulated missing module: {fullname}", name=fullname)
                    return None

            sys.platform = "linux"
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            for name in list(sys.modules):
                if name in BLOCKED or name.split(".")[0] in BLOCKED:
                    sys.modules.pop(name, None)
            sys.meta_path.insert(0, _BlockFinder())

            from fastapi.testclient import TestClient
            from backend import autostart, errors, hid_transport, key_listener, mock_device, power_monitor, profiles, server

            assert autostart.is_autostart_enabled() is False
            assert autostart.set_autostart(True, Path("/tmp/fake-project")) is False

            pm = power_monitor.PowerStateMonitor(lambda _inactive: None, lambda: None)
            pm.start()
            pm.stop()

            kl = key_listener.RealtimeKeyListener(lambda _ev: None)
            kl.start()
            assert kl._listener is None
            kl.stop()

            # hid_transport 可安全导入且 re-export DeviceError；仅真机调用才触发延迟导入报错
            assert hid_transport.DeviceError is errors.DeviceError
            real_mgr = hid_transport.F87DeviceManager()
            try:
                real_mgr.ensure_connected(force_scan=True)
            except errors.DeviceError as exc:
                assert "hidapi" in str(exc)
            else:
                raise AssertionError("缺少 hidapi 时真机连接必须抛出 DeviceError")

            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                dev = mock_device.MockF87DeviceManager(mode="wireless", battery=64)
                store = profiles.ProfileStore(tmp_path / "profiles")
                tok = "linux-headless-mock-token"
                app = server.create_app(
                    project_root=tmp_path,
                    device=dev,
                    profiles=store,
                    start_minimized=False,
                    enable_power_monitor=True,
                    session_token=tok,
                    wired_replug_settle_sec=0.0,
                    wired_prime_sec=0.0,
                    allowed_origins={"http://127.0.0.1:18421", "http://localhost:18421"},
                    is_mock=True,
                )
                with TestClient(app) as client:
                    assert client.get("/api/health").json()["mock"] is True
                    assert client.get("/api/state").json()["autostart"] is False
                    r = client.post(
                        "/api/autostart",
                        json={"enabled": True},
                        headers={"X-Studio-Token": tok, "Origin": "http://127.0.0.1:18421"},
                    )
                    assert r.status_code == 200 and r.json()["enabled"] is True
                    assert client.get("/api/autostart").json()["enabled"] is True
            print("CROSS_PLATFORM_OK")
            """
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", probe_script],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("CROSS_PLATFORM_OK", proc.stdout)

    def test_mock_cli_runtime_does_not_pollute_default_data_dir(self) -> None:
        """验证以 app.py --mock --headless 启动时绝不向仓库默认 data/ 写入 .session_token 或 profiles.json。"""
        default_data_dir = REPO_ROOT / "data"
        existed_before = default_data_dir.exists()
        before_files = set(p.name for p in default_data_dir.iterdir()) if existed_before else set()

        port = _pick_free_port()
        token = "mock-cli-isolation-token"
        base_url = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env["AULA_SESSION_TOKEN"] = token

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "app.py"), "--mock", "--headless", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready = False
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    _, err = proc.communicate(timeout=5)
                    self.fail(f"--mock 进程提前退出 (rc={proc.returncode}): stderr={err}")
                try:
                    with opener.open(f"{base_url}/api/health", timeout=2.0) as resp:
                        if resp.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.15)
            if not ready:
                proc.terminate()
                _, err = proc.communicate(timeout=5)
                self.fail(f"mock headless 服务启动超时 (port={port}): stderr={err}")

            # 触发 /api/state（会写入 profiles.json）和 POST /api/autostart
            with opener.open(f"{base_url}/api/state", timeout=3.0) as resp:
                state = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(state["autostart"])

            req = urllib.request.Request(
                f"{base_url}/api/autostart",
                data=json.dumps({"enabled": True}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Studio-Token": token,
                    "Origin": base_url,
                },
                method="POST",
            )
            with opener.open(req, timeout=3.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body["enabled"])

            # 运行期间仓库默认 data/ 绝不能被新建或写入 .session_token / profiles.json
            if not existed_before:
                self.assertFalse(default_data_dir.exists(), "mock 运行期间不应创建仓库默认 data/ 目录")
            else:
                after_files = set(p.name for p in default_data_dir.iterdir())
                self.assertEqual(after_files, before_files)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

        if not existed_before:
            self.assertFalse(default_data_dir.exists(), "mock 退出后仓库默认 data/ 目录仍不应存在")


if __name__ == "__main__":
    unittest.main()
