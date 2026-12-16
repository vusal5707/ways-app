// Каталог Higgsfield приходит плоским списком вариантов: «Kling 3.0 — Pro · Image to video»,
// «Kling 3.0 — Turbo · Text to video» и т. д. Здесь мы собираем его обратно в семейства:
// семейство = одна понятная модель, внутри — уровни качества (Turbo / Standard / Pro / 4K)
// и режимы (из текста, из картинки, по референсам…). Режим «текст/картинка» выбирается сам.
import { usd, type ModelSummary } from "./api";

export type Mode = "text" | "image" | "reference" | "edit" | "extend" | "motion" | "other";

export type Variant = { m: ModelSummary; tier: string; mode: Mode; modeName: string };

export type FamilyInfo = { desc: string; badge?: string; rank: number };

export type Family = {
  key: string;
  name: string;
  category: "video" | "image";
  variants: Variant[];
  tiers: string[]; // по возрастанию качества
  modes: Mode[];
  info: FamilyInfo;
  featured: boolean;
};

export const BADGE = { rec: "Рекомендуем", best: "Лучшее качество", cheap: "Быстро и дёшево", sound: "Со звуком" } as const;

// Короткие описания и метки для знакомых семейств. Чем меньше rank, тем выше в списке.
// Неизвестные семейства всё равно показываются — в «Все модели», с описанием из каталога.
const INFO: Record<string, FamilyInfo> = {
  // видео
  "kling-3": { rank: 1, badge: BADGE.rec, desc: "Универсальная: живое движение, точно следует описанию" },
  "seedance-2-5": { rank: 2, badge: BADGE.best, desc: "Самая детальная картинка, понимает референсы, умеет править и продлевать видео" },
  "cinema-studio-4": { rank: 3, desc: "Кинематографичные кадры с управлением камерой и стилем" },
  "kling-2-6": { rank: 4, badge: BADGE.sound, desc: "Ролик сразу со звуком и голосом" },
  "kling-2-5-turbo": { rank: 5, badge: BADGE.cheap, desc: "Хорошее качество за небольшие деньги" },
  "ltx-2-5": { rank: 6, badge: BADGE.cheap, desc: "Быстрые черновики, чтобы проверить идею" },
  "wan-3": { rank: 7, desc: "Сильная альтернатива Kling, есть режим по референсам" },
  "minimax-h3": { rank: 8, desc: "Выразительная мимика и динамичные сцены" },
  "pixverse-v6": { rank: 9, desc: "Яркие стилизованные ролики, можно со звуком" },
  "kling-3-motion-control": { rank: 20, desc: "Переносит движение из вашего видео на картинку" },
  "kling-o3": { rank: 21, desc: "Создание и правка видео по кадрам и референсам" },
  "kling-omni": { rank: 22, desc: "Создание и правка видео по картинкам и видео-образцам" },
  "seedance-2": { rank: 30, desc: "Прошлая версия Seedance" },
  "wan-3-prime": { rank: 31, desc: "Wan 3.0 с повышенным качеством" },
  "hailuo-2-3": { rank: 32, desc: "Недорогая модель MiniMax" },
  "happy-horse-1-1": { rank: 33, desc: "Модель Alibaba: из текста, картинки или референсов" },
  "grok-video-1-5": { rank: 34, desc: "Видео от xAI, можно по аудио" },
  genjutsu: { rank: 35, desc: "Перенос движения, замена объектов и рестайл готового видео" },
  // картинки
  "soul-2": { rank: 1, badge: BADGE.rec, desc: "Портреты, мода и эдиториал в фирменных стилях" },
  "recraft-v4-1-pro": { rank: 2, badge: BADGE.best, desc: "Чёткие 2K-картинки, контроль палитры и фона" },
  "ideogram-4": { rank: 3, desc: "Лучше всех пишет текст на картинке" },
  "z-image-turbo": { rank: 4, badge: BADGE.cheap, desc: "Быстрые картинки 1K/2K" },
  "qwen-image-3": { rank: 5, desc: "Создание и правка картинок по 1–3 образцам" },
  "marketing-studio-image": { rank: 6, desc: "Рекламные картинки и их правка" },
  "ads-studio": { rank: 7, desc: "Из брифа — до 8 рекламных концептов" },
  "soul-cinema": { rank: 8, desc: "Кадры в стиле кино" },
  "grok-image-2": { rank: 9, desc: "Создание и правка по 10 референсам" },
};

// Показываем сразу (без «Все модели») — только эти, если они есть в каталоге
const FEATURED_RANK = 9;

const TIER_ORDER = ["lite", "turbo", "fast", "std", "standard", "pro", "master", "prime", "1080p", "2k", "4k"];
const tierRank = (t: string) => {
  const i = TIER_ORDER.indexOf(t.toLowerCase());
  return i < 0 ? TIER_ORDER.length : i;
};

export const TIER_HINT: Record<string, string> = {
  turbo: "Быстрее и дешевле", fast: "Быстрее и дешевле", lite: "Быстрее и дешевле",
  standard: "Оптимально по цене", std: "Оптимально по цене",
  pro: "Выше детализация", master: "Максимум деталей", "4k": "Максимальное разрешение, дороже всего",
};
export const tierName = (t: string) => (/^std$/i.test(t) ? "Standard" : t);

