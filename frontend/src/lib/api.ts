export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function detail(body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((e) => (e as { msg?: string }).msg ?? "").join("; ");
  }
  return "Ошибка запроса";
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (json !== undefined) headers.set("Content-Type", "application/json");
  const resp = await fetch(path, {
    credentials: "same-origin",
    ...rest,
    headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  const text = await resp.text();
  const body = text ? JSON.parse(text) : null;
  if (!resp.ok) {
    if (resp.status === 401 && !path.startsWith("/api/auth/login")) window.dispatchEvent(new Event("ways:logout"));
    throw new ApiError(resp.status, detail(body));
  }
  return body as T;
}

export async function upload(file: File): Promise<{ key: string; url: string; public_url: string }> {
  const form = new FormData();
  form.append("file", file);
  return api("/api/uploads", { method: "POST", body: form });
}

export type Prefs = { theme: "dark" | "light"; ai_label: boolean };
export type Me = { id: number; email: string; name: string; role: "owner" | "user"; prefs: Prefs };

export type ModelSummary = {
  endpoint_id: string;
  family: string;
  family_name: string;
  title: string;
  category: "video" | "image";
  description: string;
  enabled: boolean;
  price_per_second: number | null;
  price_per_run: number | null;
  docs_url: string;
};

export type JsonSchema = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
  multipleOf?: number;
  maxLength?: number;
  items?: JsonSchema;
  minItems?: number;
  maxItems?: number;
  properties?: Record<string, JsonSchema>;
  required?: string[];
};

export type ModelFull = ModelSummary & { input_schema: JsonSchema; usage_notes: string[] };

export type GenFile = { key: string; kind: "video" | "image" | "audio" | "original"; url: string };
export type Generation = {
  id: string;
  endpoint_id: string;
  model_title: string;
  category: string;
  prompt: string;
  params: Record<string, unknown>;
  status: "queued" | "submitted" | "completed" | "failed" | "nsfw" | "canceled";
  error: string;
  estimated_cost: number;
  cost: number;
  files: GenFile[];
  ai_label: boolean;
  favorite: boolean;
  preset_name: string;
  created_at: string;
  finished_at: string | null;
};

export type Job = {
  id: string;
  kind: "clips" | "link_video" | "ugc" | "reformat";
  title: string;
  status: "queued" | "running" | "completed" | "failed" | "canceled";
  stage: string;
  progress: number;
  options: Record<string, unknown>;
  result: Record<string, unknown>;
  error: string;
  cost: number;
  cancel_requested: boolean;
  created_at: string;
  finished_at: string | null;
  clips?: Generation[];
  scenes?: { total: number; done: number; failed: number };
};

export type FormatVariant = Generation & { aspect: string };
export type Formats = {
  source: Generation & { aspect: string; width: number; height: number };
  variants: FormatVariant[];
  job: Job | null;
  formats: { id: string; width: number; height: number; hint: string }[];
};

export type KeyInfo = {
  service: string;
  name: string;
  set: boolean;
  hint: string;
  updated_at: string | null;
  checked_at: string | null;
  check_ok: boolean | null;
  check_message: string;
};

export type BudgetSummary = {
  today: number;
  month: number;
  reserved_today: number;
  daily_limit: number | null;
  monthly_limit: number | null;
  per_generation_limit: number | null;
};

export type StopState = { stop_all: boolean; stopped_at: string | null; stopped_by: string };

export const usd = (n: number | null | undefined) =>
  n === null || n === undefined ? "—" : `$${n.toFixed(n !== 0 && Math.abs(n) < 1 ? 3 : 2)}`;

export const ACTIVE = new Set(["queued", "submitted"]);

export const STATUS_LABEL: Record<string, string> = {
  queued: "В очереди",
  submitted: "Генерируется",
  completed: "Готово",
  failed: "Ошибка",
  nsfw: "Модерация",
  canceled: "Отменено",
};

