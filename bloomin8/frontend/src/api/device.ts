// REST client for the Bloomin8 Home Assistant add-on backend. Every call is a
// `fetch` against the FastAPI surface described in PLAN.md ("API 合約").
//
// All URLs are built relative to `window.__BASE__` — the Home Assistant ingress
// path prefix the backend injects into index.html (empty string when served at
// the root / in local dev). `api(path)` is the single place that composes it,
// so image `<img src>` URLs and JSON calls stay consistent behind ingress.
import type {
  AppConfig,
  BleMatch,
  LinkStatus,
  DeviceSettingsUpdate,
  GalleryImage,
  HistoryEntry,
  PanelOrientation,
  PlaylistSummary,
  RotateDirection,
  Schedule,
  WidgetRenderConfig,
} from "../types";

/** Prefix every backend path with the ingress base path (or "" at root). */
export function api(path: string): string {
  const base = window.__BASE__ ?? "";
  return `${base}${path}`;
}

/** A backend error body: `{ "detail": "human message" }` (FastAPI convention). */
interface ErrorBody {
  detail?: string;
}

/** Perform a request and parse a JSON body, turning any non-2xx into a thrown
 * Error carrying the backend's `detail` message (or a generic fallback). */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(api(path), init);
  } catch {
    throw new Error("Could not reach the add-on backend.");
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status}).`;
    try {
      const body = (await res.json()) as ErrorBody;
      if (body && typeof body.detail === "string" && body.detail) detail = body.detail;
    } catch {
      // Non-JSON error body — keep the status fallback.
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** POST/PUT JSON helper. */
function sendJson<T>(path: string, method: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// --- Config ----------------------------------------------------------------

export function getConfig(): Promise<AppConfig> {
  return request("/api/config");
}

export function saveConfig(config: AppConfig): Promise<void> {
  return sendJson("/api/config", "PUT", config);
}

// --- Device info & actions -------------------------------------------------

/** The active device's status, resolved battery-first: it never wakes the
 * device, and by default sends it no HTTP at all (any request resets the
 * device's idle timer and keeps it awake) — the answer is the cached
 * last-known snapshot plus a TCP liveness probe. Pass `refresh = true` only
 * for an explicit user action; that fetches live info if the device is
 * already awake. */
export function fetchDeviceStatus(refresh = false): Promise<LinkStatus> {
  return request(`/api/device/status?refresh=${refresh}`);
}

/** Wake the device over BLE if needed; resolves with its fresh status. */
export function deviceWake(): Promise<LinkStatus> {
  return request("/api/device/wake", { method: "POST" });
}

export function deviceSleep(): Promise<void> {
  return request("/api/device/sleep", { method: "POST" });
}

export function deviceReboot(): Promise<void> {
  return request("/api/device/reboot", { method: "POST" });
}

export function deviceClearScreen(): Promise<void> {
  return request("/api/device/clear", { method: "POST" });
}

export function deviceSetSettings(settings: DeviceSettingsUpdate): Promise<void> {
  return sendJson("/api/device/settings", "PUT", settings);
}

/** Scan BLE for Bloomin8-like peripherals whose advertised name contains
 * `hint` (empty -> "Bloomin8"), strongest signal first. Never rejects — an
 * empty array means nothing was found (asleep / out of range / no adapter). */
export async function bleScan(hint: string): Promise<BleMatch[]> {
  try {
    return await request<BleMatch[]>(`/api/ble/scan?hint=${encodeURIComponent(hint)}`);
  } catch {
    return [];
  }
}

// --- Device gallery / playlist ---------------------------------------------

export function galleryImages(
  gallery: string,
  offset: number,
  limit: number,
): Promise<GalleryImage[]> {
  return request(
    `/api/galleries/${encodeURIComponent(gallery)}/images?offset=${offset}&limit=${limit}`,
  );
}

export function imageDelete(gallery: string, image: string): Promise<void> {
  return request(
    `/api/galleries/${encodeURIComponent(gallery)}/images/${encodeURIComponent(image)}`,
    { method: "DELETE" },
  );
}

/** The bytes URL for one device gallery image — used directly as an `<img src>`
 * (the browser caches it; filenames are never reused so it's safe forever). */
export function deviceImageUrl(gallery: string, name: string): string {
  return api(
    `/api/galleries/${encodeURIComponent(gallery)}/images/${encodeURIComponent(name)}/bytes`,
  );
}

export function showImage(gallery: string, image: string): Promise<void> {
  return sendJson("/api/show", "POST", { gallery, image });
}

export function showPlaylist(playlist: string): Promise<void> {
  return sendJson("/api/show/playlist", "POST", { playlist });
}

export function playlistList(): Promise<PlaylistSummary[]> {
  return request("/api/playlists");
}

export function playlistSave(name: string, body: unknown): Promise<void> {
  return sendJson(`/api/playlists/${encodeURIComponent(name)}`, "PUT", body);
}

export function playlistDelete(name: string): Promise<void> {
  return request(`/api/playlists/${encodeURIComponent(name)}`, { method: "DELETE" });
}

// --- Widgets (preview + push) ----------------------------------------------

/** Read a Response's image body as a `data:image/jpeg;base64,...` URL, so
 * callers can drop it straight into an `<img src>` with no object-URL cleanup. */
async function responseToDataUrl(res: Response): Promise<string> {
  const blob = await res.blob();
  return await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error ?? new Error("Failed to read image"));
    reader.readAsDataURL(blob);
  });
}

/** Renders `req` and returns a data URL — never touches the device. */
export async function previewWidget(req: WidgetRenderConfig): Promise<string> {
  let res: Response;
  try {
    res = await fetch(api("/api/widgets/preview"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    });
  } catch {
    throw new Error("Could not reach the add-on backend.");
  }
  if (!res.ok) {
    let detail = `Render failed (${res.status}).`;
    try {
      const body = (await res.json()) as ErrorBody;
      if (body?.detail) detail = body.detail;
    } catch {
      /* keep fallback */
    }
    throw new Error(detail);
  }
  return responseToDataUrl(res);
}

/** Renders `req` and pushes it to the active device; resolves with the
 * filename now displayed. */
export async function pushWidget(req: WidgetRenderConfig): Promise<string> {
  const { filename } = await sendJson<{ filename: string }>("/api/widgets/push", "POST", req);
  return filename;
}

// --- Local image library + push-with-display-settings ----------------------

export interface LibraryItem {
  id: string;
  name: string;
  /** millis since epoch */
  added: number;
  ext: string;
}

/** Display settings applied at push time. `mode`: auto = fill portrait / fit
 * landscape. */
export type DisplayMode = "auto" | "fit" | "fill";
export type BorderColor = "white" | "black";

export interface DisplaySettings {
  orientation: PanelOrientation;
  rotate: RotateDirection;
  mode: DisplayMode;
  border: BorderColor;
}

export function libraryList(): Promise<LibraryItem[]> {
  return request("/api/library");
}

/** Save an uploaded original (from a file `<input>` data URL) into the local
 * library via multipart upload. Does NOT push to the device. */
export async function libraryAdd(name: string, dataUrl: string): Promise<LibraryItem> {
  const blob = await (await fetch(dataUrl)).blob();
  const form = new FormData();
  form.append("file", blob, name);
  return request("/api/library", { method: "POST", body: form });
}

export function libraryDelete(id: string): Promise<void> {
  return request(`/api/library/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** The bytes URL of a library image — used directly as an `<img src>` (browser
 * cached). Returns a resolved promise so existing callers (which await it)
 * stay unchanged. */
