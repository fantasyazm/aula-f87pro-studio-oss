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

from .keycodes import encode_slot
from .layout import (
    AMBIENT_SPEED_MAX,
    BRIGHTNESS_MAX,
    EFFECT_BY_HW,
    KEY_BY_MATRIX,
    SPEED_MAX,
)

logger = logging.getLogger("f87.profiles")

_IMPORT_MAX_BYTES = 256 * 1024
_MAX_PROFILES = 100
_PROFILE_NAME_MAX_LEN = 64
_SNAPSHOT_WHITELIST_KEYS = ("lighting", "keymaps")
_SNAPSHOT_OPTIONAL_KEYS = ("studio",)
_STUDIO_SNAPSHOT_FIELDS = ("mode", "color_index", "brightness", "speed", "ambient_enabled", "side_enabled")
_STUDIO_MODES = frozenset({"breathe", "static", "off"})
_LIGHTING_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "brightness": (0, BRIGHTNESS_MAX),
    "speed": (0, SPEED_MAX),
    "color_index": (0, 7),
    "side_mode": (0, 3),
    "side_color": (0, 7),
    "side_brightness": (0, BRIGHTNESS_MAX),
    "side_speed": (0, AMBIENT_SPEED_MAX),
    "ambient_mode": (0, 4),
    "ambient_color": (0, 7),
    "ambient_brightness": (0, BRIGHTNESS_MAX),
    "ambient_speed": (0, AMBIENT_SPEED_MAX),
    "os_mode": (0, 2),
    "sleep_seconds": (0, 1200),
}
_KEYMAP_SLOT_FIELDS = frozenset({
    "kind", "mods", "usage", "button", "macro_mode", "count", "macro_index", "raw", "label", "short", "hex",
})


def _require_int_in_range(val: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"配置档字段 {field} 必须为整数: {val!r}")
    if not (lo <= val <= hi):
        raise ValueError(f"配置档字段 {field} 超出有效范围 ({lo}..{hi}): {val}")
    return val


def _require_bool(val: Any, field: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError(f"配置档字段 {field} 必须为布尔值: {val!r}")
    return val


def _normalize_profile_name(raw_name: Any, default: str) -> str:
    if raw_name is None:
        return default
    if not isinstance(raw_name, str):
        raise ValueError("配置档名称必须是字符串")
    cleaned = raw_name.strip()
    if len(cleaned) > _PROFILE_NAME_MAX_LEN:
        raise ValueError(f"配置档名称长度不能超过 {_PROFILE_NAME_MAX_LEN} 个字符")
    return cleaned or default


def _sanitize_lighting(raw_lt: Any) -> dict[str, Any]:
    if not isinstance(raw_lt, dict):
        raise ValueError("配置档的 lighting 字段必须是 JSON 对象")
    cleaned: dict[str, Any] = {}
    if "effect_hw" in raw_lt and raw_lt["effect_hw"] is not None:
        ef = raw_lt["effect_hw"]
        if isinstance(ef, bool) or not isinstance(ef, int) or (ef not in EFFECT_BY_HW and ef != 32):
            raise ValueError(f"配置档字段 lighting.effect_hw 非法: {ef!r}")
        cleaned["effect_hw"] = ef
    for field, (lo, hi) in _LIGHTING_INT_BOUNDS.items():
        if field in raw_lt and raw_lt[field] is not None:
            cleaned[field] = _require_int_in_range(raw_lt[field], f"lighting.{field}", lo, hi)
    for bfield in ("win_lock", "rainbow"):
        if bfield in raw_lt and raw_lt[bfield] is not None:
            cleaned[bfield] = _require_bool(raw_lt[bfield], f"lighting.{bfield}")
    if "slots" in raw_lt and raw_lt["slots"] is not None:
        raw_slots = raw_lt["slots"]
        if not isinstance(raw_slots, dict):
            raise ValueError("配置档字段 lighting.slots 必须是 JSON 对象")
        clean_slots: dict[str, dict[str, int]] = {}
        for sk, sv in raw_slots.items():
            if isinstance(sk, bool):
                raise ValueError(f"配置档字段 lighting.slots 键非法: {sk!r}")
            try:
                ef_id = int(sk)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"配置档字段 lighting.slots 键非法: {sk!r}") from exc
            if ef_id not in EFFECT_BY_HW:
                raise ValueError(f"配置档字段 lighting.slots 含未知灯效 ID: {ef_id}")
            if not isinstance(sv, dict):
                raise ValueError(f"配置档字段 lighting.slots[{sk}] 必须是 JSON 对象")
            clean_slot: dict[str, int] = {}
            if "brightness" in sv and sv["brightness"] is not None:
                clean_slot["brightness"] = _require_int_in_range(sv["brightness"], f"lighting.slots[{sk}].brightness", 0, BRIGHTNESS_MAX)
            if "speed" in sv and sv["speed"] is not None:
                clean_slot["speed"] = _require_int_in_range(sv["speed"], f"lighting.slots[{sk}].speed", 0, SPEED_MAX)
            if "color" in sv and sv["color"] is not None:
                clean_slot["color"] = _require_int_in_range(sv["color"], f"lighting.slots[{sk}].color", 0, 7)
            clean_slots[str(ef_id)] = clean_slot
        cleaned["slots"] = clean_slots
    return cleaned