// ------------------------------------------------------------------ публикации
export type PubStatus = "new" | "awaiting" | "scheduled" | "publishing" | "published" | "partial" | "failed"
  | "rejected" | "canceled" | "replaced";

export type PubResult = { platform: string; success: boolean; url: string | null; error: string; skipped: boolean };

export type Publication = {
  id: string;
  generation_id: string;
  status: PubStatus;
  profile: string;
  platforms: string[];
  title: string;
  caption: string;
  hashtags: string[];
  overrides: Record<string, string>;
  options: Record<string, string>;
  ai_label: boolean;
  approval: boolean;
  when: "now" | "slot" | "at";
  scheduled_at: string | null;
  results: PubResult[];
  error: string;
  source: "manual" | "auto" | "redo";
  replaced_by: string | null;
  telegram: boolean;
  created_at: string;
  published_at: string | null;
  text: string;
  generation?: { id: string; status: string; prompt: string; model_title: string; cost: number; video_url: string | null };
};

export type CaptionConf = {
  auto: boolean; language: string; tone: string; length: "short" | "medium" | "long"; hashtags: number;
  emoji: boolean; signature: string; extra: string;
};

export type PublishConf = {
  profile: string; platforms: string[]; approval: boolean; auto_send: boolean; when: "now" | "slot";
  slots: string[]; timezone: string; caption: CaptionConf; tiktok_privacy: string;
  youtube_privacy: "public" | "unlisted" | "private"; instagram_type: "REELS" | "STORIES"; first_comment: string;
};

export type Alerts = { gen_failed: boolean; pub_failed: boolean; published: boolean; system: boolean };

export type PublishSettings = {
  publish: PublishConf;
  alerts: Alerts;
  platforms: Record<string, string>;
  telegram: { linked: boolean; username: string; name: string; bot_ready: boolean };
  uploadpost_ready: boolean;
};

export type UpProfile = { username: string; display_name: string; accounts: Record<string, { name: string; reauth: boolean }> };
export type UpProfiles = { connected: boolean; plan?: string; limit?: number; error: string; profiles: UpProfile[] };

export const PUB_LABEL: Record<PubStatus, string> = {
  new: "Готовится",
  awaiting: "Ждёт решения",
  scheduled: "Запланировано",
  publishing: "Публикуется",
  published: "Опубликовано",
  partial: "Не везде",
  failed: "Ошибка",
  rejected: "Отклонено",
  canceled: "Отменено",
  replaced: "Переделано",
};

export const PUB_COLOR: Record<PubStatus, string> = {
  new: "bg-zinc-500", awaiting: "bg-warn", scheduled: "bg-sky-400", publishing: "bg-sky-400",
  published: "bg-ok", partial: "bg-warn", failed: "bg-danger", rejected: "bg-zinc-500",
  canceled: "bg-zinc-500", replaced: "bg-zinc-500",
};

