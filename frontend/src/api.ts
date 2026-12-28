import type {
  AppMeta,
  DeviceFullState,
  KeySlot,
  LightingState,
  ProfileItem,
  StudioLightState,
  StudioPatch,
} from "./types";

// 从页面 meta 标签读取后端注入的会话令牌，用于接口与 WebSocket 鉴权
export function getStudioToken(): string {
  return document.querySelector('meta[name="studio-token"]')?.getAttribute("content") ?? "";
}

async function req<T>(url: string, options?: RequestInit): Promise<T> {
  const token = getStudioToken();
  const res = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { "X-Studio-Token": token } : {}),
      ...(options?.headers ?? {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
  return data as T;
}

const post = <T>(url: string, body?: unknown) =>
  req<T>(url, { method: "POST", body: body !== undefined ? JSON.stringify(body) : undefined });

export const api = {
  getMeta: () => req<AppMeta>("/api/meta"),
  getState: (refresh = false) => req<DeviceFullState>(`/api/state?refresh=${refresh}`),
  getKeymaps: (refresh = false) =>
    req<{ keymaps: Record<"0" | "1", Record<string, KeySlot>> }>(`/api/keymaps?refresh=${refresh}`),
  patchLighting: (
    body: Partial<{
      effect_hw: number;
      brightness: number;
      speed: number;
      color_index: number;
      win_lock: boolean;
      os_mode: number;
      sleep_seconds: number;
    }>
  ) => post<{ ok: boolean; lighting: LightingState; studio_light?: StudioLightState }>("/api/lighting", body),
  setStudioMode: (body: StudioPatch) =>
    post<{ ok: boolean; studio_light: StudioLightState; lighting?: LightingState }>("/api/studio-mode", body),
  setKeymap: (layer: 0 | 1, updates: Record<string, Record<string, unknown>>) =>
    post<{ ok: boolean; layer: number; keymap: Record<string, KeySlot> }>("/api/keymap", { layer, updates }),
  factoryReset: () => post<DeviceFullState>("/api/factory-reset"),
  createProfile: (name: string) =>
    post<{ ok: boolean; profile: ProfileItem; profiles: ProfileItem[]; active_profile_id: string }>("/api/profiles", {
      name,
    }),
  saveCurrentToProfile: (id: string) =>
    post<{ ok: boolean; profiles: ProfileItem[] }>(`/api/profiles/${id}/save-current`),
  renameProfile: (id: string, name: string) =>
    req<{ ok: boolean; profiles: ProfileItem[] }>(`/api/profiles/${id}`, {
      method: "PUT",
      body: JSON.stringify({ name }),
    }),
  applyProfile: (id: string) => post<DeviceFullState>(`/api/profiles/${id}/apply`),
  deleteProfile: (id: string) =>
    req<{ ok: boolean; profiles: ProfileItem[]; active_profile_id: string | null }>(`/api/profiles/${id}`, {
      method: "DELETE",
    }),
  exportProfile: (id: string) => req<Record<string, unknown>>(`/api/profiles/${id}/export`),
  importProfile: (payload: Record<string, unknown>) =>
    post<{ ok: boolean; profiles: ProfileItem[] }>("/api/profiles/import", { payload }),
  setAutostart: (enabled: boolean) => post<{ ok: boolean; enabled: boolean }>("/api/autostart", { enabled }),
};

export function openEventSocket(onMsg: (msg: Record<string, unknown>) => void): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let timer: number | null = null;
  const connect = () => {
    if (closed) return;
    const token = getStudioToken();
    const query = token ? `?token=${encodeURIComponent(token)}` : "";
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/events${query}`);
    ws.onmessage = (ev) => {
      try {
        onMsg(JSON.parse(ev.data));
      } catch {
        /* ignore */
      }
    };
    ws.onclose = () => {
      if (!closed) timer = window.setTimeout(connect, 2000);
    };
    ws.onerror = () => ws?.close();
  };
  connect();
  return () => {
    closed = true;
    if (timer) clearTimeout(timer);
    ws?.close();
  };
}
