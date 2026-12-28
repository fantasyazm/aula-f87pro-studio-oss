import React from "react";
import {
  BatteryCharging,
  BatteryFull,
  BatteryLow,
  BatteryMedium,
  Check,
  Gauge,
  Loader2,
  Palette,
  Power,
  Sparkles,
  Sun,
} from "lucide-react";
import type {
  AppMeta,
  ConnectionSummary,
  LiveFrameState,
  StudioColorPreset,
  StudioLightState,
  StudioPatch,
} from "../types";

interface LightingPanelProps {
  meta: AppMeta;
  connection: ConnectionSummary | null;
  studioLight: StudioLightState;
  liveFrame: LiveFrameState;
  syncing: boolean;
  disabled: boolean;
  onSetStudioMode: (patch: StudioPatch) => void;
}

const FALLBACK_COLORS: StudioColorPreset[] = [
  { index: 0, name: "纯白", hex: "#F8FAFC", hw_color: 6 },
  { index: 1, name: "暖白", hex: "#FFEBD2", hw_color: 6 },
  { index: 2, name: "奶油黄", hex: "#FDE68A", hw_color: 3 },
  { index: 3, name: "琥珀橘", hex: "#FB923C", hw_color: 3 },
  { index: 4, name: "丁香紫", hex: "#E9D5FF", hw_color: 4 },
  { index: 5, name: "柔和紫", hex: "#C4B5FD", hw_color: 4 },
  { index: 6, name: "晴空蓝", hex: "#93C5FD", hw_color: 2 },
  { index: 7, name: "冰蓝", hex: "#7DD3FC", hw_color: 5 },
  { index: 8, name: "薄荷青", hex: "#5EEAD4", hw_color: 5 },
];

const FALLBACK_BREATHE_COLORS: StudioColorPreset[] = [
  { index: 0, name: "纯白", hex: "#F8FAFC", hw_color: 6 },
  { index: 1, name: "暖白", hex: "#FFEBD2", hw_color: 6 },
  { index: 2, name: "香草米", hex: "#FEF3C7", hw_color: 3 },
  { index: 3, name: "奶油黄", hex: "#FDE68A", hw_color: 3 },
  { index: 4, name: "暖杏黄", hex: "#FDBA74", hw_color: 3 },
  { index: 5, name: "琥珀橘", hex: "#FB923C", hw_color: 3 },
  { index: 6, name: "蜜桃橘", hex: "#FDA986", hw_color: 0 },
  { index: 7, name: "柔珊瑚", hex: "#FDA4AF", hw_color: 4 },
  { index: 8, name: "樱花粉", hex: "#FBCFE8", hw_color: 4 },
  { index: 9, name: "浅梅紫", hex: "#F5D0FE", hw_color: 4 },
  { index: 10, name: "丁香紫", hex: "#E9D5FF", hw_color: 4 },
  { index: 11, name: "柔和紫", hex: "#C4B5FD", hw_color: 4 },
  { index: 12, name: "雾蓝紫", hex: "#A5B4FC", hw_color: 2 },
  { index: 13, name: "晴空蓝", hex: "#93C5FD", hw_color: 2 },
  { index: 14, name: "冰蓝", hex: "#7DD3FC", hw_color: 5 },
  { index: 15, name: "浅湖青", hex: "#67E8F9", hw_color: 5 },
  { index: 16, name: "薄荷青", hex: "#5EEAD4", hw_color: 5 },
  { index: 17, name: "浅碧绿", hex: "#6EE7B7", hw_color: 1 },
  { index: 18, name: "清风绿", hex: "#BBF7D0", hw_color: 1 },
  { index: 19, name: "晨雾白", hex: "#E2F8F3", hw_color: 6 },
];