export const fmtDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("ru", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";

/** datetime-local ↔ ISO */
export const toLocalInput = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
export const fromLocalInput = (value: string) => (value ? new Date(value).toISOString() : null);

export const PUBLISH_SETTINGS_KEY = ["publish-settings"];

// ------------------------------------------------------------------ сценарии

export type XY = { x: number; y: number };
export type ScStep = { id: string; type: string; config: Record<string, any>; pos?: XY; next?: string | null; else?: string | null };
export type ScTrigger = { type: string; timezone?: string; [k: string]: any };
export type Scenario = {
  id: string; name: string; description: string; template: string; enabled: boolean;
  trigger: ScTrigger; steps: ScStep[]; limits: { max_runs_per_day: number; max_cost_per_run: number };
  next_run_at: string | null; last_run_at: string | null; last_error: string; recent_ideas: string[];
  webhook_url?: string; runs?: Record<string, number>; recent_runs?: ScRun[];
};
export type ScRunStatus = "queued" | "running" | "waiting" | "completed" | "skipped" | "failed" | "canceled";
export type ScLog = { at: string; level: "info" | "warn" | "error"; message: string; step?: number };
export type ScRun = {
  id: string; scenario_id: string; scenario_name?: string; status: ScRunStatus; source: string; title: string;
  step_index: number; path?: string[]; current?: string | null; error: string; cost: number; videos: string[]; publications: string[];
  created_at: string | null; finished_at: string | null;
  log?: ScLog[]; trigger_data?: Record<string, string>; idea?: { title?: string; prompt?: string; caption?: string } | null;
  steps?: { id?: string; type: string; title: string }[];
};
export type ScMeta = {
  triggers: Record<string, string>; steps: Record<string, string>;
  templates: Record<string, { name: string; description: string; trigger: string; steps: string[] }>;
  holidays: { date: string; name: string }[]; platforms: Record<string, string>;
  link_styles: Record<string, string>; ugc_tones: Record<string, string>; voices: string[];
  presets: { id: number; name: string; endpoint_id: string }[]; timezone: string; llm_ready: boolean;
  keys: Record<string, boolean>; trend_sources: Record<string, string>; trend_kinds: Record<string, string>;
};

// ------------------------------------------------------------------ тренды
export type Trend = {
  id: string; source: "google" | "youtube" | "tiktok"; kind: "topic" | "video" | "hashtag" | "sound"; region: string;
  title: string; url: string; text: string; metric: number | null; rank: number; new: boolean;
  extra: { image?: string; channel?: string; seconds?: number; short?: boolean; stage?: string; posts?: number;
           hashtags?: string[]; news?: { title: string; url: string }[]; videos?: number; sound?: string };
  first_seen_at: string | null;
};
export type TrendSettings = {
  enabled: boolean; sources: Record<string, boolean>; regions: Record<string, string[]>;
  every_hours: Record<string, number>; tiktok_kinds: string[]; tiktok_actor: string; youtube_category: string;
};
export type TrendStatus = {
  sources: Record<string, string>; kinds: Record<string, string>; enabled: Record<string, boolean>;
  regions: Record<string, string[]>; refreshing: boolean; checked_at: string | null;
  state: Record<string, { at: string; ok: boolean; message: string; count: number }>;
  keys: { youtube: boolean; apify: boolean }; settings?: TrendSettings;
};
export type TrendIdea = { title: string; prompt: string; caption: string; hashtags: string[] };

export const compact = (n: number | null | undefined) =>
  n ? new Intl.NumberFormat("ru", { notation: "compact", maximumFractionDigits: 1 }).format(n) : "";

export const RUN_LABEL: Record<ScRunStatus, string> = {
  queued: "В очереди", running: "Идёт", waiting: "Ждёт ролик", completed: "Готово", skipped: "Пропущен",
  failed: "Ошибка", canceled: "Отменён",
};
export const RUN_COLOR: Record<ScRunStatus, string> = {
  queued: "bg-zinc-400", running: "bg-sky-400 dot-live", waiting: "bg-sky-400 dot-live", completed: "bg-ok",
  skipped: "bg-zinc-500", failed: "bg-danger", canceled: "bg-zinc-500",
};

export type LogoPosition = "top-left" | "top-center" | "top-right" | "center-left" | "center" | "center-right"
  | "bottom-left" | "bottom-center" | "bottom-right";
export type StyleConfig = {
  colors: { primary: string; accent: string; text: string };
  logo: { key: string; position: LogoPosition; size: number; opacity: number; margin: number;
          on_generations: boolean; on_studio: boolean };
  subtitles: {
    font: string; size: number; bold: boolean; uppercase: boolean; color: string; highlight: string;
    highlight_mode: "color" | "scale" | "none"; outline_color: string; outline: number; shadow: number;
    box: boolean; box_color: string; box_opacity: number; position: "top" | "middle" | "bottom";
    offset: number; words: number;
  };
};
export type BrandStyle = { id: string | null; name: string; config: StyleConfig; logo_url: string | null;
                           fonts: string[]; defaults: StyleConfig };
