/* Формы настроек сценария: триггер и шаги. Общие для списка и холста. */
import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, RefreshCw, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, type ModelSummary, type ScMeta, type ScStep, type ScTrigger, type Scenario } from "../lib/api";
import { Toggle } from "./ui";
import { err, TRIGGER_ICON } from "../pages/Scenarios";

export const DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
export const VARS = [
  ["{{trigger.title}}", "заголовок новости, товара или праздника"],
  ["{{trigger.link}}", "ссылка из ленты или вебхука"],
  ["{{trigger.text}}", "текст записи или описание тренда"],
  ["{{trigger.hashtags}}", "хэштеги тренда"],
  ["{{idea.title}}", "название идеи от ИИ"],
  ["{{idea.prompt}}", "промпт идеи для видеомодели"],
  ["{{date}}", "сегодняшняя дата"],
];
export const STEP_HINT: Record<string, string> = {
  idea: "ИИ придумывает ролик: название, промпт, подпись и хештеги. Не повторяет прошлые идеи.",
  condition: "Если условие не выполнено, запуск спокойно завершается без расходов.",
  generate: "Заказывает ролик в Higgsfield по промпту (обычно из идеи).",
  link_video: "Ролик-обзор с озвучкой по ссылке на товар или статью.",
  ugc: "Герой говорит на камеру и советует товар по ссылке.",
  clips: "Режет длинное видео (YouTube) на короткие ролики с субтитрами.",
  publish: "Отправляет готовые ролики на одобрение в Telegram или сразу публикует.",
  notify: "Просто сообщение вам в Telegram.",
  delay: "Ждёт заданное время и идёт дальше.",
};
export const STEP_DEFAULTS: Record<string, Record<string, unknown>> = {
  idea: { brief: "", topics: [], rotate: true, style: "", language: "русский", extra: "" },
  condition: { kind: "contains", words: [] },
  generate: { endpoint_id: "", preset_id: null, prompt: "{{idea.prompt}}", variants: 1 },
  link_video: { url: "{{trigger.link}}", style: "review", seconds: 30, endpoint_id: "", voice: true, voice_name: "nova", subtitles: true },
  ugc: { url: "{{trigger.link}}", tone: "honest", seconds: 15, endpoint_id: "", image_endpoint_id: "", actor_notes: "", subtitles: true },
  clips: { url: "{{trigger.link}}", count: 3, min_seconds: 15, max_seconds: 60, layout: "crop", subtitles: true },
  publish: { approval: true, when: "slot", platforms: [], use_idea_text: true },
  notify: { text: "" },
  delay: { minutes: 60 },
};

export type Cfg = Record<string, any>;

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

export function Chips<T extends string | number>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {options.map(([v, label]) => (
        <button key={String(v)} type="button" className={clsx("chip", value === v && "chip-on")} onClick={() => onChange(v)}>{label}</button>
      ))}
    </div>
  );
}

const listText = (v: unknown) => (Array.isArray(v) ? v.join("\n") : "");
const textList = (s: string) => s.split(/\n|,/).map((x) => x.trim()).filter(Boolean);

/** Список, который редактируется как текст: строка — элемент. Хранит свой текст, чтобы не съедать переносы. */
export function ListInput({ value, onChange, placeholder, rows = 3 }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string; rows?: number }) {
  const [text, setText] = useState(listText(value));
  return <textarea className="input" rows={rows} value={text} placeholder={placeholder}
                   onChange={(e) => { setText(e.target.value); onChange(textList(e.target.value)); }} />;
}

export function ModelSelect({ value, models, onChange, empty = "Выберите модель" }: { value: string; models?: ModelSummary[]; onChange: (v: string) => void; empty?: string }) {
  return (
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{models ? (models.length ? empty : "Нет подходящих моделей — включите их в админке") : "Загрузка…"}</option>
      {models?.map((m) => <option key={m.endpoint_id} value={m.endpoint_id}>{m.family_name ? `${m.family_name} · ` : ""}{m.title}</option>)}
    </select>
  );
}

/** Несколько значений из списка: ничего не выбрано — значит «все». */
export function MultiChips({ value, options, onChange }: { value: string[]; options: Record<string, string>; onChange: (v: string[]) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {Object.entries(options).map(([k, label]) => (
        <button key={k} type="button" className={clsx("chip", value.includes(k) && "chip-on")}
                onClick={() => onChange(value.includes(k) ? value.filter((x) => x !== k) : [...value, k])}>{label}</button>
      ))}
    </div>
  );
}