export const LightingPanel: React.FC<LightingPanelProps> = React.memo(
  ({ meta, connection, studioLight, liveFrame, syncing, disabled, onSetStudioMode }) => {
    const staticColors = meta.studio_colors?.length === 9 ? meta.studio_colors : FALLBACK_COLORS;
    const breatheColors = meta.breathe_colors?.length === 20 ? meta.breathe_colors : FALLBACK_BREATHE_COLORS;
    const { mode, brightness, speed, color_index } = studioLight;
    const ambOn = studioLight.ambient_enabled ?? true;
    const sideOn = studioLight.side_enabled ?? false;
    const bat = connection?.battery ?? null;
    const isWired = connection?.mode === "wired";
    const hasBat = !isWired && bat !== null;
    const batPct = isWired ? 100 : hasBat ? Math.max(0, Math.min(100, bat)) : 0;

    const tier = studioLight.battery_tier ?? {
      tier: isWired ? "wired" : hasBat && batPct < 30 ? "low" : hasBat && batPct <= 80 ? "mid" : "high",
      hw_color: isWired || !hasBat || batPct > 80 ? 6 : batPct < 30 ? 4 : 1,
      hex: isWired || !hasBat || batPct > 80 ? "#FFEBD2" : batPct < 30 ? "#F9A8D4" : "#86EFAC",
      color_name: isWired || !hasBat || batPct > 80 ? "暖白" : batPct < 30 ? "浅粉红" : "浅绿",
      desc: "",
    };

    const BatIcon = isWired ? BatteryCharging : hasBat && batPct < 30 ? BatteryLow : hasBat && batPct <= 80 ? BatteryMedium : BatteryFull;
    const curLiveColor = breatheColors[liveFrame.live_color_index] ?? breatheColors[0];
    const nextLiveColor = breatheColors[(curLiveColor.index + 1) % breatheColors.length];
    const selectedStaticColor = staticColors[color_index] ?? staticColors[1];
    const sideDotHex = mode === "static" ? selectedStaticColor.hex : liveFrame.live_left_hex;

    const clampedBr = Math.max(0, Math.min(4, brightness));
    const clampedSp = Math.max(0, Math.min(4, speed));

    const renderBrightness = () => (
      <div>
        <div className="mb-2 flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-xs font-medium text-[#3F3F46]">
            <Sun className="h-3.5 w-3.5 text-[#71717A]" />
            整机灯光亮度
          </span>
          <span className="font-mono text-xs font-medium text-[#52525B]">
            {Math.round((clampedBr / meta.brightness_max) * 100)}%
          </span>
        </div>
        {/* 精密分段滑动轨道（仅使用 transform 平移滑块） */}
        <div className="relative grid grid-cols-5 rounded-xl border border-[#E2E2DB] bg-[#EFEFEA] p-1 shadow-[inset_0_1px_2px_rgba(24,24,27,0.05)]">
          <div
            aria-hidden="true"
            style={{ transform: `translateX(${clampedBr * 100}%)` }}
            className="pointer-events-none absolute inset-y-1 left-1 w-[calc((100%-8px)/5)] rounded-lg bg-[#18181B] shadow-[0_2px_6px_rgba(24,24,27,0.22),inset_0_1px_0_rgba(255,255,255,0.14)] transition-transform duration-250 ease-[cubic-bezier(0.22,1,0.36,1)]"
          />
          {[0, 1, 2, 3, 4].map((lv) => {
            const active = clampedBr === lv;
            return (
              <button
                key={lv}
                type="button"
                disabled={disabled}
                onClick={() => onSetStudioMode({ brightness: lv })}
                className={`relative z-10 h-8 rounded-lg text-xs font-medium transition-colors duration-200 disabled:opacity-40 ${
                  active ? "text-white" : "text-[#52525B] hover:text-[#18181B]"
                }`}
              >
                {lv === 0 ? "关" : `${lv * 25}%`}
              </button>
            );
          })}
        </div>
      </div>
    );

    return (
      <div className="panel-enter grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* 左侧 7 列：灯光模式切换 + 电量仪表与独立双灯开关 */}
        <section className="studio-card flex flex-col justify-between gap-4 rounded-2xl p-5 lg:col-span-7">
          <div>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-[#E5532D]" />
                <h2 className="text-sm font-semibold text-[#18181B]">灯光模式</h2>
                <span className="text-[11px] text-[#71717A]">· 三灯独立控制</span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full bg-[#F4F4F0] px-2 py-0.5 text-[10.5px] font-medium text-[#71717A] transition-opacity duration-200 ${
                    syncing ? "opacity-100" : "pointer-events-none opacity-0"
                  }`}
                >
                  <Loader2 className="h-2.5 w-2.5 animate-spin text-[#E5532D]" />
                  同步中
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onSetStudioMode({ mode: "off", all_off: false })}
                  className={`btn-tactile inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium disabled:opacity-40 ${
                    mode === "off" && (ambOn || sideOn)
                      ? "border-[#18181B] bg-[#18181B] text-white shadow-xs"
                      : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#18181B] hover:text-[#18181B]"
                  }`}
                >
                  仅关主灯
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onSetStudioMode({ mode: "off", all_off: true })}
                  className={`btn-tactile inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium disabled:opacity-40 ${
                    mode === "off" && !ambOn && !sideOn
                      ? "border-[#18181B] bg-[#18181B] text-white shadow-xs"
                      : "border-[#E2E2DB] bg-[#FAFAF8] text-[#52525B] hover:border-[#18181B] hover:text-[#18181B]"
                  }`}
                >
                  <Power className="h-3.5 w-3.5" />
                  关闭全部灯光
                </button>
              </div>
            </div>

            {/* 呼吸 / 常亮双主控卡（内嵌实时光效微缩预览条，层次扎实无空洞） */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {/* 呼吸模式卡片 */}
              <button
                type="button"
                disabled={disabled}
                onClick={() => onSetStudioMode({ mode: "breathe" })}
                className={`btn-tactile flex min-h-[126px] flex-col justify-between gap-2.5 rounded-xl border px-4 py-3.5 text-left disabled:opacity-45 ${
                  mode === "breathe"
                    ? "border-[#18181B] bg-[#18181B] text-white shadow-[0_8px_20px_-10px_rgba(24,24,27,0.55),inset_0_1px_0_rgba(255,255,255,0.12)]"
                    : "border-[#E2E2DB] bg-[#FAFAF8] text-[#18181B] hover:border-[#C5C5BC] hover:bg-white"
                }`}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="text-sm font-semibold">呼吸模式</span>
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium ${
                        mode === "breathe" ? "bg-white/14 text-[#FDBA74]" : "bg-[#EAEAE4] text-[#52525B]"
                      }`}
                    >
                      20 色渐层呼吸
                    </span>
                    {mode === "breathe" && <Check className="h-3.5 w-3.5 text-[#FDBA74]" />}
                  </div>
                </div>

                {/* 呼吸实时微光带 */}
                <div className="w-full space-y-1">
                  <div
                    className={`h-2 w-full rounded-full border ${
                      mode === "breathe" ? "border-white/15" : "border-black/8 opacity-85"
                    }`}
                    style={{ background: `linear-gradient(90deg, ${liveFrame.live_left_hex}, ${liveFrame.live_right_hex})` }}
                  />
                  <div
                    className={`flex items-center justify-between text-[10px] ${
                      mode === "breathe" ? "text-white/55" : "text-[#8A8A92]"
                    }`}
                  >
                    <span>实时相位</span>
                    <span>
                      {curLiveColor.name} → {nextLiveColor.name}
                    </span>
                  </div>
                </div>

                <span className={`text-[11px] leading-snug ${mode === "breathe" ? "text-white/75" : "text-[#71717A]"}`}>
                  20 色清冷系丝滑渐层呼吸，柔和起伏无黑屏断层
                </span>
              </button>

              {/* 常亮模式卡片 */}
              <button
                type="button"
                disabled={disabled}
                onClick={() => onSetStudioMode({ mode: "static" })}
                className={`btn-tactile flex min-h-[126px] flex-col justify-between gap-2.5 rounded-xl border px-4 py-3.5 text-left disabled:opacity-45 ${
                  mode === "static"
                    ? "border-[#18181B] bg-[#18181B] text-white shadow-[0_8px_20px_-10px_rgba(24,24,27,0.55),inset_0_1px_0_rgba(255,255,255,0.12)]"
                    : "border-[#E2E2DB] bg-[#FAFAF8] text-[#18181B] hover:border-[#C5C5BC] hover:bg-white"
                }`}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="text-sm font-semibold">常亮模式</span>
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium ${
                        mode === "static" ? "bg-white/14 text-[#FDBA74]" : "bg-[#EAEAE4] text-[#52525B]"
                      }`}
                    >
                      单色静谧常亮
                    </span>
                    {mode === "static" && <Check className="h-3.5 w-3.5 text-[#FDBA74]" />}
                  </div>
                </div>

                {/* 当前选中色片微预览 */}
                <div className="w-full space-y-1">
                  <div
                    className={`h-2 w-full rounded-full border ${
                      mode === "static" ? "border-white/15" : "border-black/8 opacity-90"
                    }`}
                    style={{ backgroundColor: selectedStaticColor.hex }}
                  />
                  <div
                    className={`flex items-center justify-between text-[10px] ${
                      mode === "static" ? "text-white/55" : "text-[#8A8A92]"
                    }`}
                  >
                    <span>预设主色 · {selectedStaticColor.name}</span>
                    <span className="font-mono">{selectedStaticColor.hex}</span>
                  </div>
                </div>

                <span className={`text-[11px] leading-snug ${mode === "static" ? "text-white/75" : "text-[#71717A]"}`}>
                  9 种清冷高级色静谧常亮，整盘色调统一
                </span>
              </button>
            </div>
          </div>

          {/* 键盘实时电量仪表 + 独立 RGB / 机身侧灯整卡开关 */}
          <div className="space-y-3 rounded-xl border border-[#E7E7E0] bg-[#F8F8F5] p-3.5">
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <BatIcon className="h-4 w-4 text-[#18181B]" />
                  <span className="text-xs font-semibold text-[#18181B]">键盘实时电量</span>
                  <span className="font-mono text-xs font-semibold text-[#18181B]">
                    {isWired ? "USB-C 供电" : hasBat ? `${batPct}%` : "读取中"}
                  </span>
                </div>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E2E2DB] bg-white px-2.5 py-0.5 text-[11px] font-medium text-[#3F3F46] shadow-[0_1px_1px_rgba(24,24,27,0.03)]">
                  <span
                    className="h-2.5 w-2.5 rounded-full border border-black/15"
                    style={{ backgroundColor: tier.hex }}
                  />
                  {tier.color_name}常亮
                </span>
              </div>

              <div className="h-2 w-full overflow-hidden rounded-full bg-[#E3E3DC] shadow-[inset_0_1px_2px_rgba(24,24,27,0.08)]">
                <div
                  style={{ transform: `scaleX(${(isWired ? 100 : batPct) / 100})`, backgroundColor: tier.hex }}
                  className="h-full w-full origin-left rounded-full transition-[transform,background-color] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
                />
              </div>

              <div className="flex flex-wrap justify-between gap-2 text-[10.5px] text-[#71717A]">
                <span>&lt;30% 浅粉红常亮 · 30–80% 浅绿常亮 · &gt;80% 暖白常亮</span>
                <span>
                  {isWired ? "插线充电由硬件锁控（充电流光 / 满电绿灯），拔线后恢复常亮" : "托盘右键可随时查看"}
                </span>
              </div>
            </div>

            <div className="h-px bg-[#E5E5DE]" />

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {(
                [
                  ["独立 RGB 氛围灯", "方向键上方 · 电量常亮", ambOn, tier.hex, () => onSetStudioMode({ ambient_enabled: !ambOn })],
                  ["独立机身侧灯", "机身两侧翼灯", sideOn, sideDotHex, () => onSetStudioMode({ side_enabled: !sideOn })],
                ] as const
              ).map(([label, sub, checked, dot, toggle]) => (
                <button
                  key={label}
                  type="button"
                  role="switch"
                  aria-checked={checked}
                  disabled={disabled}
                  onClick={toggle}
                  className={`btn-tactile flex items-center justify-between rounded-xl border px-3 py-2.5 text-left disabled:opacity-45 ${
                    checked
                      ? "border-[#D4D4CB] bg-white shadow-[0_1px_3px_rgba(24,24,27,0.05)]"
                      : "border-[#E5E5DE] bg-white/75 hover:border-[#CFCFC6] hover:bg-white"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full border border-black/15 transition-colors duration-200"
                      style={{
                        backgroundColor: checked ? dot : "#D4D4CC",
                        boxShadow: checked ? `0 0 6px ${dot}` : "none",
                      }}
                    />
                    <div>
                      <p className="text-xs font-medium text-[#18181B]">{label}</p>
                      <p className="text-[10.5px] text-[#71717A]">{sub}</p>
                    </div>
                  </div>
                  <span
                    className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors duration-200 ${
                      checked ? "bg-[#18181B]" : "bg-[#D4D4CC]"
                    }`}
                  >
                    <span
                      className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                        checked ? "translate-x-[18px]" : "translate-x-[3px]"
                      }`}
                    />
                  </span>
                </button>
              ))}
            </div>
          </div>
        </section>

        {/* 右侧 5 列：实时调参面板 */}
        <section className="studio-card flex flex-col justify-between gap-4 rounded-2xl p-5 lg:col-span-5">
          {mode === "breathe" && (
            <>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-[#18181B]">20 色丝滑渐层状态</span>
                  <span className="rounded-full bg-[#F4F4F0] px-2.5 py-0.5 text-[11px] font-medium text-[#52525B]">
                    {curLiveColor.name} → {nextLiveColor.name}
                  </span>
                </div>

                <div
                  className="h-3.5 w-full rounded-full border border-black/10 shadow-[inset_0_1px_2px_rgba(255,255,255,0.45)]"
                  style={{ background: `linear-gradient(90deg, ${liveFrame.live_left_hex}, ${liveFrame.live_right_hex})` }}
                />

                <div className="grid grid-cols-10 gap-x-1 gap-y-2 pt-0.5">
                  {breatheColors.map((c) => {
                    const isLive = liveFrame.live_color_index === c.index;
                    return (
                      <div key={c.index} className="flex flex-col items-center gap-1" title={c.name}>
                        <span
                          style={{
                            backgroundColor: c.hex,
                            boxShadow: isLive ? `0 0 8px ${c.hex}` : undefined,
                          }}
                          className={`h-3.5 w-3.5 rounded-full border transition-transform duration-250 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                            isLive ? "scale-125 border-[#18181B] ring-2 ring-[#E5532D]/35" : "border-black/15 opacity-75"
                          }`}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="h-px bg-[#ECECE6]" />

              {renderBrightness()}

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-[#3F3F46]">
                    <Gauge className="h-3.5 w-3.5 text-[#71717A]" />
                    呼吸 / 渐层速度
                  </span>
                  <span className="font-mono text-xs font-medium text-[#52525B]">档位 {clampedSp + 1} / 5</span>
                </div>
                <div className="relative grid grid-cols-5 rounded-xl border border-[#E2E2DB] bg-[#EFEFEA] p-1 shadow-[inset_0_1px_2px_rgba(24,24,27,0.05)]">
                  <div
                    aria-hidden="true"
                    style={{ transform: `translateX(${clampedSp * 100}%)` }}
                    className="pointer-events-none absolute inset-y-1 left-1 w-[calc((100%-8px)/5)] rounded-lg bg-[#18181B] shadow-[0_2px_6px_rgba(24,24,27,0.22),inset_0_1px_0_rgba(255,255,255,0.14)] transition-transform duration-250 ease-[cubic-bezier(0.22,1,0.36,1)]"
                  />
                  {[0, 1, 2, 3, 4].map((sp) => {
                    const active = clampedSp === sp;
                    return (
                      <button
                        key={sp}
                        type="button"
                        disabled={disabled}
                        onClick={() => onSetStudioMode({ speed: sp })}
                        className={`relative z-10 h-8 rounded-lg text-xs font-medium transition-colors duration-200 disabled:opacity-40 ${
                          active ? "text-white" : "text-[#52525B] hover:text-[#18181B]"
                        }`}
                      >
                        {sp + 1}
                      </button>
                    );
                  })}
                </div>
              </div>
            </>
          )}

          {mode === "static" && (
            <>
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-semibold text-[#18181B]">
                    <Palette className="h-3.5 w-3.5 text-[#E5532D]" />
                    9 种清冷高级色
                  </span>
                  <span className="rounded-full bg-[#F4F4F0] px-2.5 py-0.5 text-[11px] font-medium text-[#52525B]">
                    当前：{selectedStaticColor.name}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-2">
                  {staticColors.map((c) => {
                    const selected = color_index === c.index;
                    return (
                      <button
                        key={c.index}
                        type="button"
                        disabled={disabled}
                        onClick={() => onSetStudioMode({ mode: "static", color_index: c.index })}
                        className={`btn-tactile group relative flex items-center gap-2 rounded-xl border px-2.5 py-2.5 text-xs font-medium disabled:opacity-45 ${
                          selected
                            ? "border-[#18181B] bg-[#18181B] text-white shadow-[0_6px_14px_-8px_rgba(24,24,27,0.6)]"
                            : "border-[#E3E3DC] bg-[#FAFAF8] text-[#27272A] hover:border-[#C5C5BC] hover:bg-white"
                        }`}
                      >
                        <span
                          className={`h-4 w-4 shrink-0 rounded-full border transition-transform duration-200 group-hover:scale-105 ${
                            selected ? "border-white/35" : "border-black/15"
                          }`}
                          style={{
                            backgroundColor: c.hex,
                            boxShadow: selected ? `0 0 8px ${c.hex}` : "inset 0 1px 1px rgba(255,255,255,0.65)",
                          }}
                        />
                        <span className="truncate">{c.name}</span>
                        {selected && <Check className="ml-auto h-3 w-3 shrink-0 text-[#FDBA74]" />}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="h-px bg-[#ECECE6]" />

              {renderBrightness()}
            </>
          )}

          {mode === "off" && (
            <div className="flex flex-1 flex-col items-center justify-center gap-2.5 py-8 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-2xl border border-[#E5E5DE] bg-[#F8F8F5] text-[#8A8A92]">
                <Power className="h-4.5 w-4.5" />
              </div>
              <p className="text-xs font-medium text-[#52525B]">主背光已关闭</p>
              <p className="max-w-[240px] text-[11px] leading-relaxed text-[#8A8A92]">
                点击左侧「呼吸模式」或「常亮模式」即可点亮；独立 RGB 与机身侧灯仍可在左下角或键盘预览图上单独控制
              </p>
            </div>
          )}
        </section>
      </div>
    );
  }
);

LightingPanel.displayName = "LightingPanel";
