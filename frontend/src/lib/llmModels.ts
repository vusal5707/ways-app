// Разбор сырых списков моделей Claude / GPT / Gemini в понятный выбор:
// отбрасываем картинки, озвучку, превью, исследовательские и прочие неподходящие для текста,
// оставляем по одной (самой свежей) модели на каждый уровень: умная / баланс / быстрая.

export type Tier = "smart" | "balanced" | "fast";

export type ModelInfo = {
  id: string;
  label: string; // «Claude Opus 5.5»
  tier: Tier;
  version: number[]; // для сравнения «свежести»
  dated: boolean; // снимок с датой (claude-…-20250805, gpt-…-2025-08-07)
};

export const TIER_HINT: Record<Tier, string> = {
  smart: "Самая умная, но дороже и медленнее",
  balanced: "Баланс качества и цены",
  fast: "Быстрая и дешёвая",
};

// Для каких задач нужна самая умная модель, а где хватит сбалансированной
export const TASK_TIER: Record<string, Tier> = {
  prompt: "smart",
  link_video: "smart",
  ugc: "smart",
  idea: "smart",
  clips: "balanced",
  caption: "balanced",
};

// Слова, по которым модель точно не для текстовых задач
const JUNK = /(image|imagen|nano-banana|veo|tts|audio|speech|transcribe|whisper|realtime|live|embed|embedding|moderation|dall-e|sora|vision|research|search|robotics|computer-use|aqa|codex|instruct|preview|exp|experimental|latest|learnlm|gemma|antigravity|thinking|oss|chat)/i;

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function parseClaude(id: string): ModelInfo | null {
  // новый формат: claude-opus-5-5, claude-sonnet-4-5-20250929, claude-opus-4-20250514
  let m = id.match(/^claude-(opus|sonnet|haiku)-(\d+)(?:-(\d{1,2}))?(?:-(\d{8}))?$/);
  let family: string, ver: number[], dated: boolean;
  if (m) {
    family = m[1]; ver = [+m[2], m[3] ? +m[3] : 0]; dated = !!m[4];
  } else {
    // старый формат: claude-3-5-sonnet-20241022
    m = id.match(/^claude-(\d+)(?:-(\d{1,2}))?-(opus|sonnet|haiku)(?:-(\d{8}|latest))?$/);
    if (!m) return null;
    family = m[3]; ver = [+m[1], m[2] ? +m[2] : 0]; dated = !!m[4];
  }
  const tier: Tier = family === "opus" ? "smart" : family === "sonnet" ? "balanced" : "fast";
  const v = ver[1] ? `${ver[0]}.${ver[1]}` : `${ver[0]}`;
  return { id, label: `Claude ${cap(family)} ${v}`, tier, version: ver, dated };
}

function parseGpt(id: string): ModelInfo | null {
  // gpt-5, gpt-5.2, gpt-5-mini, gpt-4.1-nano, gpt-5-2025-08-07
  const m = id.match(/^gpt-(\d+)(?:\.(\d+))?(?:-(mini|nano))?(?:-(\d{4}-\d{2}-\d{2}))?$/);
  if (!m) return null;
  const ver = [+m[1], m[2] ? +m[2] : 0];
  const size = m[3];
  const tier: Tier = size === "nano" ? "fast" : size === "mini" ? "balanced" : "smart";
  const v = ver[1] ? `${ver[0]}.${ver[1]}` : `${ver[0]}`;
  return { id, label: `GPT-${v}${size ? ` ${size}` : ""}`, tier, version: ver, dated: !!m[4] };
}

function parseGemini(id: string): ModelInfo | null {
  // gemini-2.5-pro, gemini-3.5-flash, gemini-3.1-flash-lite, gemini-2.0-flash-001
  const m = id.match(/^gemini-(\d+)(?:\.(\d+))?-(pro|flash|flash-lite)(?:-(\d{3}))?$/);
  if (!m) return null;
  const ver = [+m[1], m[2] ? +m[2] : 0];
  const tier: Tier = m[3] === "pro" ? "smart" : m[3] === "flash" ? "balanced" : "fast";
  const v = ver[1] ? `${ver[0]}.${ver[1]}` : `${ver[0]}`;
  const name = m[3] === "flash-lite" ? "Flash-Lite" : cap(m[3]);
  return { id, label: `Gemini ${v} ${name}`, tier, version: ver, dated: !!m[4] };
}

export function parseModel(provider: string, id: string): ModelInfo | null {
  if (JUNK.test(id)) return null;
  if (provider === "anthropic") return parseClaude(id);
  if (provider === "openai") return parseGpt(id);
  if (provider === "gemini") return parseGemini(id);
  return null;
}

/** Человеческое имя модели, если она узнаётся; иначе null */
export function modelLabel(provider: string, id: string): string | null {
  const p = parseModel(provider, id) ?? (provider === "anthropic" ? parseClaude(id) : provider === "openai" ? parseGpt(id) : parseGemini(id));
  return p?.label ?? null;
}

const newer = (a: ModelInfo, b: ModelInfo) => {
  for (let i = 0; i < Math.max(a.version.length, b.version.length); i++) {
    const d = (a.version[i] ?? 0) - (b.version[i] ?? 0);
    if (d) return d > 0;
  }
  // при равной версии предпочитаем алиас без даты — он сам обновляется
  return !a.dated && b.dated;
};

/** Короткий список: самая свежая модель каждого уровня, в порядке умная → баланс → быстрая */
export function curate(provider: string, ids: string[]): ModelInfo[] {
  const best: Partial<Record<Tier, ModelInfo>> = {};
  for (const id of ids) {
    const info = parseModel(provider, id);
    if (!info) continue;
    const cur = best[info.tier];
    if (!cur || newer(info, cur)) best[info.tier] = info;
  }
  // «умная» модель старого поколения (Gemini 2.5 Pro при наличии 3.x Flash) уже не умнее — не показываем её как лучшую
  if (best.smart && best.balanced && best.smart.version[0] < best.balanced.version[0]) delete best.smart;
  return (["smart", "balanced", "fast"] as Tier[]).flatMap((t) => (best[t] ? [best[t]!] : []));
}

/** Рекомендуемая модель для задачи из короткого списка */
export function recommend(curated: ModelInfo[], task?: string): ModelInfo | undefined {
  const want = (task && TASK_TIER[task]) || "smart";
  const order: Tier[] = want === "smart" ? ["smart", "balanced", "fast"] : ["balanced", "smart", "fast"];
  for (const t of order) {
    const m = curated.find((c) => c.tier === t);
    if (m) return m;
  }
  return undefined;
}