def _sanitize_keymaps(raw_km: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_km, dict):
        raise ValueError("配置档的 keymaps 字段必须是 JSON 对象")
    cleaned: dict[str, dict[str, Any]] = {}
    for layer_key, layer_map in raw_km.items():
        if layer_key not in ("0", "1"):
            raise ValueError(f"配置档含不支持的键层标识: {layer_key!r}")
        if not isinstance(layer_map, dict):
            raise ValueError(f"配置档键层 keymaps[{layer_key}] 必须是 JSON 对象")
        clean_layer: dict[str, Any] = {}
        for k_str, spec in layer_map.items():
            if isinstance(k_str, bool):
                raise ValueError(f"非法按键矩阵索引: {k_str!r}")
            try:
                idx = int(k_str)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"非法按键矩阵索引: {k_str!r}") from exc
            if idx not in KEY_BY_MATRIX:
                raise ValueError(f"非法按键矩阵索引（不在 87 键白名单内）: {idx}")
            if not isinstance(spec, dict):
                raise ValueError(f"键层 {layer_key} 按键 {idx} 映射规范必须是 JSON 对象")
            if layer_key == "0" and idx == 59 and spec.get("kind") != "fn":
                raise ValueError("为防止失去切层能力，禁止在基础层覆盖 Fn 键")
            encode_slot(spec)
            clean_layer[str(idx)] = {k: v for k, v in spec.items() if k in _KEYMAP_SLOT_FIELDS}
        cleaned[layer_key] = clean_layer
    return cleaned