export function libraryImage(id: string): Promise<string> {
  return Promise.resolve(api(`/api/library/${encodeURIComponent(id)}/bytes`));
}

/** Process a library image with the given display settings, push it to the
 * device, and resolve with the filename now displayed. */
export async function pushImage(libraryId: string, s: DisplaySettings): Promise<string> {
  const { filename } = await sendJson<{ filename: string }>("/api/push/image", "POST", {
    library_id: libraryId,
    orientation: s.orientation,
    rotate: s.rotate,
    mode: s.mode,
    border: s.border,
  });
  return filename;
}

// --- Geolocation -----------------------------------------------------------

/** Approximate location from the machine's public IP (Weather location
 * fallback). Rejects with a displayable message on failure. */
export function ipGeolocation(): Promise<{ lat: number; lon: number; city: string }> {
  return request("/api/geo/ip");
}

/** Reverse-geocode lat/lon to a city label (cosmetic only). Resolves with ""
 * when no name is available. */
export async function reverseGeocode(lat: number, lon: number): Promise<string> {
  const { city } = await request<{ city: string }>(`/api/geo/reverse?lat=${lat}&lon=${lon}`);
  return city ?? "";
}

/** Precise coordinates from the browser's `navigator.geolocation`. In an
 * insecure (non-HTTPS) context — common for a LAN Home Assistant instance —
 * this is unavailable and rejects, so callers fall back to `ipGeolocation`. */
