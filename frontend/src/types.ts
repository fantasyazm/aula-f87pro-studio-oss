export interface KeyDef {
  id: string;
  label: string;
  sub_label: string;
  matrix: number;
  row: number;
  x: number;
  y: number;
  w: number;
  h: number;
  hid_default: number;
  is_fn: boolean;
  group: "esc" | "fn" | "nav" | "mod" | "alpha" | "num" | "space" | "arrow";
}

export interface ConsumerAction { usage: number; label: string; short: string; }
export interface ShortcutPreset { label: string; mods: number; usage: number; short: string; }
export interface MouseAction { code: number[]; label: string; short: string; }
export interface StudioColorPreset { index: number; name: string; hex: string; hw_color: number; }

export interface BatteryTierInfo {
  tier: "wired" | "low" | "mid" | "high";
  hw_color: number;
  hex: string;
  color_name: string;
  desc: string;
}

export interface LiveFrameState {
  live_left_hex: string;
  live_right_hex: string;
  live_color_index: number;
}

export interface StudioLightState extends LiveFrameState {
  mode: "breathe" | "static" | "off";
  color_index: number;
  brightness: number;
  speed: number;
  ambient_enabled?: boolean;
  side_enabled?: boolean;
  battery_tier?: BatteryTierInfo;
}

export type StudioPatch = Partial<{
  mode: "breathe" | "static" | "off";
  all_off: boolean;
  color_index: number;
  brightness: number;
  speed: number;
  ambient_enabled: boolean;
  side_enabled: boolean;
}>;

export interface AppMeta {
  device_name: string;
  keys: KeyDef[];
  sleep_options: { seconds: number; hw: number; label: string }[];
  os_modes: { value: number; label: string }[];
  brightness_max: number;
  speed_max: number;
  studio_colors?: StudioColorPreset[];
  breathe_colors?: StudioColorPreset[];
  hid_keys: Record<string, string>;
  consumer_actions: ConsumerAction[];
  shortcut_presets: ShortcutPreset[];
  mouse_actions: MouseAction[];
}

export interface ConnectionSummary {
  connected: boolean;
  online: boolean;
  mode: "wired" | "wireless" | null;
  mode_label: string;
  battery: number | null;
  error: string | null;
}

export interface LightingState {
  effect_hw: number;
  brightness: number;
  speed: number;
  color_index: number;
  rainbow: boolean;
  win_lock: boolean;
  side_mode: number;
  side_color: number;
  side_brightness: number;
  side_speed: number;
  ambient_mode: number;
  ambient_color: number;
  ambient_brightness: number;
  ambient_speed: number;
  os_mode: number;
  sleep_seconds: number;
}

export interface KeySlot {
  kind: "none" | "fn" | "key" | "mouse" | "consumer" | "macro" | "special" | "raw";
  label: string;
  short: string;
  raw: number[];
  hex: string;
  mods?: number;
  usage?: number;
  button?: number;
}

export interface ProfileItem {
  id: string;
  name: string;
  created_at: number;
  updated_at: number;
  snapshot?: Record<string, unknown>;
}

export interface DeviceFullState {
  connection: ConnectionSummary;
  lighting: LightingState | null;
  keymaps?: Record<"0" | "1", Record<string, KeySlot>> | null;
  profiles: ProfileItem[];
  active_profile_id: string | null;
  autostart: boolean;
  studio_light?: StudioLightState;
}

export type ActiveTab = "lighting" | "keymap" | "device";