def _sanitize_studio(raw_st: Any) -> dict[str, Any]:
    if not isinstance(raw_st, dict):
        raise ValueError("配置档的 studio 字段必须是 JSON 对象")
    cleaned: dict[str, Any] = {}
    if "mode" in raw_st and raw_st["mode"] is not None:
        if not isinstance(raw_st["mode"], str) or raw_st["mode"] not in _STUDIO_MODES:
            raise ValueError(f"配置档字段 studio.mode 非法: {raw_st['mode']!r}")
        cleaned["mode"] = raw_st["mode"]
    if "color_index" in raw_st and raw_st["color_index"] is not None:
        cleaned["color_index"] = _require_int_in_range(raw_st["color_index"], "studio.color_index", 0, 8)
    if "brightness" in raw_st and raw_st["brightness"] is not None:
        cleaned["brightness"] = _require_int_in_range(raw_st["brightness"], "studio.brightness", 0, BRIGHTNESS_MAX)
    if "speed" in raw_st and raw_st["speed"] is not None:
        cleaned["speed"] = _require_int_in_range(raw_st["speed"], "studio.speed", 0, SPEED_MAX)
    for bfield in ("ambient_enabled", "side_enabled"):
        if bfield in raw_st and raw_st[bfield] is not None:
            cleaned[bfield] = _require_bool(raw_st[bfield], f"studio.{bfield}")
    return cleaned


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

    @staticmethod
    def sanitize_snapshot(raw_snap: Any, *, require_all_keys: bool = True) -> dict[str, Any]:
        """强校验并清洗配置档快照：256 KB 体积限制 + 顶层白名单 + lighting/keymaps/studio 深层类型与值域校验。"""
        if not isinstance(raw_snap, dict):
            raise ValueError("配置档 snapshot 字段必须是 JSON 对象")
        raw_bytes = json.dumps(raw_snap, ensure_ascii=False).encode("utf-8")
        if len(raw_bytes) > _IMPORT_MAX_BYTES:
            raise ValueError("配置档快照大小超过 256 KB 限制")

        if require_all_keys:
            missing = [k for k in _SNAPSHOT_WHITELIST_KEYS if k not in raw_snap]
            if missing:
                raise ValueError(f"导入配置缺少必要字段: {', '.join(missing)}")

        cleaned: dict[str, Any] = {}
        if "lighting" in raw_snap:
            if raw_snap["lighting"] is None:
                if require_all_keys:
                    raise ValueError("配置档的 lighting 字段必须是 JSON 对象")
                cleaned["lighting"] = None
            else:
                cleaned["lighting"] = _sanitize_lighting(raw_snap["lighting"])

        if "keymaps" in raw_snap:
            if raw_snap["keymaps"] is None:
                if require_all_keys:
                    raise ValueError("配置档的 keymaps 字段必须是 JSON 对象")
                cleaned["keymaps"] = None
            else:
                cleaned["keymaps"] = _sanitize_keymaps(raw_snap["keymaps"])

        for opt_k in _SNAPSHOT_OPTIONAL_KEYS:
            if opt_k in raw_snap and raw_snap[opt_k] is not None:
                if opt_k == "studio":
                    cleaned["studio"] = _sanitize_studio(raw_snap[opt_k])

        return cleaned

    def create_profile(
        self,
        name: Any,
        snapshot: dict[str, Any],
        set_active: bool = True,
        *,
        require_all_keys: bool = False,
    ) -> dict[str, Any]:
        prof_name = _normalize_profile_name(name, "未命名配置")
        cleaned_snap = self.sanitize_snapshot(snapshot, require_all_keys=require_all_keys)
        with self._lock:
            if len(self._data["profiles"]) >= _MAX_PROFILES:
                raise ValueError(f"配置档数量已达上限 ({_MAX_PROFILES})")
            now = int(time.time())
            prof = {
                "id": uuid.uuid4().hex[:10],
                "name": prof_name,
                "created_at": now,
                "updated_at": now,
                "snapshot": cleaned_snap,
            }
            self._data["profiles"].append(prof)
            if set_active:
                self._data["active_id"] = prof["id"]
            self._save()
            return prof

    def update_profile_snapshot(self, pid: str, snapshot: dict[str, Any]) -> dict[str, Any]:
        cleaned_snap = self.sanitize_snapshot(snapshot, require_all_keys=False)
        with self._lock:
            p = self.get_profile(pid)
            if not p:
                raise KeyError("配置档不存在")
            p["snapshot"], p["updated_at"] = cleaned_snap, int(time.time())
            self._save()
            return p

    def rename_profile(self, pid: str, new_name: Any) -> dict[str, Any]:
        with self._lock:
            p = self.get_profile(pid)
            if not p:
                raise KeyError("配置档不存在")
            p["name"] = _normalize_profile_name(new_name, p["name"])
            p["updated_at"] = int(time.time())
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

        prof_name = _normalize_profile_name(payload.get("name"), "导入配置")
        if "snapshot" in payload:
            raw_snap = payload["snapshot"]
            if not isinstance(raw_snap, dict):
                raise ValueError("导入配置的 snapshot 字段必须是 JSON 对象")
        else:
            raw_snap = payload

        cleaned_snap = self.sanitize_snapshot(raw_snap, require_all_keys=True)
        return self.create_profile(prof_name, cleaned_snap, set_active=False, require_all_keys=True)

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