export const MODE_NAME: Record<Mode, string> = {
  text: "Из текста", image: "Из картинки", reference: "По референсам", edit: "Править видео",
  extend: "Продлить видео", motion: "Перенос движения", other: "Другое",
};

function modeOf(s: string): Mode {
  const t = s.toLowerCase();
  if (/reference/.test(t)) return "reference";
  if (/extend/.test(t)) return "extend";
  if (/edit|restyle|replace/.test(t)) return "edit";
  if (/motion/.test(t)) return "motion";
  if (/image[ -]to[ -]|frame|start/.test(t)) return "image";
  if (/text[ -]to[ -]|^generate|^create/.test(t)) return "text";
  return "other";
}

export function parseVariant(m: ModelSummary): Variant {
  const fam = m.family_name || m.family;
  const rest = m.title.startsWith(`${fam} — `) ? m.title.slice(fam.length + 3) : m.title;
  const parts = rest.split(" · ").map((s) => s.trim());
  const tier = parts.length > 1 ? parts[0] : "";
  const modeName = parts[parts.length - 1];
  let mode = modeOf(modeName);
  if (mode === "other") mode = modeOf(m.endpoint_id);
  // в семействах картинок «обычный» режим — это генерация из текста
  if (mode === "other" && m.category === "image") mode = "text";
  return { m, tier, mode, modeName };
}

export function groupFamilies(models: ModelSummary[]): Family[] {
  const map = new Map<string, Family>();
  for (const m of models) {
    const v = parseVariant(m);
    let f = map.get(m.family);
    if (!f) {
      const known = INFO[m.family];
      f = {
        key: m.family, name: m.family_name || m.family, category: m.category, variants: [], tiers: [], modes: [],
        info: known ?? { rank: 100, desc: m.description },
        featured: !!known && known.rank <= FEATURED_RANK,
      };
      map.set(m.family, f);
    }
    f.variants.push(v);
    if (v.tier && !f.tiers.includes(v.tier)) f.tiers.push(v.tier);
    if (!f.modes.includes(v.mode)) f.modes.push(v.mode);
  }
  const list = [...map.values()];
  for (const f of list) {
    f.tiers.sort((a, b) => tierRank(a) - tierRank(b));
    if (!f.info.desc) f.info = { ...f.info, desc: f.variants[0].m.description };
  }
  return list.sort((a, b) => a.info.rank - b.info.rank || a.name.localeCompare(b.name));
}

/** Режимы, которые пользователь выбирает сам (текст/картинка выбираются автоматически). */
export const extraModes = (f: Family) => f.modes.filter((m) => m !== "text" && m !== "image");

/** Подбираем вариант семейства: нужный уровень качества и режим, с разумными запасными вариантами. */
export function pickVariant(f: Family, want: { tier?: string; mode?: Mode; hasImage?: boolean }): Variant {
  const wantedMode: Mode = want.mode && want.mode !== "text" && want.mode !== "image"
    ? want.mode
    : want.hasImage && f.modes.includes("image") ? "image" : f.modes.includes("text") ? "text" : f.modes[0];
  const sameMode = f.variants.filter((v) => v.mode === wantedMode);
  const pool = sameMode.length ? sameMode : f.variants;
  const tiers = pool.map((v) => v.tier);
  const tier = want.tier && tiers.includes(want.tier) ? want.tier : defaultTier(tiers);
  return pool.find((v) => v.tier === tier) ?? pool[0];
}

function defaultTier(tiers: string[]): string {
  for (const t of ["standard", "std", "pro"]) {
    const hit = tiers.find((x) => x.toLowerCase() === t);
    if (hit) return hit;
  }
  return [...tiers].sort((a, b) => tierRank(a) - tierRank(b))[0] ?? "";
}

/** Цена варианта или null, если владелец её не задал. */
export function priceText(m: ModelSummary): string | null {
  if (m.price_per_second !== null) return `${usd(m.price_per_second)}/с`;
  if (m.price_per_run !== null) return `${usd(m.price_per_run)} за запуск`;
  return null;
}

/** «от $0.05/с» по самому дешёвому варианту семейства. */
export function familyPrice(f: Family): string | null {
  const perSec = f.variants.map((v) => v.m.price_per_second).filter((p): p is number => p !== null);
  if (perSec.length) return `от ${usd(Math.min(...perSec))}/с`;
  const perRun = f.variants.map((v) => v.m.price_per_run).filter((p): p is number => p !== null);
  if (perRun.length) return `от ${usd(Math.min(...perRun))}`;
  return null;
}

export function matches(f: Family, q: string): boolean {
  const s = q.trim().toLowerCase();
  if (!s) return true;
  const hay = [f.name, f.key, f.info.desc, f.info.badge ?? "", ...f.variants.map((v) => v.m.title + " " + v.m.endpoint_id)]
    .join(" ").toLowerCase();
  return s.split(/\s+/).every((w) => hay.includes(w));
}
