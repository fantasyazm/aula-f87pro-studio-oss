import React, { useRef, useState } from "react";
import {
  Check,
  Clock,
  Download,
  FolderKanban,
  Lock,
  Monitor,
  Pencil,
  Plus,
  Power,
  RotateCcw,
  Save,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import type { AppMeta, LightingState, ProfileItem } from "../types";
import { api } from "../api";

interface DevicePanelProps {
  meta: AppMeta;
  lighting: LightingState;
  profiles: ProfileItem[];
  activeProfileId: string | null;
  autostart: boolean;
  busy: boolean;
  onPatchLighting: (
    patch: Partial<{
      win_lock: boolean;
      os_mode: number;
      sleep_seconds: number;
    }>
  ) => void;
  onCreateProfile: (name: string) => void;
  onSaveCurrentToProfile: (id: string) => void;
  onRenameProfile: (id: string, name: string) => void;
  onApplyProfile: (id: string) => void;
  onDeleteProfile: (id: string) => void;
  onImportProfile: (payload: Record<string, unknown>) => void;
  onToggleAutostart: (enabled: boolean) => void;
  onFactoryReset: () => void;
  onToast: (text: string, kind?: "ok" | "err") => void;
}

export const DevicePanel: React.FC<DevicePanelProps> = React.memo(
  ({
    meta,
    lighting,
    profiles,
    activeProfileId,
    autostart,
    busy,
    onPatchLighting,
    onCreateProfile,
    onSaveCurrentToProfile,
    onRenameProfile,
    onApplyProfile,
    onDeleteProfile,
    onImportProfile,
    onToggleAutostart,
    onFactoryReset,
    onToast,
  }) => {
    const [newName, setNewName] = useState("");
    const [confirmReset, setConfirmReset] = useState(false);
    const [editingId, setEditingId] = useState<string | null>(null);
    const [editingName, setEditingName] = useState("");
    const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
    const fileInputRef = useRef<HTMLInputElement | null>(null);

    const exportProfile = async (prof: ProfileItem) => {
      try {
        const full = await api.exportProfile(prof.id);
        const blob = new Blob([JSON.stringify(full, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `aula-f87pro-${prof.name}.json`;
        a.click();
        URL.revokeObjectURL(url);
        onToast(`已导出「${prof.name}」`);
      } catch (err) {
        onToast(err instanceof Error ? err.message : "导出配置档失败，请稍后重试", "err");
      }
    };

    const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        onImportProfile(parsed);
      } catch {
        onToast("配置文件 JSON 格式无效", "err");
      } finally {
        e.target.value = "";
      }
    };

    const submitCreate = () => {
      const trimmed = newName.trim();
      if (!trimmed || busy) return;
      onCreateProfile(trimmed);
      setNewName("");
    };

    const submitRename = (id: string) => {
      const trimmed = editingName.trim();
      setEditingId(null);
      if (trimmed) onRenameProfile(id, trimmed);
    };

    return (
      <div className="panel-enter grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* 左侧 6 列：硬件参数与系统设置 */}
        <section className="studio-card space-y-4 rounded-2xl p-5 lg:col-span-6">
          <h2 className="text-sm font-semibold text-[#18181B]">硬件参数与系统集成</h2>

          {/* 无线休眠时长 */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-medium text-[#3F3F46]">
                <Clock className="h-3.5 w-3.5 text-[#71717A]" />
                2.4G / 无线自动休眠时间
              </span>
              <span className="text-xs font-medium text-[#52525B]">
                {meta.sleep_options.find((s) => s.seconds === lighting.sleep_seconds)?.label ??
                  `${lighting.sleep_seconds}s`}
              </span>
            </div>
            <div className="grid grid-cols-5 gap-1.5">
              {meta.sleep_options.map((opt) => (
                <button
                  key={opt.seconds}
                  type="button"
                  disabled={busy}
                  onClick={() => onPatchLighting({ sleep_seconds: opt.seconds })}
                  className={`btn-tactile rounded-lg border py-1.5 text-[11px] font-medium disabled:opacity-45 ${
                    lighting.sleep_seconds === opt.seconds
                      ? "border-[#18181B] bg-[#18181B] text-white shadow-xs"
                      : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#C5C5BC] hover:bg-white"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="h-px bg-[#ECECE6]" />

          {/* 系统模式与 Win 键锁 */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-2">
              <span className="flex items-center gap-1.5 text-xs font-medium text-[#3F3F46]">
                <Monitor className="h-3.5 w-3.5 text-[#71717A]" />
                键盘系统布局模式
              </span>
              <div className="flex gap-1.5">
                {meta.os_modes.map((om) => (
                  <button
                    key={om.value}
                    type="button"
                    disabled={busy}
                    onClick={() => onPatchLighting({ os_mode: om.value })}
                    className={`btn-tactile flex-1 rounded-lg border py-1.5 text-xs font-medium disabled:opacity-45 ${
                      lighting.os_mode === om.value
                        ? "border-[#18181B] bg-[#18181B] text-white shadow-xs"
                        : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#C5C5BC] hover:bg-white"
                    }`}
                  >
                    {om.label}
                  </button>
                ))}
              </div>
            </div>

            <button
              type="button"
              role="switch"
              aria-checked={lighting.win_lock}
              disabled={busy}
              onClick={() => onPatchLighting({ win_lock: !lighting.win_lock })}
              className="btn-tactile flex items-center justify-between rounded-xl border border-[#E2E2DB] bg-[#F8F8F5] px-3.5 py-2.5 text-left hover:border-[#C8C8BF] hover:bg-white disabled:opacity-45"
            >
              <div>
                <div className="flex items-center gap-1.5 text-xs font-medium text-[#18181B]">
                  <Lock className="h-3.5 w-3.5 text-[#71717A]" />
                  锁定 Win 键
                </div>
                <p className="text-[11px] text-[#71717A]">防止游戏误触弹出开始菜单</p>
              </div>
              <span
                className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors duration-200 ${
                  lighting.win_lock ? "bg-[#E5532D]" : "bg-[#D4D4CC]"
                }`}
              >
                <span
                  className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                    lighting.win_lock ? "translate-x-[18px]" : "translate-x-[3px]"
                  }`}
                />
              </span>
            </button>
          </div>

          <div className="h-px bg-[#ECECE6]" />

          {/* 开机自启 & 恢复出厂 */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              role="switch"
              aria-checked={autostart}
              disabled={busy}
              onClick={() => onToggleAutostart(!autostart)}
              className="btn-tactile flex items-center gap-3 rounded-xl border border-transparent px-1 py-1 text-left hover:bg-[#F8F8F5] disabled:opacity-45"
            >
              <Power className="h-4 w-4 text-[#52525B]" />
              <div>
                <div className="text-xs font-medium text-[#18181B]">开机静默自启至系统托盘</div>
                <div className="text-[11px] text-[#71717A]">随 Windows 登录后台常驻，托盘随时切灯/换档</div>
              </div>
              <span
                className={`relative ml-1 inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors duration-200 ${
                  autostart ? "bg-[#18181B]" : "bg-[#D4D4CC]"
                }`}
              >
                <span
                  className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                    autostart ? "translate-x-[18px]" : "translate-x-[3px]"
                  }`}
                />
              </span>
            </button>

            {!confirmReset ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmReset(true)}
                className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#E2E2DB] px-3 py-1.5 text-xs font-medium text-[#71717A] hover:border-[#DC2626] hover:text-[#DC2626] disabled:opacity-45"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                恢复出厂设置
              </button>
            ) : (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setConfirmReset(false);
                    onFactoryReset();
                  }}
                  className="btn-tactile rounded-lg bg-[#DC2626] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#B91C1C]"
                >
                  确认恢复出厂
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmReset(false)}
                  className="btn-tactile rounded-lg border border-[#E2E2DB] px-2.5 py-1.5 text-xs text-[#52525B] hover:border-[#18181B]"
                >
                  取消
                </button>
              </div>
            )}
          </div>
        </section>

        {/* 右侧 6 列：本地多配置档管理 */}
        <section className="studio-card flex flex-col justify-between gap-3 rounded-2xl p-5 lg:col-span-6">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FolderKanban className="h-4 w-4 text-[#E5532D]" />
                <h2 className="text-sm font-semibold text-[#18181B]">本地配置档库</h2>
              </div>
              <div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="application/json"
                  onChange={handleFileChange}
                  className="hidden"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => fileInputRef.current?.click()}
                  className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#E2E2DB] bg-[#FAFAF8] px-2.5 py-1 text-xs font-medium text-[#3F3F46] hover:border-[#18181B] hover:bg-white disabled:opacity-45"
                >
                  <Upload className="h-3.5 w-3.5" />
                  导入 JSON
                </button>
              </div>
            </div>

            <div className="flex gap-2">
              <input
                type="text"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") submitCreate();
                }}
                placeholder="输入新配置档名称，如 编码专注 / FPS 竞技..."
                className="flex-1 rounded-xl border border-[#E2E2DB] bg-[#FAFAF8] px-3 py-2 text-xs text-[#18181B] placeholder:text-[#A1A1AA] transition-colors focus:border-[#18181B] focus:bg-white focus:outline-none"
              />
              <button
                type="button"
                disabled={!newName.trim() || busy}
                onClick={submitCreate}
                className="btn-tactile inline-flex items-center gap-1 rounded-xl bg-[#18181B] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#27272A] disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" />
                存为新档
              </button>
            </div>

            <div className="max-h-[198px] space-y-2 overflow-y-auto pr-1">
              {profiles.map((p) => {
                const isActive = p.id === activeProfileId;
                const isEditing = editingId === p.id;
                const isDeleting = confirmDeleteId === p.id;

                return (
                  <div
                    key={p.id}
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 transition-colors ${
                      isActive ? "border-[#18181B] bg-[#F8F8F5]" : "border-[#E3E3DC] bg-white hover:border-[#C5C5BC]"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            type="text"
                            autoFocus
                            value={editingName}
                            onChange={(e) => setEditingName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") submitRename(p.id);
                              else if (e.key === "Escape") setEditingId(null);
                            }}
                            className="w-full max-w-[180px] rounded-lg border border-[#18181B] bg-white px-2 py-1 text-xs font-medium text-[#18181B] focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => submitRename(p.id)}
                            title="确认重命名"
                            className="btn-tactile rounded-lg bg-[#18181B] p-1 text-white"
                          >
                            <Check className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            title="取消"
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white p-1 text-[#52525B]"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-[#18181B]">
                          <span className="truncate">{p.name}</span>
                          {isActive && (
                            <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-[#E5532D]/12 px-1.5 py-0.5 text-[10px] font-medium text-[#C94320]">
                              <Check className="h-2.5 w-2.5" />
                              当前
                            </span>
                          )}
                        </div>
                      )}
                    </div>

                    {isDeleting ? (
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setConfirmDeleteId(null);
                            onDeleteProfile(p.id);
                          }}
                          className="btn-tactile rounded-lg bg-[#DC2626] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#B91C1C]"
                        >
                          确认删除
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white px-2 py-1 text-[11px] text-[#52525B]"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      !isEditing && (
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onApplyProfile(p.id)}
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white px-2.5 py-1 text-[11px] font-medium text-[#18181B] hover:border-[#18181B] disabled:opacity-45"
                          >
                            应用
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                              setConfirmDeleteId(null);
                              setEditingId(p.id);
                              setEditingName(p.name);
                            }}
                            title="重命名配置档"
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white p-1.5 text-[#52525B] hover:border-[#18181B] hover:text-[#18181B] disabled:opacity-45"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onSaveCurrentToProfile(p.id)}
                            title="用当前键盘设置覆盖此配置档"
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white p-1.5 text-[#52525B] hover:border-[#18181B] hover:text-[#18181B] disabled:opacity-45"
                          >
                            <Save className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void exportProfile(p)}
                            title="导出 JSON 备份"
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white p-1.5 text-[#52525B] hover:border-[#18181B] hover:text-[#18181B]"
                          >
                            <Download className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={busy || profiles.length <= 1}
                            onClick={() => setConfirmDeleteId(p.id)}
                            title="删除配置档"
                            className="btn-tactile rounded-lg border border-[#E2E2DB] bg-white p-1.5 text-[#A1A1AA] hover:border-[#DC2626] hover:text-[#DC2626] disabled:opacity-30"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      )
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </div>
    );
  }
);

DevicePanel.displayName = "DevicePanel";