function TrendTriggerForm({ t, set, meta }: { t: ScTrigger; set: (p: Partial<ScTrigger>) => void; meta: ScMeta }) {
  return (
    <>
      <Field label="Источники" hint="Ничего не выбрано — все. Что и как часто собирать, настраивается на странице «Тренды».">
        <MultiChips value={t.sources ?? []} options={meta.trend_sources} onChange={(v) => set({ sources: v })} />
      </Field>
      <Field label="Виды трендов" hint="Ничего не выбрано — все">
        <MultiChips value={t.kinds ?? []} options={meta.trend_kinds} onChange={(v) => set({ kinds: v })} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Страны (коды через запятую)" hint="Пусто — любые, например RU, US">
          <ListInput value={t.regions ?? []} rows={1} placeholder="RU, US" onChange={(v) => set({ regions: v.map((x) => x.toUpperCase()) })} />
        </Field>
        <Field label="Только со словами (по одному в строке)" hint="Пусто — любые тренды">
          <ListInput value={t.words ?? []} onChange={(v) => set({ words: v })} rows={2} />
        </Field>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Проверять раз в, минут">
          <input type="number" min={10} className="input" value={t.check_minutes ?? 60} onChange={(e) => set({ check_minutes: Number(e.target.value) })} />
        </Field>
        <Field label="Роликов за одну проверку, не больше">
          <input type="number" min={1} max={5} className="input" value={t.max_per_check ?? 1} onChange={(e) => set({ max_per_check: Number(e.target.value) })} />
        </Field>
      </div>
      <Toggle on={t.only_new ?? true} onChange={(v) => set({ only_new: v })} label="Только новые тренды"
              hint="Включено — первая проверка запоминает текущие тренды, ролики будут по появившимся позже. Выключено — сразу берёт самые популярные." />
      <p className="text-xs text-muted">Ручной запуск берёт самый популярный тренд, по которому ещё не было ролика.</p>
    </>
  );
}

// ------------------------------------------------------------------ триггер

