import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  BatteryCharging,
  BatteryFull,
  BatteryLow,
  BatteryMedium,
  CheckCircle2,
  Keyboard,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Usb,
  Wifi,
  WifiOff,
} from "lucide-react";
import { api, openEventSocket } from "./api";
import type {
  ActiveTab,
  AppMeta,
  DeviceFullState,
  KeyDef,
  KeySlot,
  LiveFrameState,
  StudioLightState,
  StudioPatch,
} from "./types";
import { KeyboardCanvas } from "./components/KeyboardCanvas";
import { LightingPanel } from "./components/LightingPanel";
import { KeymapPanel } from "./components/KeymapPanel";
import { DevicePanel } from "./components/DevicePanel";

const DEFAULT_LIVE_FRAME: LiveFrameState = {
  live_left_hex: "#F8FAFC",
  live_right_hex: "#FFEBD2",
  live_color_index: 0,
};

const TABS: readonly { id: ActiveTab; label: string; icon: typeof Sparkles }[] = [
  { id: "lighting", label: "灯光控制", icon: Sparkles },
  { id: "keymap", label: "按键改键", icon: Keyboard },
  { id: "device", label: "设备与配置档", icon: SlidersHorizontal },
];

export default function App() {
  const [meta, setMeta] = useState<AppMeta | null>(null);
  const [state, setState] = useState<DeviceFullState | null>(null);
  const [liveFrame, setLiveFrame] = useState<LiveFrameState>(DEFAULT_LIVE_FRAME);
  const [keymaps, setKeymaps] = useState<Record<"0" | "1", Record<string, KeySlot>> | null>(null);
  const [keymapLoading, setKeymapLoading] = useState(false);
  const [keymapError, setKeymapError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("lighting");
  const [keymapLayer, setKeymapLayer] = useState<0 | 1>(0);
  const [selectedMatrix, setSelectedMatrix] = useState<number | null>(0);
  const [pressedMatrices, setPressedMatrices] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [syncingLight, setSyncingLight] = useState(false);
  const [toast, setToast] = useState<{ text: string; kind: "ok" | "err" } | null>(null);

  const toastTimerRef = useRef<number | null>(null);
  const metaRef = useRef<AppMeta | null>(null);
  const stateRef = useRef<DeviceFullState | null>(null);

  // 严密防闪回：单调版本号 + 串行发送队列 + 在途请求计数，确保旧响应/旧广播永不覆盖新操作
  const studioVersionRef = useRef(0);
  const studioInFlightRef = useRef(0);
  const studioQueueRef = useRef<Promise<void>>(Promise.resolve());
  const pendingStudioPatchRef = useRef<StudioPatch | null>(null);
  const studioDebounceRef = useRef<number | null>(null);

  useEffect(() => {
    metaRef.current = meta;
  }, [meta]);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  // 组件卸载时清理未触发的防抖与提示定时器
  useEffect(() => {
    return () => {
      if (studioDebounceRef.current !== null) clearTimeout(studioDebounceRef.current);
      if (toastTimerRef.current !== null) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const showToast = useCallback((text: string, kind: "ok" | "err" = "ok") => {
    setToast({ text, kind });
    if (toastTimerRef.current !== null) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2400);
  }, []);

  // 统一异步操作错误边界：集中管理 busy 状态、成功提示与异常捕获
  const runAction = useCallback(
    async (fn: () => Promise<void>, okText: string | (() => string), errFallback: string, withBusy = true) => {
      if (withBusy) setBusy(true);
      try {
        await fn();
        const msg = typeof okText === "function" ? okText() : okText;
        if (msg) showToast(msg);
      } catch (err) {
        showToast(err instanceof Error ? err.message : errFallback, "err");
      } finally {
        if (withBusy) setBusy(false);
      }
    },
    [showToast]
  );

  const loadAll = useCallback(
    async (refresh = false) => {
      setBusy(true);
      try {
        const [m, st] = await Promise.all([
          metaRef.current ? Promise.resolve(metaRef.current) : api.getMeta(),
          api.getState(refresh),
        ]);
        setMeta(m);
        setState(st);
        if (st.studio_light && st.studio_light.mode === "breathe") {
          setLiveFrame({
            live_left_hex: st.studio_light.live_left_hex,
            live_right_hex: st.studio_light.live_right_hex,
            live_color_index: st.studio_light.live_color_index,
          });
        }
      } catch (err) {
        showToast(err instanceof Error ? err.message : "读取设备失败", "err");
      } finally {
        setBusy(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  const fetchKeymaps = useCallback(async (force = false) => {
    setKeymapLoading(true);
    setKeymapError(null);
    try {
      const r = await api.getKeymaps(force);
      setKeymaps(r.keymaps);
    } catch (err) {
      setKeymapError(err instanceof Error ? err.message : "读取按键映射失败，请稍后重试");
    } finally {
      setKeymapLoading(false);
    }
  }, []);

  // 按需懒加载按键映射，首屏 0 阻塞；失败后可重试
  useEffect(() => {
    if (!state?.connection.online) return;
    if (activeTab === "keymap" && !keymaps && !keymapLoading && !keymapError) {
      void fetchKeymaps(false);
    }
  }, [activeTab, state?.connection.online, keymaps, keymapLoading, keymapError, fetchKeymaps]);

  // WebSocket 实时事件订阅：严格隔离高频动画帧与低频配置状态
  useEffect(
    () =>
      openEventSocket((msg) => {
        if (msg.type === "key_event") {
          const down = Boolean(msg.down);
          const matrix = typeof msg.matrix === "number" ? msg.matrix : null;
          if (matrix !== null) {
            setPressedMatrices((prev) => {
              const has = prev.has(matrix);
              if (down === has) return prev;
              const next = new Set(prev);
              if (down) next.add(matrix);
              else next.delete(matrix);
              return next;
            });
          }
          return;
        }

        if (msg.type === "studio_frame") {
          // 仅更新独立高频呼吸预览色，绝不触碰 studio_light 的模式/亮度/开关，彻底根治切换闪回
          const src = (msg.live ?? msg.studio_light) as Partial<LiveFrameState> | undefined;
          if (src && typeof src.live_left_hex === "string" && typeof src.live_right_hex === "string") {
            setLiveFrame({
              live_left_hex: src.live_left_hex,
              live_right_hex: src.live_right_hex,
              live_color_index: typeof src.live_color_index === "number" ? src.live_color_index : 0,
            });
          }
          return;
        }

        const hasPendingLight = studioInFlightRef.current > 0 || pendingStudioPatchRef.current !== null;

        if (msg.type === "connection_change") {
          const nextConn = msg.connection as DeviceFullState["connection"] | undefined;
          const nextStudio = msg.studio_light as StudioLightState | undefined;
          const prev = stateRef.current;
          const becameOnline = Boolean(nextConn?.online) && (!prev?.connection?.online || !prev?.lighting);
          if (nextConn) {
            setState((p) => {
              if (!p) return p;
              if (!nextStudio) return { ...p, connection: nextConn };
              if (hasPendingLight && p.studio_light) {
                return {
                  ...p,
                  connection: nextConn,
                  studio_light: { ...p.studio_light, battery_tier: nextStudio.battery_tier ?? p.studio_light.battery_tier },
                };
              }
              return { ...p, connection: nextConn, studio_light: nextStudio };
            });
          }
          if (becameOnline) {
            void loadAll(true);
          }
          return;
        }

        if (msg.type === "studio_updated" || msg.type === "lighting_updated") {
          const nextLt = msg.lighting as DeviceFullState["lighting"] | undefined;
          const nextStudio = msg.studio_light as StudioLightState | undefined;
          setState((p) => {
            if (!p) return p;
            if (hasPendingLight) {
              // 在途操作期间保留本地乐观态，避免中间广播把刚切好的模式弹回
              return {
                ...p,
                lighting: nextLt ?? p.lighting,
                studio_light:
                  p.studio_light && nextStudio?.battery_tier
                    ? { ...p.studio_light, battery_tier: nextStudio.battery_tier }
                    : p.studio_light,
              };
            }
            return {
              ...p,
              lighting: nextLt ?? p.lighting,
              studio_light: nextStudio ?? p.studio_light,
            };
          });
        }
      }),
    [loadAll]
  );

  const handlePatchLighting = useCallback(
    async (patch: Parameters<typeof api.patchLighting>[0]) => {
      setState((p) => (p?.lighting ? { ...p, lighting: { ...p.lighting, ...patch } } : p));
      try {
        const res = await api.patchLighting(patch);
        setState((p) => (p ? { ...p, lighting: res.lighting, studio_light: res.studio_light ?? p.studio_light } : p));
      } catch (err) {
        showToast(err instanceof Error ? err.message : "设置写入失败", "err");
        void loadAll(true);
      }
    },
    [showToast, loadAll]
  );

  const enqueueStudioSend = useCallback(
    (patch: StudioPatch, reqVersion: number) => {
      studioInFlightRef.current += 1;
      setSyncingLight(true);

      const job = async () => {
        try {
          const res = await api.setStudioMode(patch);
          setState((p) => {
            if (!p) return p;
            // 仅当本次响应对应用户最新一次操作且无新增挂起补丁时，才以服务端权威状态收敛
            const isLatest = reqVersion === studioVersionRef.current && pendingStudioPatchRef.current === null;
            if (!isLatest) {
              return {
                ...p,
                lighting: res.lighting ?? p.lighting,
                studio_light:
                  p.studio_light && res.studio_light.battery_tier
                    ? { ...p.studio_light, battery_tier: res.studio_light.battery_tier }
                    : p.studio_light,
              };
            }
            return {
              ...p,
              lighting: res.lighting ?? p.lighting,
              studio_light: res.studio_light,
            };
          });
        } catch (err) {
          if (reqVersion === studioVersionRef.current) {
            showToast(err instanceof Error ? err.message : "灯光切换失败", "err");
            void loadAll(true);
          }
        } finally {
          studioInFlightRef.current = Math.max(0, studioInFlightRef.current - 1);
          if (studioInFlightRef.current === 0 && pendingStudioPatchRef.current === null) {
            setSyncingLight(false);
          }
        }
      };

      studioQueueRef.current = studioQueueRef.current.then(job, job);
    },
    [showToast, loadAll]
  );

  const handleStudioMode = useCallback(
    (patch: StudioPatch) => {
      const nextVersion = ++studioVersionRef.current;

      // 0ms 立即乐观更新 UI；切换回呼吸时保留 liveFrame 真实呼吸相位，不再被常亮色污染
      setState((p) => {
        if (!p) return p;
        const cur: StudioLightState = p.studio_light ?? {
          mode: "breathe",
          color_index: 1,
          brightness: 4,
          speed: 1,
          ...DEFAULT_LIVE_FRAME,
          ambient_enabled: true,
          side_enabled: false,
        };
        const nextMode = patch.mode ?? cur.mode;
        const nextIdx = patch.color_index ?? cur.color_index;
        const presetHex = metaRef.current?.studio_colors?.[nextIdx]?.hex ?? cur.live_left_hex;
        const nextBrightness =
          patch.brightness !== undefined
            ? patch.brightness
            : patch.mode && patch.mode !== "off" && cur.brightness === 0
              ? 4
              : cur.brightness;
        return {
          ...p,
          studio_light: {
            ...cur,
            ...patch,
            mode: nextMode,
            color_index: nextIdx,
            brightness: nextBrightness,
            ambient_enabled: patch.mode === "off" && patch.all_off ? false : (patch.ambient_enabled ?? cur.ambient_enabled),
            side_enabled: patch.mode === "off" && patch.all_off ? false : (patch.side_enabled ?? cur.side_enabled),
            live_left_hex: nextMode === "static" ? presetHex : cur.live_left_hex,
            live_right_hex: nextMode === "static" ? presetHex : cur.live_right_hex,
            live_color_index: nextMode === "static" ? nextIdx : cur.live_color_index,
          },
        };
      });

      // 模式切换、一键开关、独立灯带开关 0ms 立即下发；仅连续调节亮度/速度/选色走 100ms 轻防抖合并
      const merged: StudioPatch = {
        ...(pendingStudioPatchRef.current ?? {}),
        ...patch,
      };
      const isImmediate =
        patch.mode !== undefined ||
        patch.ambient_enabled !== undefined ||
        patch.side_enabled !== undefined ||
        patch.all_off !== undefined;

      if (studioDebounceRef.current !== null) {
        clearTimeout(studioDebounceRef.current);
        studioDebounceRef.current = null;
      }

      if (isImmediate) {
        pendingStudioPatchRef.current = null;
        enqueueStudioSend(merged, nextVersion);
      } else {
        pendingStudioPatchRef.current = merged;
        setSyncingLight(true);
        studioDebounceRef.current = window.setTimeout(() => {
          studioDebounceRef.current = null;
          const toSend = pendingStudioPatchRef.current;
          pendingStudioPatchRef.current = null;
          if (toSend) enqueueStudioSend(toSend, studioVersionRef.current);
        }, 100);
      }
    },
    [enqueueStudioSend]
  );

  const handleSelectKey = useCallback((k: KeyDef) => {
    setSelectedMatrix(k.matrix);
  }, []);

  const handleToggleAmbient = useCallback(() => {
    const cur = stateRef.current;
    if (!cur?.connection.online) return;
    const enabled = cur.studio_light?.ambient_enabled ?? (cur.lighting?.ambient_mode ?? 0) !== 0;
    handleStudioMode({ ambient_enabled: !enabled });
  }, [handleStudioMode]);

  const handleToggleSide = useCallback(() => {
    const cur = stateRef.current;
    if (!cur?.connection.online) return;
    const enabled = cur.studio_light?.side_enabled ?? (cur.lighting?.side_mode ?? 0) !== 0;
    handleStudioMode({ side_enabled: !enabled });
  }, [handleStudioMode]);

  const handleAssignKey = useCallback(
    (matrix: number, spec: Record<string, unknown>) => {
      void runAction(
        async () => {
          const res = await api.setKeymap(keymapLayer, { [String(matrix)]: spec });
          setKeymaps((prev) => ({ ...(prev ?? { "0": {}, "1": {} }), [String(keymapLayer)]: res.keymap }));
        },
        "改键已写入键盘",
        "改键失败"
      );
    },
    [keymapLayer, runAction]
  );

  const handleCreateProfile = useCallback(
    (name: string) => {
      void runAction(
        async () => {
          const r = await api.createProfile(name);
          setState((p) => (p ? { ...p, profiles: r.profiles, active_profile_id: r.active_profile_id } : p));
        },
        `已保存「${name}」`,
        "保存配置档失败"
      );
    },
    [runAction]
  );

  const handleSaveCurrentToProfile = useCallback(
    (id: string) => {
      void runAction(
        async () => {
          const r = await api.saveCurrentToProfile(id);
          setState((p) => (p ? { ...p, profiles: r.profiles } : p));
        },
        "已更新配置档",
        "更新配置档失败"
      );
    },
    [runAction]
  );

  const handleRenameProfile = useCallback(
    (id: string, name: string) => {
      void runAction(
        async () => {
          const r = await api.renameProfile(id, name);
          setState((p) => (p ? { ...p, profiles: r.profiles } : p));
        },
        "已重命名配置档",
        "重命名失败"
      );
    },
    [runAction]
  );

  const handleApplyProfile = useCallback(
    (id: string) => {
      void runAction(
        async () => {
          const next = await api.applyProfile(id);
          setState(next);
          setKeymaps(null);
          setKeymapError(null);
        },
        "已应用配置档",
        "应用配置档失败"
      );
    },
    [runAction]
  );

  const handleDeleteProfile = useCallback(
    (id: string) => {
      void runAction(
        async () => {
          const r = await api.deleteProfile(id);
          setState((p) => (p ? { ...p, profiles: r.profiles, active_profile_id: r.active_profile_id } : p));
        },
        "已删除配置档",
        "删除配置档失败"
      );
    },
    [runAction]
  );

  const handleImportProfile = useCallback(
    (payload: Record<string, unknown>) => {
      void runAction(
        async () => {
          const r = await api.importProfile(payload);
          setState((p) => (p ? { ...p, profiles: r.profiles } : p));
        },
        "已导入配置档",
        "导入配置档失败"
      );
    },
    [runAction]
  );

  const handleToggleAutostart = useCallback(
    (enabled: boolean) => {
      let nextEnabled = enabled;
      void runAction(
        async () => {
          const r = await api.setAutostart(enabled);
          nextEnabled = r.enabled;
          setState((p) => (p ? { ...p, autostart: r.enabled } : p));
        },
        () => (nextEnabled ? "已开启开机自启" : "已关闭开机自启"),
        "设置开机自启失败",
        false
      );
    },
    [runAction]
  );

  const handleFactoryReset = useCallback(() => {
    void runAction(
      async () => {
        setState(await api.factoryReset());
        setKeymaps(null);
        setKeymapError(null);
      },
      "已恢复出厂设置",
      "恢复出厂设置失败"
    );
  }, [runAction]);

  const handleRetryKeymaps = useCallback(() => {
    void fetchKeymaps(true);
  }, [fetchKeymaps]);

  const conn = state?.connection ?? null;
  const isReady = Boolean(conn?.connected && conn?.online && state?.lighting);
  const selectedKey: KeyDef | null = useMemo(
    () => meta?.keys.find((k) => k.matrix === selectedMatrix) ?? null,
    [meta?.keys, selectedMatrix]
  );
  const currentSlot =
    selectedKey && keymaps ? keymaps[String(keymapLayer) as "0" | "1"]?.[String(selectedKey.matrix)] ?? null : null;

  const fallbackStudioLight: StudioLightState | null = useMemo(() => {
    if (!state?.lighting) return null;
    return (
      state.studio_light ?? {
        mode: "breathe",
        color_index: 1,
        brightness: state.lighting.brightness,
        speed: state.lighting.speed,
        ...DEFAULT_LIVE_FRAME,
        ambient_enabled: state.lighting.ambient_mode !== 0,
        side_enabled: state.lighting.side_mode !== 0,
      }
    );
  }, [state?.lighting, state?.studio_light]);

  const activeTabIndex = TABS.findIndex((t) => t.id === activeTab);
  const HeaderBatIcon =
    conn?.mode === "wired"
      ? BatteryCharging
      : conn?.battery != null && conn.battery < 30
        ? BatteryLow
        : conn?.battery != null && conn.battery > 80
          ? BatteryFull
          : BatteryMedium;

  return (
    <div className="min-h-screen bg-[#F4F4F0] text-[#18181B]">
      <header className="sticky top-0 z-20 border-b border-[#E3E3DC] bg-[#F4F4F0]/88 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#18181B] text-[11px] font-bold tracking-tight text-white shadow-[0_1px_2px_rgba(24,24,27,0.28),inset_0_1px_0_rgba(255,255,255,0.16)]">
              F87
            </div>
            <div className="flex items-baseline gap-2">
              <h1 className="text-sm font-semibold tracking-tight text-[#18181B]">AULA F87 Pro Studio</h1>
              <span className="hidden text-[11px] text-[#71717A] sm:inline">桌面硬件工作台</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium shadow-[0_1px_2px_rgba(24,24,27,0.03)] transition-colors duration-200 ${
                isReady
                  ? "border-[#CFE5D5] bg-[#F2FBF5] text-[#157347]"
                  : "border-[#E3E3DC] bg-white text-[#71717A]"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isReady ? "bg-[#22C55E]" : conn?.connected ? "bg-[#F59E0B]" : "bg-[#E5532D]"
                }`}
              />
              {conn?.mode === "wired" ? (
                <Usb className="h-3.5 w-3.5" />
              ) : isReady ? (
                <Wifi className="h-3.5 w-3.5" />
              ) : (
                <WifiOff className="h-3.5 w-3.5 text-[#E5532D]" />
              )}
              <span>{conn?.online ? conn.mode_label : conn?.connected ? "已休眠" : "未连接"}</span>
              {conn?.online && (conn.battery != null || conn.mode === "wired") && (
                <>
                  <span className="mx-0.5 h-3 w-px bg-current opacity-25" />
                  <HeaderBatIcon className="h-3.5 w-3.5" />
                  <span className="font-mono text-[11.5px]">
                    {conn.mode === "wired" ? "供电" : `${conn.battery}%`}
                  </span>
                </>
              )}
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={() => void loadAll(true)}
              title="重新读取设备状态"
              className="btn-tactile inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#E3E3DC] bg-white text-[#52525B] shadow-[0_1px_2px_rgba(24,24,27,0.04)] hover:border-[#18181B] hover:text-[#18181B] disabled:opacity-40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1120px] space-y-5 px-4 py-5 sm:px-6 sm:py-6">
        {conn && !isReady && (
          <div className="panel-enter flex items-center justify-between gap-3 rounded-2xl border border-[#F3D5CC] bg-[#FFF8F6] px-4 py-3 text-xs text-[#9A3412] shadow-[0_1px_3px_rgba(229,83,45,0.06)]">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-[#E5532D]" />
              {conn.error || "未检测到在线的 AULA F87 Pro"}
            </span>
            <button
              type="button"
              onClick={() => void loadAll(true)}
              className="btn-tactile shrink-0 rounded-lg bg-[#18181B] px-3 py-1.5 font-medium text-white hover:bg-[#27272A]"
            >
              重新探测
            </button>
          </div>
        )}

        {!meta ? (
          <div className="mx-auto flex h-72 max-w-[1040px] flex-col items-center justify-center gap-3 rounded-[22px] border border-[#E3E3DC] bg-white/80 text-xs text-[#71717A] shadow-xs">
            <RefreshCw className="h-5 w-5 animate-spin text-[#18181B]" />
            <span>正在连接 AULA F87 Pro…</span>
          </div>
        ) : (
          <KeyboardCanvas
            keys={meta.keys}
            studioColors={meta.studio_colors}
            activeTab={activeTab}
            keymapLayer={keymapLayer}
            keymaps={keymaps}
            lighting={state?.lighting ?? null}
            studioLight={state?.studio_light ?? null}
            liveFrame={liveFrame}
            selectedMatrix={selectedMatrix}
            pressedMatrices={pressedMatrices}
            onSelectKey={handleSelectKey}
            onToggleAmbient={handleToggleAmbient}
            onToggleSide={handleToggleSide}
          />
        )}

        <nav className="flex flex-wrap items-center justify-between gap-3">
          {/* 精密工业分段滑动导航（仅使用 transform 平移胶囊，无布局重排） */}
          <div className="relative grid w-full max-w-[390px] grid-cols-3 rounded-xl border border-[#E1E1DA] bg-[#EAEAE4] p-1 shadow-[inset_0_1px_2px_rgba(24,24,27,0.06)]">
            <div
              aria-hidden="true"
              style={{ transform: `translateX(${activeTabIndex * 100}%)` }}
              className="pointer-events-none absolute inset-y-1 left-1 w-[calc((100%-8px)/3)] rounded-[9px] bg-[#18181B] shadow-[0_2px_6px_rgba(24,24,27,0.22),inset_0_1px_0_rgba(255,255,255,0.12)] transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
            />
            {TABS.map(({ id, label, icon: Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-[9px] px-3 py-2 text-xs font-medium transition-colors duration-200 ${
                    active ? "text-white" : "text-[#52525B] hover:text-[#18181B]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{label}</span>
                </button>
              );
            })}
          </div>

          {state?.profiles && state.profiles.length > 0 && (
            <div className="flex items-center gap-2 text-xs text-[#71717A]">
              <span>当前配置档</span>
              <select
                value={state.active_profile_id ?? ""}
                disabled={busy || !isReady}
                onChange={(e) => {
                  const id = e.target.value;
                  if (id) handleApplyProfile(id);
                }}
                className="rounded-xl border border-[#E1E1DA] bg-white px-3 py-1.5 text-xs font-medium text-[#18181B] shadow-[0_1px_2px_rgba(24,24,27,0.04)] transition-colors hover:border-[#C6C6BD] focus:border-[#18181B] focus:outline-none disabled:opacity-45"
              >
                {state.profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </nav>

        {meta && state?.lighting && fallbackStudioLight && (
          <>
            {activeTab === "lighting" && (
              <LightingPanel
                meta={meta}
                connection={conn}
                studioLight={fallbackStudioLight}
                liveFrame={liveFrame}
                syncing={syncingLight}
                disabled={!isReady}
                onSetStudioMode={handleStudioMode}
              />
            )}
            {activeTab === "keymap" && (
              <KeymapPanel
                meta={meta}
                layer={keymapLayer}
                selectedKey={selectedKey}
                currentSlot={currentSlot}
                busy={busy}
                loading={keymapLoading}
                error={keymapError}
                onRetryLoad={handleRetryKeymaps}
                onLayerChange={setKeymapLayer}
                onAssignKey={handleAssignKey}
              />
            )}
            {activeTab === "device" && (
              <DevicePanel
                meta={meta}
                lighting={state.lighting}
                profiles={state.profiles}
                activeProfileId={state.active_profile_id}
                autostart={state.autostart}
                busy={busy}
                onPatchLighting={handlePatchLighting}
                onCreateProfile={handleCreateProfile}
                onSaveCurrentToProfile={handleSaveCurrentToProfile}
                onRenameProfile={handleRenameProfile}
                onApplyProfile={handleApplyProfile}
                onDeleteProfile={handleDeleteProfile}
                onImportProfile={handleImportProfile}
                onToggleAutostart={handleToggleAutostart}
                onFactoryReset={handleFactoryReset}
                onToast={showToast}
              />
            )}
          </>
        )}
      </main>

      {toast && (
        <div
          className={`toast-enter fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium shadow-[0_12px_28px_-8px_rgba(24,24,27,0.28)] ${
            toast.kind === "err"
              ? "border-[#F3D5CC] bg-[#FFF8F6] text-[#9A3412]"
              : "border-[#27272A] bg-[#18181B] text-white"
          }`}
        >
          {toast.kind === "err" ? (
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-[#E5532D]" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#FDBA74]" />
          )}
          <span>{toast.text}</span>
        </div>
      )}
    </div>
  );
}
