import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  Ban,
  Keyboard,
  Layers,
  Loader2,
  Mouse,
  RefreshCw,
  RotateCcw,
  Terminal,
  Volume2,
} from "lucide-react";
import type { AppMeta, KeyDef, KeySlot } from "../types";

interface KeymapPanelProps {
  meta: AppMeta;
  layer: 0 | 1;
  selectedKey: KeyDef | null;
  currentSlot: KeySlot | null;
  busy: boolean;
  loading: boolean;
  error: string | null;
  onRetryLoad: () => void;
  onLayerChange: (layer: 0 | 1) => void;
  onAssignKey: (matrix: number, spec: Record<string, unknown>) => void;
}

type SubCat = "key" | "shortcut" | "consumer" | "mouse";

const MOD_FLAGS = [
  { bit: 0x01, label: "Ctrl" },
  { bit: 0x02, label: "Shift" },
  { bit: 0x04, label: "Alt" },
  { bit: 0x08, label: "Win" },
];

export const KeymapPanel: React.FC<KeymapPanelProps> = React.memo(
  ({
    meta,
    layer,
    selectedKey,
    currentSlot,
    busy,
    loading,
    error,
    onRetryLoad,
    onLayerChange,
    onAssignKey,
  }) => {
    const [subCat, setSubCat] = useState<SubCat>("key");
    const [mods, setMods] = useState<number>(0);
    const [search, setSearch] = useState("");

    const keyChoices = useMemo(() => {
      const q = search.trim().toLowerCase();
      return Object.entries(meta.hid_keys)
        .map(([codeStr, name]) => ({ code: Number(codeStr), name }))
        .filter((it) => !q || it.name.toLowerCase().includes(q));
    }, [meta.hid_keys, search]);

    const toggleMod = (bit: number) => {
      setMods((prev) => (prev & bit ? prev & ~bit : prev | bit));
    };

    const restoreSelectedKey = () => {
      if (!selectedKey) return;
      if (layer === 0) {
        if (selectedKey.is_fn) {
          onAssignKey(selectedKey.matrix, { kind: "fn" });
        } else {
          onAssignKey(selectedKey.matrix, { kind: "key", usage: selectedKey.hid_default, mods: 0 });
        }
      } else {
        onAssignKey(selectedKey.matrix, { kind: "none" });
      }
    };

    const canAssign = Boolean(selectedKey && !busy && !loading && !(layer === 0 && selectedKey.is_fn));

    return (
      <div className="panel-enter grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* 左侧 4 列：当前层与选中键状态 */}
        <section className="studio-card flex flex-col justify-between gap-4 rounded-2xl p-5 lg:col-span-4">
          <div className="space-y-4">
            <div>
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-[#18181B]">
                <Layers className="h-3.5 w-3.5 text-[#E5532D]" />
                编辑按键层
              </div>
              <div className="relative grid grid-cols-2 rounded-xl border border-[#E2E2DB] bg-[#EFEFEA] p-1 shadow-[inset_0_1px_2px_rgba(24,24,27,0.05)]">
                <div
                  aria-hidden="true"
                  style={{ transform: `translateX(${layer * 100}%)` }}
                  className="pointer-events-none absolute inset-y-1 left-1 w-[calc((100%-8px)/2)] rounded-lg bg-white shadow-[0_1px_3px_rgba(24,24,27,0.1)] transition-transform duration-250 ease-[cubic-bezier(0.22,1,0.36,1)]"
                />
                <button
                  type="button"
                  onClick={() => onLayerChange(0)}
                  className={`relative z-10 rounded-lg py-2 text-xs font-medium transition-colors ${
                    layer === 0 ? "text-[#18181B]" : "text-[#71717A] hover:text-[#18181B]"
                  }`}
                >
                  基础键层 (L0)
                </button>
                <button
                  type="button"
                  onClick={() => onLayerChange(1)}
                  className={`relative z-10 rounded-lg py-2 text-xs font-medium transition-colors ${
                    layer === 1 ? "text-[#18181B]" : "text-[#71717A] hover:text-[#18181B]"
                  }`}
                >
                  FN1 组合层 (L1)
                </button>
              </div>
            </div>

            {error ? (
              <div className="flex flex-col items-start gap-2.5 rounded-xl border border-[#F3D5CC] bg-[#FFF8F6] p-3.5 text-xs text-[#9A3412]">
                <div className="flex items-center gap-2 font-medium">
                  <AlertCircle className="h-4 w-4 shrink-0 text-[#E5532D]" />
                  <span>{error}</span>
                </div>
                <button
                  type="button"
                  onClick={onRetryLoad}
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#18181B] px-3 py-1.5 text-[11px] font-medium text-white hover:bg-[#27272A]"
                >
                  <RefreshCw className="h-3 w-3" />
                  重新读取键层
                </button>
              </div>
            ) : (
              <div className="rounded-xl border border-[#E5E5DE] bg-[#F8F8F5] p-4">
                {selectedKey ? (
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-[#71717A]">当前选中键帽</span>
                      <span className="font-mono text-[11px] text-[#71717A]">矩阵 #{selectedKey.matrix}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="inline-flex min-w-[44px] items-center justify-center rounded-lg border border-[#D4D4CB] bg-white px-2.5 py-1.5 text-base font-semibold tracking-tight text-[#18181B] shadow-[0_2px_0_#CECEC5]">
                        {selectedKey.label}
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-lg bg-[#E5532D]/10 px-2.5 py-1 text-xs font-medium text-[#C94320]">
                        {loading && <Loader2 className="h-3 w-3 animate-spin" />}
                        {loading ? "读取中…" : currentSlot?.label ?? "未读取"}
                      </span>
                    </div>
                    {selectedKey.is_fn && layer === 0 && (
                      <p className="text-[11px] text-[#B45309]">
                        基础层 Fn 键受系统保护，防止覆盖后无法切层。
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="py-3 text-center text-xs text-[#71717A]">
                    请点击上方键盘任意键帽开始指派功能
                  </p>
                )}
              </div>
            )}
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              disabled={!canAssign}
              onClick={() => selectedKey && onAssignKey(selectedKey.matrix, { kind: "none" })}
              className="btn-tactile flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-[#E2E2DB] bg-white py-2 text-xs font-medium text-[#52525B] hover:border-[#18181B] hover:text-[#18181B] disabled:opacity-40"
            >
              <Ban className="h-3.5 w-3.5" />
              禁用此键
            </button>
            <button
              type="button"
              disabled={!selectedKey || busy || loading}
              onClick={restoreSelectedKey}
              className="btn-tactile flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-[#E2E2DB] bg-[#F8F8F5] py-2 text-xs font-medium text-[#18181B] hover:border-[#18181B] hover:bg-white disabled:opacity-40"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              还原默认
            </button>
          </div>
        </section>

        {/* 右侧 8 列：功能指派器 */}
        <section className="studio-card rounded-2xl p-5 lg:col-span-8">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {(
                [
                  ["key", "单键 / 组合键", Keyboard],
                  ["shortcut", "快捷命令", Terminal],
                  ["consumer", "多媒体", Volume2],
                  ["mouse", "鼠标键", Mouse],
                ] as const
              ).map(([id, label, Icon]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setSubCat(id)}
                  className={`btn-tactile inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium ${
                    subCat === id
                      ? "border-[#18181B] bg-[#18181B] text-white shadow-xs"
                      : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#C5C5BC] hover:text-[#18181B]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {label}
                </button>
              ))}
            </div>

            {subCat === "key" && (
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="筛选键名，如 F12 / Enter..."
                className="w-44 rounded-lg border border-[#E2E2DB] bg-[#FAFAF8] px-2.5 py-1.5 text-xs text-[#18181B] placeholder:text-[#A1A1AA] transition-colors focus:border-[#18181B] focus:bg-white focus:outline-none"
              />
            )}
          </div>

          {subCat === "key" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-[#71717A]">附加修饰键：</span>
                {MOD_FLAGS.map((m) => (
                  <button
                    key={m.bit}
                    type="button"
                    onClick={() => toggleMod(m.bit)}
                    className={`btn-tactile rounded-md border px-2.5 py-1 text-xs font-medium ${
                      mods & m.bit
                        ? "border-[#E5532D] bg-[#E5532D]/10 text-[#C94320]"
                        : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#C5C5BC]"
                    }`}
                  >
                    + {m.label}
                  </button>
                ))}
                {mods !== 0 && (
                  <button
                    type="button"
                    onClick={() => setMods(0)}
                    className="text-[11px] text-[#71717A] underline hover:text-[#18181B]"
                  >
                    清空修饰键
                  </button>
                )}
              </div>

              <div className="grid max-h-[192px] grid-cols-4 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-6">
                {keyChoices.map((kc) => (
                  <button
                    key={kc.code}
                    type="button"
                    disabled={!canAssign}
                    onClick={() =>
                      selectedKey &&
                      onAssignKey(selectedKey.matrix, {
                        kind: "key",
                        usage: kc.code,
                        mods,
                      })
                    }
                    className="btn-tactile truncate rounded-lg border border-[#E2E2DB] bg-[#FAFAF8] px-1.5 py-2 text-center text-[11px] font-medium text-[#27272A] hover:border-[#18181B] hover:bg-white disabled:opacity-40"
                  >
                    {kc.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {subCat === "shortcut" && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {meta.shortcut_presets.map((sc) => (
                <button
                  key={sc.label}
                  type="button"
                  disabled={!canAssign}
                  onClick={() =>
                    selectedKey &&
                    onAssignKey(selectedKey.matrix, {
                      kind: "key",
                      usage: sc.usage,
                      mods: sc.mods,
                    })
                  }
                  className="btn-tactile rounded-xl border border-[#E2E2DB] bg-[#FAFAF8] px-3 py-2.5 text-left text-xs font-medium text-[#27272A] hover:border-[#18181B] hover:bg-white disabled:opacity-40"
                >
                  {sc.label}
                </button>
              ))}
            </div>
          )}

          {subCat === "consumer" && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {meta.consumer_actions.map((ca) => (
                <button
                  key={ca.usage}
                  type="button"
                  disabled={!canAssign}
                  onClick={() =>
                    selectedKey &&
                    onAssignKey(selectedKey.matrix, { kind: "consumer", usage: ca.usage })
                  }
                  className="btn-tactile rounded-xl border border-[#E2E2DB] bg-[#FAFAF8] px-3 py-2.5 text-left text-xs font-medium text-[#27272A] hover:border-[#18181B] hover:bg-white disabled:opacity-40"
                >
                  {ca.label}
                </button>
              ))}
            </div>
          )}

          {subCat === "mouse" && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {meta.mouse_actions.map((ma) => (
                <button
                  key={ma.label}
                  type="button"
                  disabled={!canAssign}
                  onClick={() =>
                    selectedKey &&
                    onAssignKey(selectedKey.matrix, { kind: "mouse", button: ma.code[3] })
                  }
                  className="btn-tactile rounded-xl border border-[#E2E2DB] bg-[#FAFAF8] px-3 py-2.5 text-left text-xs font-medium text-[#27272A] hover:border-[#18181B] hover:bg-white disabled:opacity-40"
                >
                  {ma.label}
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
    );
  }
);

KeymapPanel.displayName = "KeymapPanel";
