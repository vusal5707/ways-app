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

export type GenFile = { key: string; kind: "video" | "image" | "audio"; url: string };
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
  kind: "clips" | "link_video" | "ugc";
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
