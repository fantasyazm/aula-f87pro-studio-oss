"""本地多配置档存储管理（新建、切换、重命名、删除、导入/导出 JSON）。"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger("f87.profiles")

_IMPORT_MAX_BYTES = 256 * 1024
_SNAPSHOT_WHITELIST_KEYS = ("lighting", "keymaps")
_SNAPSHOT_OPTIONAL_KEYS = ("studio",)
_STUDIO_SNAPSHOT_FIELDS = ("mode", "color_index", "brightness", "speed", "ambient_enabled", "side_enabled")


class ProfileStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.file_path = data_dir / "profiles.json"
        self.bak_path = data_dir / "profiles.json.bak"
        self._data: dict[str, Any] = {"active_id": None, "profiles": []}

        loaded = False
        if self.file_path.exists():
            try:
                d = json.loads(self.file_path.read_text(encoding="utf-8"))
                if self._is_valid_store_data(d):
                    self._data = d
                    loaded = True
                else:
                    logger.warning("配置文件 %s 结构不合法，尝试从备份恢复", self.file_path)
            except Exception as exc:
                logger.warning("读取配置文件 %s 失败 (%s)，尝试从备份恢复", self.file_path, exc)

        if not loaded and self.bak_path.exists():
            try:
                d = json.loads(self.bak_path.read_text(encoding="utf-8"))
                if self._is_valid_store_data(d):
                    self._data = d
                    logger.warning("已从备份文件 %s 恢复配置档数据", self.bak_path)
                else:
                    logger.warning("备份文件 %s 结构不合法，将使用空配置初始化", self.bak_path)
            except Exception as exc:
                logger.warning("读取备份文件 %s 失败 (%s)，将使用空配置初始化", self.bak_path, exc)

    @staticmethod
    def _is_valid_store_data(data: Any) -> bool:
        return isinstance(data, dict) and isinstance(data.get("profiles"), list)

    def _save(self) -> None:
        with self._lock:
            tmp_path = self.file_path.with_name(f"{self.file_path.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            if self.file_path.exists():
                try:
                    shutil.copy2(self.file_path, self.bak_path)
                except Exception as exc:
                    logger.warning("备份配置档到 %s 失败: %s", self.bak_path, exc)
            os.replace(tmp_path, self.file_path)

    @staticmethod
    def _extract_snapshot(state: dict[str, Any]) -> dict[str, Any]:
        snap: dict[str, Any] = {k: state.get(k) for k in _SNAPSHOT_WHITELIST_KEYS}
        st = state.get("studio_light") or state.get("studio")
        if isinstance(st, dict):
            snap["studio"] = {k: st[k] for k in _STUDIO_SNAPSHOT_FIELDS if k in st}
        return snap

    def ensure_default(self, state: dict[str, Any] | None) -> list[dict[str, Any]]:
        with self._lock:
            if not self._data["profiles"] and state and state.get("lighting"):
                self.create_profile("日常默认", self._extract_snapshot(state), set_active=True)
            return list(self._data["profiles"])

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._data["profiles"])

    def get_active_id(self) -> str | None:
        with self._lock:
            return self._data.get("active_id")

    def get_profile(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            return next((p for p in self._data["profiles"] if p["id"] == pid), None)

    def create_profile(self, name: str, snapshot: dict[str, Any], set_active: bool = True) -> dict[str, Any]:
        with self._lock:
            now = int(time.time())
            prof = {
                "id": uuid.uuid4().hex[:10],
                "name": name.strip() or "未命名配置",
                "created_at": now,
                "updated_at": now,
                "snapshot": snapshot,
            }
            self._data["profiles"].append(prof)
            if set_active:
                self._data["active_id"] = prof["id"]
            self._save()
            return prof

    def update_profile_snapshot(self, pid: str, snapshot: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            p = self.get_profile(pid)
            if not p:
                raise KeyError("配置档不存在")
            p["snapshot"], p["updated_at"] = snapshot, int(time.time())
            self._save()
            return p

    def rename_profile(self, pid: str, new_name: str) -> dict[str, Any]:
        with self._lock:
            p = self.get_profile(pid)
            if not p:
                raise KeyError("配置档不存在")
            p["name"], p["updated_at"] = new_name.strip() or p["name"], int(time.time())
            self._save()
            return p

    def delete_profile(self, pid: str) -> None:
        with self._lock:
            self._data["profiles"] = [p for p in self._data["profiles"] if p["id"] != pid]
            if self._data.get("active_id") == pid:
                self._data["active_id"] = self._data["profiles"][0]["id"] if self._data["profiles"] else None
            self._save()

    def set_active(self, pid: str) -> None:
        with self._lock:
            if self.get_profile(pid):
                self._data["active_id"] = pid
                self._save()

    def import_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("导入配置数据必须是 JSON 对象")
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if len(raw_bytes) > _IMPORT_MAX_BYTES:
            raise ValueError("导入配置大小超过 256 KB 限制")

        if "snapshot" in payload:
            raw_snap = payload["snapshot"]
            if not isinstance(raw_snap, dict):
                raise ValueError("导入配置的 snapshot 字段必须是 JSON 对象")
        else:
            raw_snap = payload

        missing = [k for k in _SNAPSHOT_WHITELIST_KEYS if k not in raw_snap]
        if missing:
            raise ValueError(f"导入配置缺少必要字段: {', '.join(missing)}")
        if not isinstance(raw_snap["lighting"], dict):
            raise ValueError("导入配置的 lighting 字段必须是 JSON 对象")
        if not isinstance(raw_snap["keymaps"], dict):
            raise ValueError("导入配置的 keymaps 字段必须是 JSON 对象")

        cleaned_snap: dict[str, Any] = {k: raw_snap[k] for k in _SNAPSHOT_WHITELIST_KEYS}
        for opt_k in _SNAPSHOT_OPTIONAL_KEYS:
            if opt_k in raw_snap and isinstance(raw_snap[opt_k], dict):
                cleaned_snap[opt_k] = {
                    k: raw_snap[opt_k][k] for k in _STUDIO_SNAPSHOT_FIELDS if k in raw_snap[opt_k]
                }
        with self._lock:
            return self.create_profile(str(payload.get("name", "导入配置")), cleaned_snap, set_active=False)

    def get_last_battery(self) -> int | None:
        with self._lock:
            val = self._data.get("last_battery")
            return int(val) if isinstance(val, (int, float)) and 0 <= int(val) <= 100 else None

    def set_last_battery(self, battery: int) -> None:
        with self._lock:
            b = max(0, min(100, int(battery)))
            if self._data.get("last_battery") != b:
                self._data["last_battery"] = b
                self._save()