export function TriggerForm({ t, set, meta, sc }: { t: ScTrigger; set: (p: Partial<ScTrigger>) => void; meta: ScMeta; sc: Scenario }) {
  const qc = useQueryClient();
  const token = useMutation({
    mutationFn: () => api<Scenario>(`/api/scenarios/${sc.id}/token`, { method: "POST" }),
    onSuccess: (d) => { qc.setQueryData(["scenario", sc.id], (old: Scenario | undefined) => old && { ...old, webhook_url: d.webhook_url }); toast.success("Адрес обновлён — старый больше не работает"); },
    onError: err,
  });
  const defaults: Record<string, ScTrigger> = {
    schedule: { type: "schedule", times: ["09:00"], days: [] },
    interval: { type: "interval", hours: 24 },
    rss: { type: "rss", url: "", check_minutes: 30, max_per_check: 1 },
    webhook: { type: "webhook" },
    calendar: { type: "calendar", time: "10:00", days_before: 0, dates: meta.holidays },
    trends: { type: "trends", sources: [], kinds: [], regions: [], words: [], only_new: true, check_minutes: 60, max_per_check: 1 },
    manual: { type: "manual" },
  };
  const times: string[] = t.times ?? [];
  const days: number[] = t.days ?? [];
  const dates: { date: string; name: string }[] = t.dates ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {Object.entries(meta.triggers).map(([k, label]) => {
          const Icon = TRIGGER_ICON[k];
          return (
            <button key={k} type="button" className={clsx("chip gap-1.5", t.type === k && "chip-on")}
                    onClick={() => t.type !== k && set({ ...defaults[k], timezone: t.timezone })}>
              {Icon && <Icon size={14} />} {label}
            </button>
          );
        })}
      </div>

      {t.type === "schedule" && (
        <>
          <Field label="Время">
            <div className="flex flex-wrap items-center gap-2">
              {times.map((tm, i) => (
                <span key={i} className="flex items-center gap-1">
                  <input type="time" className="input w-36" value={tm}
                         onChange={(e) => set({ times: times.map((x, j) => (j === i ? e.target.value : x)) })} />
                  {times.length > 1 && <button type="button" className="btn btn-quiet btn-icon" onClick={() => set({ times: times.filter((_, j) => j !== i) })}><X size={14} /></button>}
                </span>
              ))}
              {times.length < 12 && <button type="button" className="chip" onClick={() => set({ times: [...times, "18:00"] })}><Plus size={13} /> ещё время</button>}
            </div>
          </Field>
          <Field label="Дни недели" hint="Ничего не выбрано — каждый день">
            <div className="flex flex-wrap gap-2">
              {DAYS.map((d, i) => (
                <button key={d} type="button" className={clsx("chip", days.includes(i + 1) && "chip-on")}
                        onClick={() => set({ days: days.includes(i + 1) ? days.filter((x) => x !== i + 1) : [...days, i + 1].sort() })}>{d}</button>
              ))}
            </div>
          </Field>
        </>
      )}

      {t.type === "interval" && (
        <Field label="Каждые, часов">
          <input type="number" min={1} max={720} className="input w-32" value={t.hours ?? 24} onChange={(e) => set({ hours: Number(e.target.value) })} />
        </Field>
      )}

      {t.type === "rss" && (
        <>
          <Field label="Адрес RSS-ленты" hint="Лента сайта, блога, новостей, Telegram-канала через RSS-сервис или YouTube-канала">
            <input className="input" value={t.url ?? ""} placeholder="https://site.ru/rss" onChange={(e) => set({ url: e.target.value })} />
          </Field>
          <div className="flex flex-wrap gap-2 text-xs">
            <button type="button" className="chip" onClick={() => set({ url: "https://trends.google.com/trending/rss?geo=RU" })}>Google Trends: Россия</button>
            <button type="button" className="chip" onClick={() => set({ url: "https://trends.google.com/trending/rss?geo=US" })}>Google Trends: США</button>
            <button type="button" className="chip" onClick={() => set({ url: "https://www.youtube.com/feeds/videos.xml?channel_id=" })}>YouTube-канал (впишите ID)</button>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Проверять раз в, минут">
              <input type="number" min={10} className="input" value={t.check_minutes ?? 30} onChange={(e) => set({ check_minutes: Number(e.target.value) })} />
            </Field>
            <Field label="Роликов за одну проверку, не больше">
              <input type="number" min={1} max={5} className="input" value={t.max_per_check ?? 1} onChange={(e) => set({ max_per_check: Number(e.target.value) })} />
            </Field>
          </div>
          <p className="text-xs text-muted">Первая проверка только запоминает, что уже есть в ленте: ролики будут по новым записям.</p>
        </>
      )}

      {t.type === "webhook" && (
        sc.webhook_url && sc.trigger.type === "webhook" ? (
          <div className="space-y-3">
            <Field label="Адрес для вашего сайта или магазина" hint="Сайт отправляет сюда POST с JSON: title, link, text, image. Адрес секретный.">
              <div className="flex gap-2">
                <input className="input font-mono text-xs" readOnly value={sc.webhook_url} onFocus={(e) => e.target.select()} />
                <button type="button" className="btn btn-ghost" onClick={() => { navigator.clipboard.writeText(sc.webhook_url!); toast.success("Скопировано"); }}><Copy size={15} /></button>
                <button type="button" className="btn btn-ghost" title="Новый адрес" onClick={() => confirm("Сделать новый адрес? Старый перестанет работать.") && token.mutate()}><RefreshCw size={15} /></button>
              </div>
            </Field>
            <pre className="overflow-x-auto rounded-xl border border-line bg-surface-2/50 p-3 text-xs text-muted">{`curl -X POST '${sc.webhook_url}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"title": "Новый товар", "link": "https://shop.ru/item/1"}'`}</pre>
          </div>
        ) : <p className="text-sm text-muted">Сохраните сценарий — здесь появится адрес вебхука.</p>
      )}

      {t.type === "calendar" && (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Во сколько">
              <input type="time" className="input" value={t.time ?? "10:00"} onChange={(e) => set({ time: e.target.value })} />
            </Field>
            <Field label="За сколько дней до праздника">
              <input type="number" min={0} max={30} className="input" value={t.days_before ?? 0} onChange={(e) => set({ days_before: Number(e.target.value) })} />
            </Field>
          </div>
          <Field label="Праздники">
            <div className="space-y-2">
              {dates.map((d, i) => (
                <div key={i} className="flex gap-2">
                  <input className="input w-24 font-mono" value={d.date} placeholder="ММ-ДД"
                         onChange={(e) => set({ dates: dates.map((x, j) => (j === i ? { ...x, date: e.target.value } : x)) })} />
                  <input className="input flex-1" value={d.name}
                         onChange={(e) => set({ dates: dates.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} />
                  <button type="button" className="btn btn-quiet btn-icon" onClick={() => set({ dates: dates.filter((_, j) => j !== i) })}><X size={14} /></button>
                </div>
              ))}
              <div className="flex gap-2">
                <button type="button" className="chip" onClick={() => set({ dates: [...dates, { date: "", name: "" }] })}><Plus size={13} /> свой праздник</button>
                <button type="button" className="chip" onClick={() => set({ dates: meta.holidays })}>Вернуть стандартные</button>
              </div>
            </div>
          </Field>
        </>
      )}

      {t.type === "trends" && <TrendTriggerForm t={t} set={set} meta={meta} />}

      {t.type === "manual" && <p className="text-sm text-muted">Сценарий запускается только кнопкой «Запустить».</p>}

      {["schedule", "calendar"].includes(t.type) && (
        <Field label="Часовой пояс">
          <input className="input w-60" value={t.timezone ?? meta.timezone} onChange={(e) => set({ timezone: e.target.value })} />
        </Field>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ шаги

export type Models = { all?: ModelSummary[]; link?: ModelSummary[]; ugc?: { video: ModelSummary[]; image: ModelSummary[] } };

export function StepForm({ step, set, meta, models }: { step: ScStep; set: (c: Cfg) => void; meta: ScMeta; models: Models }) {
  const c = step.config;
  const up = (p: Cfg) => set({ ...c, ...p });
  const video = models.all?.filter((m) => m.category === "video");
  switch (step.type) {
    case "idea":
      return (
        <div className="space-y-4">
          <Field label="О чём ваш канал" hint="Тематика, аудитория, тон. ИИ держится этого в каждой идее.">
            <textarea className="input" rows={2} value={c.brief ?? ""} onChange={(e) => up({ brief: e.target.value })}
                      placeholder="например: уютный канал про котов, лёгкий юмор, аудитория 18–35" />
          </Field>
          <Field label="Рубрики (по одной в строке)" hint="Пусто — ИИ выбирает тему сам">
            <ListInput value={c.topics ?? []} onChange={(v) => up({ topics: v })} placeholder={"лайфхаки\nдо и после\nфакты"} />
          </Field>
          <Toggle on={c.rotate ?? true} onChange={(v) => up({ rotate: v })} label="Рубрики по очереди" hint="Выключено — случайная рубрика" />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Визуальный стиль">
              <input className="input" value={c.style ?? ""} onChange={(e) => up({ style: e.target.value })} placeholder="кинематографично, тёплый свет" />
            </Field>
            <Field label="Язык подписи">
              <input className="input" value={c.language ?? "русский"} onChange={(e) => up({ language: e.target.value })} />
            </Field>
          </div>
          <Field label="Дополнительно">
            <textarea className="input" rows={2} value={c.extra ?? ""} onChange={(e) => up({ extra: e.target.value })} />
          </Field>
          <Toggle on={!!c.use_trends} onChange={(v) => up({ use_trends: v })} label="Идеи из трендов"
                  hint="ИИ видит свежие тренды Google, YouTube и TikTok и обыгрывает подходящий каналу" />
          {c.use_trends && (
            <div className="space-y-4 rounded-xl border border-line p-4">
              <Field label="Источники" hint="Ничего не выбрано — все собранные">
                <MultiChips value={c.trend_sources ?? []} options={meta.trend_sources} onChange={(v) => up({ trend_sources: v })} />
              </Field>
              <Field label="Что показывать ИИ">
                <MultiChips value={c.trend_kinds ?? []} options={meta.trend_kinds} onChange={(v) => up({ trend_kinds: v })} />
              </Field>
              <Field label="Сколько трендов показать ИИ">
                <Chips value={Number(c.trend_count ?? 15)} onChange={(v) => up({ trend_count: v })} options={[[5, "5"], [15, "15"], [30, "30"]]} />
              </Field>
            </div>
          )}
        </div>
      );
    case "condition":
      return (
        <div className="space-y-4">
          <Chips value={c.kind ?? "contains"} onChange={(v) => up({ kind: v })} options={[
            ["contains", "Есть слова"], ["not_contains", "Нет стоп-слов"], ["ai", "Решает ИИ"], ["weekday", "День недели"], ["budget", "Хватает бюджета"]]} />
          {(c.kind === "contains" || c.kind === "not_contains" || !c.kind) && (
            <Field label="Слова (по одному в строке)" hint="Ищутся в заголовке и тексте записи">
              <ListInput key={c.kind} value={c.words ?? []} onChange={(v) => up({ words: v })} />
            </Field>
          )}
          {c.kind === "ai" && (
            <Field label="Вопрос к ИИ" hint="ИИ отвечает «да» или «нет» по заголовку и тексту записи">
              <input className="input" value={c.question ?? ""} onChange={(e) => up({ question: e.target.value })} />
            </Field>
          )}
          {c.kind === "weekday" && (
            <div className="flex flex-wrap gap-2">
              {DAYS.map((d, i) => {
                const days: number[] = c.days ?? [];
                return <button key={d} type="button" className={clsx("chip", days.includes(i + 1) && "chip-on")}
                               onClick={() => up({ days: days.includes(i + 1) ? days.filter((x) => x !== i + 1) : [...days, i + 1] })}>{d}</button>;
              })}
            </div>
          )}
          {c.kind === "budget" && (
            <Field label="В дневном бюджете осталось хотя бы, $">
              <input type="number" min={0} step={0.5} className="input w-32" value={c.min_usd ?? 1} onChange={(e) => up({ min_usd: Number(e.target.value) })} />
            </Field>
          )}
        </div>
      );
    case "generate":
      return (
        <div className="space-y-4">
          {meta.presets.length > 0 && (
            <Field label="Пресет" hint="Модель и все её настройки из сохранённого пресета">
              <select className="input" value={c.preset_id ?? ""} onChange={(e) => up({ preset_id: e.target.value ? Number(e.target.value) : null })}>
                <option value="">Без пресета — выбрать модель</option>
                {meta.presets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </Field>
          )}
          {!c.preset_id && (
            <Field label="Модель Higgsfield">
              <ModelSelect value={c.endpoint_id ?? ""} models={video} onChange={(v) => up({ endpoint_id: v })} />
            </Field>
          )}
          <Field label="Промпт" hint="{{idea.prompt}} — промпт от шага «Идея»">
            <textarea className="input" rows={2} value={c.prompt ?? ""} onChange={(e) => up({ prompt: e.target.value })} />
          </Field>
          <Field label="Вариантов">
            <Chips value={Number(c.variants ?? 1)} onChange={(v) => up({ variants: v })} options={[[1, "1"], [2, "2"], [3, "3"], [4, "4"]]} />
          </Field>
        </div>
      );
    case "link_video":
      return (
        <div className="space-y-4">
          <Field label="Ссылка" hint="{{trigger.link}} — ссылка из RSS или вебхука">
            <input className="input" value={c.url ?? ""} onChange={(e) => up({ url: e.target.value })} />
          </Field>
          <Field label="Стиль">
            <Chips value={c.style ?? "review"} onChange={(v) => up({ style: v })} options={[["review", "Обзор"], ["ad", "Реклама"], ["news", "Новость"]]} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Длина">
              <Chips value={Number(c.seconds ?? 30)} onChange={(v) => up({ seconds: v })} options={[[15, "15 с"], [30, "30 с"], [45, "45 с"], [60, "60 с"]]} />
            </Field>
            <Field label="Видеомодель (оживляет картинки)">
              <ModelSelect value={c.endpoint_id ?? ""} models={models.link} onChange={(v) => up({ endpoint_id: v })} />
            </Field>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Toggle on={c.voice ?? true} onChange={(v) => up({ voice: v })} label="Озвучка" />
            <Toggle on={c.subtitles ?? true} onChange={(v) => up({ subtitles: v })} label="Субтитры" />
          </div>
          {(c.voice ?? true) && (
            <Field label="Голос">
              <select className="input w-48" value={c.voice_name ?? "nova"} onChange={(e) => up({ voice_name: e.target.value })}>
                {meta.voices.map((v) => <option key={v}>{v}</option>)}
              </select>
            </Field>
          )}
          <Field label="Пожелания к сценарию">
            <input className="input" value={c.instructions ?? ""} onChange={(e) => up({ instructions: e.target.value })} />
          </Field>
        </div>
      );
    case "ugc":
      return (
        <div className="space-y-4">
          <Field label="Ссылка на товар"><input className="input" value={c.url ?? ""} onChange={(e) => up({ url: e.target.value })} /></Field>
          <Field label="Тон">
            <Chips value={c.tone ?? "honest"} onChange={(v) => up({ tone: v })} options={[["honest", "Честный отзыв"], ["excited", "Восторг"], ["unboxing", "Распаковка"], ["problem", "Проблема → решение"]]} />
          </Field>
          <Field label="Длина">
            <Chips value={Number(c.seconds ?? 15)} onChange={(v) => up({ seconds: v })} options={[[10, "10 с"], [15, "15 с"], [30, "30 с"]]} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Герой (описание)"><input className="input" value={c.actor_notes ?? ""} onChange={(e) => up({ actor_notes: e.target.value })} placeholder="или оставьте ИИ" /></Field>
            <Field label="Модель, которая рисует героя"><ModelSelect value={c.image_endpoint_id ?? ""} models={models.ugc?.image} onChange={(v) => up({ image_endpoint_id: v })} /></Field>
          </div>
          <Field label="Видеомодель"><ModelSelect value={c.endpoint_id ?? ""} models={models.ugc?.video} onChange={(v) => up({ endpoint_id: v })} /></Field>
          <Toggle on={c.subtitles ?? true} onChange={(v) => up({ subtitles: v })} label="Субтитры" />
        </div>
      );
    case "clips":
      return (
        <div className="space-y-4">
          <Field label="Ссылка на видео" hint="{{trigger.link}} — новое видео из ленты YouTube"><input className="input" value={c.url ?? ""} onChange={(e) => up({ url: e.target.value })} /></Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Роликов"><input type="number" min={1} max={10} className="input" value={c.count ?? 3} onChange={(e) => up({ count: Number(e.target.value) })} /></Field>
            <Field label="От, секунд"><input type="number" min={5} className="input" value={c.min_seconds ?? 15} onChange={(e) => up({ min_seconds: Number(e.target.value) })} /></Field>
            <Field label="До, секунд"><input type="number" max={180} className="input" value={c.max_seconds ?? 60} onChange={(e) => up({ max_seconds: Number(e.target.value) })} /></Field>
          </div>
          <Field label="Кадр 9:16">
            <Chips value={c.layout ?? "crop"} onChange={(v) => up({ layout: v })} options={[["crop", "Обрезать по центру"], ["blur", "Размытый фон"], ["original", "Как есть"]]} />
          </Field>
          <Toggle on={c.subtitles ?? true} onChange={(v) => up({ subtitles: v })} label="Субтитры" />
        </div>
      );
    case "publish": {
      const platforms: string[] = c.platforms ?? [];
      return (
        <div className="space-y-4">
          <Toggle on={c.approval ?? true} onChange={(v) => up({ approval: v })} label="Спросить меня в Telegram перед публикацией"
                  hint={meta.keys.telegram ? "Кнопки: опубликовать, переделать, отложить, отклонить" : "Бот Telegram ещё не подключён в админке"} />
          <Field label="Когда публиковать">
            <Chips value={c.when ?? "slot"} onChange={(v) => up({ when: v })} options={[["now", "Сразу"], ["slot", "В ближайший слот из настроек"]]} />
          </Field>
          <Field label="Соцсети" hint="Ничего не выбрано — как в настройках публикации">
            <div className="flex flex-wrap gap-2">
              {Object.entries(meta.platforms).map(([k, label]) => (
                <button key={k} type="button" className={clsx("chip", platforms.includes(k) && "chip-on")}
                        onClick={() => up({ platforms: platforms.includes(k) ? platforms.filter((x) => x !== k) : [...platforms, k] })}>{label}</button>
              ))}
            </div>
          </Field>
          <Toggle on={c.use_idea_text ?? true} onChange={(v) => up({ use_idea_text: v })} label="Подпись из идеи"
                  hint="Выключено — ИИ напишет подпись по настройкам публикации" />
        </div>
      );
    }
    case "notify":
      return (
        <Field label="Текст сообщения" hint="Можно с переменными, например {{idea.title}}">
          <textarea className="input" rows={2} value={c.text ?? ""} onChange={(e) => up({ text: e.target.value })} />
        </Field>
      );
    case "delay":
      return (
        <Field label="Пауза, минут">
          <input type="number" min={1} className="input w-32" value={c.minutes ?? 60} onChange={(e) => up({ minutes: Number(e.target.value) })} />
        </Field>
      );
    default:
      return null;
  }
}

