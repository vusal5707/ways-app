import { api } from "../lib/api";

type TgWebApp = {
  initData: string; colorScheme: "light" | "dark"; platform: string;
  ready(): void; expand(): void; close(): void; openLink(url: string): void;
  onEvent(name: string, fn: () => void): void; offEvent(name: string, fn: () => void): void;
  setHeaderColor?(c: string): void; setBackgroundColor?(c: string): void;
  BackButton: { show(): void; hide(): void; onClick(fn: () => void): void; offClick(fn: () => void): void };
};
declare global { interface Window { Telegram?: { WebApp?: TgWebApp } } }

const KEY = "ssm-init";

/** Подпись Telegram лежит в адресе только при первом открытии, дальше помним её до закрытия вкладки. */
function readInitData(): string {
  const raw = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
  try {
    if (raw) sessionStorage.setItem(KEY, raw);
    return raw ?? sessionStorage.getItem(KEY) ?? "";
  } catch { return raw ?? ""; }
}
export const initData = readInitData();
export const inTelegram = !!initData;

export function loadTelegram(): Promise<TgWebApp | null> {
  if (!inTelegram) return Promise.resolve(null);
  if (window.Telegram?.WebApp) return Promise.resolve(window.Telegram.WebApp);
  return new Promise((done) => {
    const s = document.createElement("script");
    s.src = "https://telegram.org/js/telegram-web-app.js";
    s.onload = () => done(window.Telegram?.WebApp ?? null);
    s.onerror = () => done(null);
    document.head.append(s);
  });
}

export function ss<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  return api<T>(`/api/ss${path}`, { ...init, headers: initData ? { "X-Telegram-Init-Data": initData } : {} });
}

export type Kind = "phones" | "cars" | "other";
export type Mode = "instant" | "hourly" | "daily";
export type Filters = {
  model: string; price_min: number | null; price_max: number | null; price_by_memory: Record<string, number>;
  memory: number[]; condition: "" | "new" | "used"; year_min: number | null; year_max: number | null;
  mileage_max: number | null; fuel: string[]; gearbox: string[]; city: string[]; near_city: string;
  near_km: number | null; words_all: string[]; words_any: string[]; words_not: string[];
};
export type Section = { path: string; name: string };
export type Search = {
  id: number; name: string; kind: Kind; sections: Section[]; filters: Filters; summary: string; mode: Mode;
  notify_drop: boolean; urgent_below: number | null; paused: boolean; ready: boolean; checked_at: string | null;
  error: string; total: number; new: number; drop: number;
};
export type Conf = { quiet_on: boolean; quiet_from: string; quiet_to: string; digest_at: string };
export type State = {
  searches: Search[]; settings: Conf; modes: Record<Mode, string>; stages: Record<string, string>;
  checklists: Record<Kind, string[]>; fuel: Record<string, string>; gearbox: Record<string, string>; cities: string[];
  stop_words: Record<Kind, string[]>; telegram: boolean; ai: boolean;
};
export type Hit = {
  id: number; search_id: number; search: string; kind: Kind; name: string; price: number | null;
  old_price: number | null; city: string; image: string; at: string; new: boolean; cheap: boolean; favorite: boolean;
  stage: string; active: boolean; url: string; remind_at: string | null;
};
export type Analysis = {
  summary: string; translation: string; pros: string[]; cons: string[]; risks: string[]; photos: string;
  questions: string[]; offer: number | null; message_lv: string; message_ru: string; price: number | null; at: string;
};
export type HitFull = Hit & {
  images: string[]; text: string; options: Record<string, string>; memory: number | null; year: number | null;
  mileage: number | null; engine: string; fuel: string; gearbox: string; condition: string; first_seen_at: string;
  history: { price: number; at: string }[]; note: string; checklist: string[]; costs: Record<string, number>;
  unknown: string[]; detailed: boolean; ai: Analysis | null;
};
export type Draft = { name: string; kind: Kind; sections: Section[]; filters: Filters };

export const EMPTY: Filters = {
  model: "", price_min: null, price_max: null, price_by_memory: {}, memory: [], condition: "", year_min: null,
  year_max: null, mileage_max: null, fuel: [], gearbox: [], city: [], near_city: "", near_km: null, words_all: [],
  words_any: [], words_not: [],
};

export const money = (n: number | null) =>
  n === null ? "Цена не указана" : `${String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0")}\u00a0€`;

export function ago(iso: string | null): string {
  if (!iso) return "";
  const min = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 60_000));
  if (min < 1) return "только что";
  if (min < 60) return `${min} мин назад`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} ч назад`;
  return new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

/** 1 новое, 3 новых */
export const plural = (n: number, one: string, many: string) =>
  `${n} ${n % 10 === 1 && n % 100 !== 11 ? one : many}`;
