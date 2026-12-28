import React, { useEffect, useRef, useState } from "react";
import type {
  ActiveTab,
  KeyDef,
  KeySlot,
  LightingState,
  LiveFrameState,
  StudioColorPreset,
  StudioLightState,
} from "../types";

interface KeyboardCanvasProps {
  keys: KeyDef[];
  studioColors?: StudioColorPreset[];
  activeTab: ActiveTab;
  keymapLayer: 0 | 1;
  keymaps: Record<"0" | "1", Record<string, KeySlot>> | null;
  lighting: LightingState | null;
  studioLight: StudioLightState | null;
  liveFrame: LiveFrameState;
  selectedMatrix: number | null;
  pressedMatrices: Set<number>;
  onSelectKey: (key: KeyDef) => void;
  onToggleAmbient: () => void;
  onToggleSide: () => void;
}

const TOTAL_W = 18.25;
const TOTAL_H = 6.35;

const FALLBACK_HEXES = [
  "#F8FAFC", "#FFEBD2", "#FDE68A", "#FB923C", "#E9D5FF", "#C4B5FD", "#93C5FD", "#7DD3FC", "#5EEAD4",
];

function lerpHex(a: string, b: string, t: number): string {
  const ha = a.replace(/^#/, "");
  const hb = b.replace(/^#/, "");
  if (ha.length !== 6 || hb.length !== 6) return a;
  const c = Math.max(0, Math.min(1, t));
  const ch = (i: number) =>
    Math.round(parseInt(ha.slice(i, i + 2), 16) + (parseInt(hb.slice(i, i + 2), 16) - parseInt(ha.slice(i, i + 2), 16)) * c)
      .toString(16)
      .padStart(2, "0");
  return `#${ch(0)}${ch(2)}${ch(4)}`;
}

const PALETTE_MAP: Record<string, { bg: string; text: string; sub: string; border: string }> = {
  esc: { bg: "linear-gradient(180deg,#EC653F 0%,#DE4F28 100%)", text: "#FFF", sub: "rgba(255,255,255,0.78)", border: "#C43E1B" },
  mod: { bg: "linear-gradient(180deg,#F2F2EE 0%,#E6E6DF 100%)", text: "#27272A", sub: "#71717A", border: "#D2D2C9" },
  arrow: { bg: "linear-gradient(180deg,#EDEDEA 0%,#E1E1DA 100%)", text: "#18181B", sub: "#71717A", border: "#CECEC5" },
  default: { bg: "linear-gradient(180deg,#FFFFFF 0%,#F6F6F2 100%)", text: "#18181B", sub: "#8A8A92", border: "#DDDDD5" },
};

export const KeyboardCanvas: React.FC<KeyboardCanvasProps> = React.memo(
  ({
    keys,
    studioColors,
    activeTab,
    keymapLayer,
    keymaps,
    lighting,
    studioLight,
    liveFrame,
    selectedMatrix,
    pressedMatrices,
    onSelectKey,
    onToggleAmbient,
    onToggleSide,
  }) => {
    const [tapMatrix, setTapMatrix] = useState<number | null>(null);
    const tapTimerRef = useRef<number | null>(null);

    useEffect(() => {
      return () => {
        if (tapTimerRef.current !== null) clearTimeout(tapTimerRef.current);
      };
    }, []);

    const mode = studioLight?.mode ?? "breathe";
    const brightness = studioLight?.brightness ?? lighting?.brightness ?? 4;
    const isMainOn = Boolean(studioLight && mode !== "off" && brightness > 0);
    const ambEnabled = studioLight?.ambient_enabled ?? (lighting?.ambient_mode ?? 0) !== 0;
    const sideEnabled = studioLight?.side_enabled ?? (lighting?.side_mode ?? 0) !== 0;
    const tier = studioLight?.battery_tier;
    const stripBright = brightness || 4;
    const brightRatio = Math.max(0.42, stripBright / 4);

    const staticHex =
      studioColors?.[studioLight?.color_index ?? 1]?.hex ??
      FALLBACK_HEXES[studioLight?.color_index ?? 1] ??
      "#FFEBD2";

    // 主背光槽底漫反射渐变（随当前模式与亮度实时映射）
    const wellGlowBg = !isMainOn
      ? undefined
      : mode === "breathe"
        ? `linear-gradient(90deg, ${liveFrame.live_left_hex}, ${liveFrame.live_right_hex})`
        : staticHex;

    // 左右双侧翼灯实时颜色
    const sideLeftHex = mode === "static" ? staticHex : liveFrame.live_left_hex;
    const sideRightHex = mode === "static" ? staticHex : liveFrame.live_right_hex;

    const handleKeyClick = (k: KeyDef) => {
      if (activeTab === "keymap") {
        onSelectKey(k);
        return;
      }
      // 灯光/设备页不留无意义的改键选框，给予清脆按压回弹反馈
      setTapMatrix(k.matrix);
      if (tapTimerRef.current !== null) clearTimeout(tapTimerRef.current);
      tapTimerRef.current = window.setTimeout(() => setTapMatrix(null), 170);
    };

    return (
      <div className="w-full select-none">
        <div className="kb-chassis relative mx-auto w-full max-w-[1040px] rounded-[22px] px-4 pt-3.5 pb-4 sm:px-6 sm:pt-4 sm:pb-5">
          {/* 机身左侧翼独立灯条（点击直控开关） */}
          {(studioLight || lighting) && (
            <button
              type="button"
              onClick={onToggleSide}
              title={`机身左侧灯 · ${sideEnabled ? "已开启" : "已关闭"}（点击开关双侧翼灯）`}
              aria-label="开关机身双侧翼灯"
              className="group absolute top-1/2 left-[6px] sm:left-[9px] z-10 flex h-[54%] w-3 -translate-y-1/2 items-center justify-center focus:outline-none"
            >
              <span className="side-wing-slot relative flex h-full w-[5px] overflow-hidden rounded-full">
                {sideEnabled && (
                  <span
                    style={{
                      backgroundColor: sideLeftHex,
                      opacity: brightRatio,
                      boxShadow: `0 0 10px 1px ${sideLeftHex}`,
                    }}
                    className="h-full w-full rounded-full transition-[opacity,background-color] duration-250"
                  />
                )}
              </span>
            </button>
          )}

          {/* 机身右侧翼独立灯条（点击直控开关） */}
          {(studioLight || lighting) && (
            <button
              type="button"
              onClick={onToggleSide}
              title={`机身右侧灯 · ${sideEnabled ? "已开启" : "已关闭"}（点击开关双侧翼灯）`}
              aria-label="开关机身双侧翼灯"
              className="group absolute top-1/2 right-[6px] sm:right-[9px] z-10 flex h-[54%] w-3 -translate-y-1/2 items-center justify-center focus:outline-none"
            >
              <span className="side-wing-slot relative flex h-full w-[5px] overflow-hidden rounded-full">
                {sideEnabled && (
                  <span
                    style={{
                      backgroundColor: sideRightHex,
                      opacity: brightRatio,
                      boxShadow: `0 0 10px 1px ${sideRightHex}`,
                    }}
                    className="h-full w-full rounded-full transition-[opacity,background-color] duration-250"
                  />
                )}
              </span>
            </button>
          )}

          {/* 机身顶部铭牌与硬件指示灯行 */}
          <div className="mb-2.5 flex items-center justify-between px-1">
            <div className="flex items-center gap-2.5">
              <span className="text-[11px] font-bold tracking-[0.2em] text-[#3F3F46]">AULA · F87 PRO</span>
              <span className="h-3 w-px bg-[#CECEC5]" />
              <span className="text-[11px] text-[#71717A]">
                {activeTab === "keymap"
                  ? keymapLayer === 0
                    ? "基础键层 · 点击键帽指派功能"
                    : "FN1 组合层 · 点击键帽编辑"
                  : "87 键三灯实时预览 · 点击灯条可独立开关"}
              </span>
            </div>

            <div className="flex items-center gap-3 text-[10px] font-semibold tracking-wider text-[#71717A]">
              <button
                type="button"
                onClick={onToggleSide}
                title="点击切换机身双侧翼灯"
                className="btn-tactile hidden items-center gap-1.5 rounded-full px-1.5 py-0.5 hover:bg-black/[0.04] sm:inline-flex"
              >
                <span
                  className="h-1.5 w-1.5 rounded-full transition-colors duration-200"
                  style={{ backgroundColor: sideEnabled ? sideLeftHex : "#B5B5AC", boxShadow: sideEnabled ? `0 0 5px ${sideLeftHex}` : "none" }}
                />
                <span>SIDE {sideEnabled ? "ON" : "OFF"}</span>
              </button>
              <span className="flex items-center gap-1.5">
                <span className={`h-1.5 w-1.5 rounded-full ${lighting?.win_lock ? "bg-[#E5532D]" : "bg-[#B5B5AC] opacity-65"}`} />
                WIN LOCK
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-[#18181B]/75" />
                {lighting?.os_mode === 2 ? "MAC" : lighting?.os_mode === 1 ? "AND" : "WIN"}
              </span>
            </div>
          </div>

          {/* 键盘内凹定位板与 87 键布局 */}
          <div className="kb-well relative overflow-hidden rounded-[13px] p-2 sm:p-2.5">
            {/* 定位板主背光轴灯柔和漫反射层（纯 opacity，GPU 零开销） */}
            {wellGlowBg && (
              <div
                aria-hidden="true"
                style={{
                  background: wellGlowBg,
                  opacity: Math.min(0.42, 0.12 + (brightness / 4) * 0.28),
                }}
                className="pointer-events-none absolute inset-0 rounded-[13px] transition-opacity duration-300"
              />
            )}

            <div className="relative w-full" style={{ aspectRatio: `${TOTAL_W} / ${TOTAL_H}` }}>
              {keys.map((k) => {
                const slot = keymaps?.[String(keymapLayer) as "0" | "1"]?.[String(k.matrix)];
                const isPressed = pressedMatrices.has(k.matrix) || tapMatrix === k.matrix;
                const isSelected = activeTab === "keymap" && selectedMatrix === k.matrix;
                const style = PALETTE_MAP[k.group === "fn" || k.group === "nav" ? "mod" : k.group] ?? PALETTE_MAP.default;
                const isRemapped =
                  activeTab === "keymap" &&
                  slot &&
                  ((keymapLayer === 0 &&
                    slot.kind !== "fn" &&
                    !(slot.kind === "key" && (slot.mods || 0) === 0 && slot.usage === k.hid_default) &&
                    !(slot.kind === "key" && k.hid_default >= 0xe0 && k.hid_default <= 0xe7 && slot.usage === 0)) ||
                    (keymapLayer === 1 && slot.kind !== "none"));

                let ledColor: string | null = null;
                if (isMainOn) {
                  if (mode === "breathe") {
                    ledColor = lerpHex(liveFrame.live_left_hex, liveFrame.live_right_hex, k.x / TOTAL_W);
                  } else if (mode === "static") {
                    ledColor = staticHex;
                  }
                }

                const mainText =
                  activeTab === "keymap" && slot
                    ? keymapLayer === 1
                      ? slot.kind === "none"
                        ? k.label
                        : slot.short
                      : slot.short || k.label
                    : k.label;
                const subText = activeTab === "keymap" && keymapLayer === 0 && isRemapped ? k.label : k.sub_label;

                return (
                  <button
                    key={k.id}
                    type="button"
                    onClick={() => handleKeyClick(k)}
                    style={{
                      left: `${(k.x / TOTAL_W) * 100}%`,
                      top: `${(k.y / TOTAL_H) * 100}%`,
                      width: `${(k.w / TOTAL_W) * 100}%`,
                      height: `${(k.h / TOTAL_H) * 100}%`,
                    }}
                    className="group absolute p-[2.2px] sm:p-[3px] focus:outline-none"
                    title={
                      activeTab === "keymap"
                        ? `${k.label} (矩阵 #${k.matrix})${slot ? ` · ${slot.label}` : ""}`
                        : `${k.label} · 实体按键同步监测`
                    }
                  >
                    <div
                      style={{ background: style.bg, borderColor: isPressed ? "#E5532D" : style.border }}
                      className={`keycap relative flex h-full w-full flex-col justify-between overflow-hidden rounded-[6px] sm:rounded-[7px] border px-1.5 pt-1 pb-2 text-left ${
                        isPressed ? "is-pressed" : ""
                      } ${isSelected ? "is-selected" : ""}`}
                    >
                      <span
                        style={{ color: style.text }}
                        className={`truncate text-[10px] sm:text-[11px] font-medium leading-none ${
                          activeTab === "keymap" && keymapLayer === 1 && slot?.kind === "none" ? "opacity-35" : ""
                        }`}
                      >
                        {mainText}
                      </span>
                      {subText && (
                        <span style={{ color: style.sub }} className="hidden truncate text-[8.5px] leading-none sm:block">
                          {subText}
                        </span>
                      )}
                      {ledColor && (
                        <span
                          style={{
                            backgroundColor: ledColor,
                            opacity: Math.max(0.55, brightness / 4),
                            boxShadow: `0 0 6px 0.5px ${ledColor}`,
                          }}
                          className="pointer-events-none absolute bottom-[3px] left-1/2 h-[3px] w-[52%] max-w-[22px] -translate-x-1/2 rounded-full"
                        />
                      )}
                      {isRemapped && <span className="absolute top-1 right-1 h-1.5 w-1.5 rounded-full bg-[#E5532D]" />}
                      {isPressed && <span className="pointer-events-none absolute inset-0 rounded-[6px] bg-[#E5532D]/16" />}
                    </div>
                  </button>
                );
              })}

              {/* 方向键上方 RGB 独立电量常亮灯条（点击独立开关） */}
              {(studioLight || lighting) && (
                <button
                  type="button"
                  onClick={onToggleAmbient}
                  title={`${tier?.desc ?? "方向键上方 RGB 电量常亮灯"}（点击独立开关）`}
                  style={{
                    left: `${(15.25 / TOTAL_W) * 100}%`,
                    top: `${(3.35 / TOTAL_H) * 100}%`,
                    width: `${(3.0 / TOTAL_W) * 100}%`,
                    height: `${(1.0 / TOTAL_H) * 100}%`,
                  }}
                  className="group absolute flex flex-col items-center justify-center gap-1 px-2 focus:outline-none"
                >
                  <div className="relative h-2.5 w-full overflow-hidden rounded-full border border-[#BCBCB3] bg-[#C8C8BF] shadow-[inset_0_1px_2px_rgba(24,24,27,0.18)] transition-transform duration-150 group-hover:scale-[1.04] group-active:scale-[0.97]">
                    {ambEnabled && (
                      <div
                        style={{
                          opacity: brightRatio,
                          backgroundColor: tier?.hex ?? "#FFEBD2",
                          boxShadow: `0 0 10px 1px ${tier?.hex ?? "#FFEBD2"}`,
                        }}
                        className="h-full w-full rounded-full transition-[opacity,background-color] duration-250"
                      />
                    )}
                  </div>
                  <span className="hidden text-[9px] font-medium tracking-wider text-[#63636B] transition-colors group-hover:text-[#18181B] sm:inline">
                    {!ambEnabled ? "RGB 灯 · 已关" : `电量灯 · ${tier?.color_name ?? "暖白"}常亮`}
                  </span>
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }
);

KeyboardCanvas.displayName = "KeyboardCanvas";