export function browserGeolocation(
  timeoutMs = 10000,
): Promise<{ lat: number; lon: number }> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      reject(new Error("Location is not available in this browser."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lon: pos.coords.longitude }),
      (err) => reject(new Error(err.message || "Location permission was denied.")),
      { timeout: timeoutMs, maximumAge: 60_000, enableHighAccuracy: false },
    );
  });
}

/** Best available location for the Weather widget: precise browser coordinates
 * when granted, then a reverse-geocoded city label (empty if that fails).
 * Rejects only when the coordinates themselves are unavailable, so the
 * auto-default path can fall back to IP geolocation. */
export async function currentLocation(): Promise<{
  lat: number;
  lon: number;
  city: string;
}> {
  const { lat, lon } = await browserGeolocation();
  let city = "";
  try {
    city = await reverseGeocode(lat, lon);
  } catch {
    city = "";
  }
  return { lat, lon, city };
}

// --- Schedules & history ---------------------------------------------------

export function schedulesList(): Promise<Schedule[]> {
  return request("/api/schedules");
}

/** Creates (new `id`) or updates (existing `id`) one schedule and rebuilds the
 * live cron job set. */
export function scheduleSave(schedule: Schedule): Promise<void> {
  return sendJson("/api/schedules", "POST", schedule);
}

export function scheduleDelete(id: string): Promise<void> {
  return request(`/api/schedules/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** Manually triggers one schedule now (same overlap/retry/history logic a cron
 * trigger would use) and resolves with the resulting history entry. */
export function scheduleRunNow(id: string): Promise<HistoryEntry> {
  return request(`/api/schedules/${encodeURIComponent(id)}/run`, { method: "POST" });
}

export function historyList(limit = 200): Promise<HistoryEntry[]> {
  return request(`/api/history?limit=${limit}`);
}

// --- Error normalization ---------------------------------------------------

/** Raw device fail codes mapped to clear, human-readable text. */
const DEVICE_ERROR_MESSAGES: Record<string, string> = {
  NAME_TOO_LONG: "Device name is too long (16 characters max).",
  "Playlist not found": "That playlist no longer exists on the device.",
  "Bad args": "The device rejected the request (bad arguments).",
};

function humanizeDeviceError(msg: string): string {
  return DEVICE_ERROR_MESSAGES[msg.trim()] ?? msg;
}

/** Normalize whatever an API call rejected with into a displayable message,
 * translating known raw device fail codes into clear text. */
export function errorMessage(e: unknown): string {
  let raw: string;
  if (typeof e === "string") raw = e;
  else if (e instanceof Error) raw = e.message;
  else {
    try {
      raw = JSON.stringify(e);
    } catch {
      raw = String(e);
    }
  }
  return humanizeDeviceError(raw);
}
