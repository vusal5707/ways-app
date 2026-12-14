/* Редактор сценария: триггер, шаги по порядку, лимиты, ручной запуск и журнал. Визуальный холст — следующий этап. */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowLeft, ArrowUp, Check, Copy, Gauge, Loader2, Play, Plus, RefreshCw, Save, Trash2, Workflow, X,
} from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { AnimatePresence, motion } from "motion/react";
import { api, usd, type ModelSummary, type ScMeta, type ScRun, type ScStep, type ScTrigger, type Scenario } from "../lib/api";
import { PageHeader, Section, SkeletonRows, Toggle, stagger } from "../components/ui";
import { err, RunDialog, RunRows, STEP_ICON, TRIGGER_ICON, useScMeta } from "./Scenarios";

const DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const VARS = [
  ["{{trigger.title}}", "заголовок новости, товара или праздника"],
  ["{{trigger.link}}", "ссылка из ленты или вебхука"],
  ["{{trigger.text}}", "текст записи"],
  ["{{idea.title}}", "название идеи от ИИ"],
  ["{{idea.prompt}}", "промпт идеи для видеомодели"],
  ["{{date}}", "сегодняшняя дата"],
];
const STEP_HINT: Record<string, string> = {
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
const STEP_DEFAULTS: Record<string, Record<string, unknown>> = {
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

type Draft = Pick<Scenario, "name" | "description" | "trigger" | "steps" | "limits">;
type Cfg = Record<string, any>;

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

function Chips<T extends string | number>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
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
function ListInput({ value, onChange, placeholder, rows = 3 }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string; rows?: number }) {
  const [text, setText] = useState(listText(value));
  return <textarea className="input" rows={rows} value={text} placeholder={placeholder}
                   onChange={(e) => { setText(e.target.value); onChange(textList(e.target.value)); }} />;
}

function ModelSelect({ value, models, onChange, empty = "Выберите модель" }: { value: string; models?: ModelSummary[]; onChange: (v: string) => void; empty?: string }) {
  return (
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{models ? (models.length ? empty : "Нет подходящих моделей — включите их в админке") : "Загрузка…"}</option>
      {models?.map((m) => <option key={m.endpoint_id} value={m.endpoint_id}>{m.family_name ? `${m.family_name} · ` : ""}{m.title}</option>)}
    </select>
  );
}

// ------------------------------------------------------------------ триггер

function TriggerForm({ t, set, meta, sc }: { t: ScTrigger; set: (p: Partial<ScTrigger>) => void; meta: ScMeta; sc: Scenario }) {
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

type Models = { all?: ModelSummary[]; link?: ModelSummary[]; ugc?: { video: ModelSummary[]; image: ModelSummary[] } };

function StepForm({ step, set, meta, models }: { step: ScStep; set: (c: Cfg) => void; meta: ScMeta; models: Models }) {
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

function StepCard({ step, index, total, meta, models, onChange, onMove, onRemove }: {
  step: ScStep; index: number; total: number; meta: ScMeta; models: Models;
  onChange: (s: ScStep) => void; onMove: (d: -1 | 1) => void; onRemove: () => void;
}) {
  const Icon = STEP_ICON[step.type] ?? Workflow;
  return (
    <motion.div layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.97 }}
                className="card p-5">
      <div className="mb-4 flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent-strong"><Icon size={17} /></span>
        <div className="min-w-0 flex-1">
          <div className="font-medium"><span className="text-muted">{index + 1}.</span> {meta.steps[step.type]}</div>
          <div className="text-xs text-muted">{STEP_HINT[step.type]}</div>
        </div>
        <div className="flex shrink-0 gap-1">
          <button type="button" className="btn btn-quiet btn-icon" disabled={index === 0} onClick={() => onMove(-1)} title="Выше"><ArrowUp size={15} /></button>
          <button type="button" className="btn btn-quiet btn-icon" disabled={index === total - 1} onClick={() => onMove(1)} title="Ниже"><ArrowDown size={15} /></button>
          <button type="button" className="btn btn-quiet btn-icon text-danger" onClick={onRemove} title="Удалить шаг"><Trash2 size={15} /></button>
        </div>
      </div>
      <StepForm step={step} meta={meta} models={models} set={(config) => onChange({ ...step, config })} />
    </motion.div>
  );
}

function AddStep({ meta, onAdd }: { meta: ScMeta; onAdd: (type: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-col items-center gap-3">
      <button type="button" className="btn btn-ghost" onClick={() => setOpen(!open)}><Plus size={16} /> Добавить шаг</button>
      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}
                      className="grid w-full gap-2 sm:grid-cols-3">
            {Object.entries(meta.steps).map(([k, label]) => {
              const Icon = STEP_ICON[k] ?? Workflow;
              return (
                <button key={k} type="button" className="card card-hover flex items-center gap-3 p-3 text-left text-sm"
                        onClick={() => { onAdd(k); setOpen(false); }}>
                  <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-accent/12 text-accent-strong"><Icon size={15} /></span>
                  {label}
                </button>
              );
            })}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function ManualRun({ sc, dirty, onStarted }: { sc: Scenario; dirty: boolean; onStarted: (id: string) => void }) {
  const qc = useQueryClient();
  const [link, setLink] = useState("");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const run = useMutation({
    mutationFn: () => api<ScRun>(`/api/scenarios/${sc.id}/run`, { method: "POST", json: { link: link.trim(), title: title.trim(), text: text.trim() } }),
    onSuccess: (r) => {
      toast.success("Запуск начался");
      qc.invalidateQueries({ queryKey: ["scenario", sc.id] });
      onStarted(r.id);
    },
    onError: err,
  });
  const wantsLink = ["rss", "webhook"].includes(sc.trigger.type) || sc.steps.some((s) => ["link_video", "ugc", "clips"].includes(s.type));
  return (
    <div id="run" className="space-y-3">
      <p className="text-sm text-muted">Запуск сейчас, вне расписания и дневного лимита. Данные ниже заменяют то, что обычно приходит от триггера.</p>
      {wantsLink && <input className="input" placeholder="Ссылка (товар, статья, видео)" value={link} onChange={(e) => setLink(e.target.value)} />}
      <div className="grid gap-3 sm:grid-cols-2">
        <input className="input" placeholder="Заголовок или тема (необязательно)" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input className="input" placeholder="Текст или описание (необязательно)" value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      <button className="btn btn-primary" disabled={run.isPending || dirty || !sc.steps.length} onClick={() => run.mutate()}
              title={dirty ? "Сначала сохраните изменения" : ""}>
        {run.isPending ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />} Запустить сейчас
      </button>
      {dirty && <span className="ml-3 text-xs text-warn">Сначала сохраните изменения</span>}
    </div>
  );
}

export default function ScenarioEdit() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const meta = useScMeta();
  const sc = useQuery({
    queryKey: ["scenario", id], queryFn: () => api<Scenario>(`/api/scenarios/${id}`),
    refetchInterval: (q) => (q.state.data?.recent_runs?.some((r) => ["queued", "running", "waiting"].includes(r.status)) ? 5000 : 30_000),
  });
  const all = useQuery({ queryKey: ["models"], queryFn: () => api<ModelSummary[]>("/api/models"), staleTime: 60_000 });
  const link = useQuery({ queryKey: ["link-video-models"], queryFn: () => api<ModelSummary[]>("/api/link-video/models"), staleTime: 60_000 });
  const ugc = useQuery({ queryKey: ["ugc-models"], queryFn: () => api<{ video: ModelSummary[]; image: ModelSummary[] }>("/api/ugc/models"), staleTime: 60_000 });
  const models: Models = { all: all.data, link: link.data, ugc: ugc.data };

  const [draft, setDraft] = useState<Draft | null>(null);
  const [openRun, setOpenRun] = useState<string | null>(null);
  const loaded = sc.data;
  useEffect(() => {
    if (loaded && !draft) setDraft({ name: loaded.name, description: loaded.description, trigger: loaded.trigger, steps: loaded.steps, limits: loaded.limits });
  }, [loaded, draft]);
  useEffect(() => {
    if (location.hash === "#run" && draft) setTimeout(() => document.getElementById("run")?.scrollIntoView({ behavior: "smooth" }), 300);
  }, [location.hash, draft]);

  const dirty = useMemo(() => !!loaded && !!draft && JSON.stringify({ name: loaded.name, description: loaded.description, trigger: loaded.trigger, steps: loaded.steps, limits: loaded.limits })
    !== JSON.stringify(draft), [loaded, draft]);

  const save = useMutation({
    mutationFn: (extra: Partial<Scenario> = {}) => api<Scenario>(`/api/scenarios/${id}`, { method: "PATCH", json: { ...draft, ...extra } }),
    onSuccess: (d) => {
      qc.setQueryData(["scenario", id], (old: Scenario | undefined) => ({ ...old, ...d }));
      setDraft({ name: d.name, description: d.description, trigger: d.trigger, steps: d.steps, limits: d.limits });
      qc.invalidateQueries({ queryKey: ["scenarios"] });
      toast.success(d.enabled ? "Сохранено, сценарий включён" : "Сохранено");
    },
    onError: err,
  });

  if (sc.isError) return <div className="mx-auto max-w-3xl"><PageHeader title="Сценарий не найден" /><Link className="btn btn-ghost" to="/scenarios"><ArrowLeft size={16} /> К сценариям</Link></div>;
  if (!loaded || !draft || !meta.data) return <div className="mx-auto max-w-4xl"><SkeletonRows count={5} /></div>;
  const m = meta.data;
  const set = (p: Partial<Draft>) => setDraft({ ...draft, ...p });
  const setSteps = (steps: ScStep[]) => set({ steps });
  const hasLlmStep = draft.steps.some((s) => s.type === "idea" || (s.type === "condition" && s.config.kind === "ai"));

  return (
    <div className="mx-auto max-w-4xl space-y-5 pb-20">
      <div>
        <button className="mb-3 inline-flex items-center gap-1.5 text-sm text-muted hover:text-main" onClick={() => navigate("/scenarios")}>
          <ArrowLeft size={15} /> Сценарии
        </button>
        <div className="flex flex-wrap items-center gap-3">
          <input className="min-w-0 flex-1 bg-transparent text-2xl font-semibold tracking-tight outline-none" value={draft.name}
                 onChange={(e) => set({ name: e.target.value })} />
          <span className={clsx("inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs",
            loaded.enabled ? "border-ok/40 text-ok" : "border-line text-muted")}>
            <span className={clsx("dot", loaded.enabled ? "bg-ok dot-live" : "bg-zinc-500")} />{loaded.enabled ? "Включён" : "Выключен"}
          </span>
        </div>
        <input className="mt-1 w-full bg-transparent text-sm text-muted outline-none" value={draft.description} placeholder="Описание"
               onChange={(e) => set({ description: e.target.value })} />
      </div>

      {hasLlmStep && !m.llm_ready && (
        <div className="rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
          Для идей и ИИ-условий нужен ключ Claude, GPT или Gemini — добавьте его в админке, раздел «Ключи».
        </div>
      )}

      <Section icon={TRIGGER_ICON[draft.trigger.type] ?? Play} title="Когда запускать" i={0}
               aside={loaded.enabled && loaded.next_run_at ? `Следующий запуск: ${new Date(loaded.next_run_at).toLocaleString("ru")}` : undefined}>
        <TriggerForm t={draft.trigger} sc={loaded} meta={m} set={(p) => set({ trigger: { ...draft.trigger, ...p } })} />
      </Section>

      <div className="space-y-3">
        <div className="flex items-center justify-between px-1">
          <div className="font-medium">Шаги</div>
          <details className="text-xs text-muted">
            <summary className="cursor-pointer select-none">Переменные</summary>
            <div className="card absolute right-4 z-10 mt-2 max-w-sm space-y-1 p-3 md:right-auto">
              {VARS.map(([v, d]) => <div key={v}><code className="text-accent-strong">{v}</code> — {d}</div>)}
            </div>
          </details>
        </div>
        <AnimatePresence initial={false}>
          {draft.steps.map((s, i) => (
            <div key={s.id} className="relative">
              {i > 0 && <div className="mx-auto -mt-1 mb-2 h-4 w-px bg-gradient-to-b from-accent/0 to-accent/60" />}
              <StepCard step={s} index={i} total={draft.steps.length} meta={m} models={models}
                        onChange={(n) => setSteps(draft.steps.map((x) => (x.id === s.id ? n : x)))}
                        onRemove={() => setSteps(draft.steps.filter((x) => x.id !== s.id))}
                        onMove={(d) => {
                          const next = [...draft.steps];
                          [next[i], next[i + d]] = [next[i + d], next[i]];
                          setSteps(next);
                        }} />
            </div>
          ))}
        </AnimatePresence>
        {draft.steps.length === 0 && <div className="card p-6 text-center text-sm text-muted">Добавьте первый шаг</div>}
        {draft.steps.length < 20 && (
          <AddStep meta={m} onAdd={(type) => setSteps([...draft.steps, { id: Math.random().toString(36).slice(2, 10), type, config: { ...STEP_DEFAULTS[type] } }])} />
        )}
      </div>

      <Section icon={Gauge} title="Лимиты" i={1} aside="Защита от лишних трат, если лента или сайт вдруг пришлют много записей.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Запусков в день, не больше">
            <input type="number" min={1} max={50} className="input" value={draft.limits.max_runs_per_day}
                   onChange={(e) => set({ limits: { ...draft.limits, max_runs_per_day: Number(e.target.value) } })} />
          </Field>
          <Field label="Расход на один запуск, не больше, $" hint="0 — без лимита (общий бюджет из админки действует всегда)">
            <input type="number" min={0} step={0.5} className="input" value={draft.limits.max_cost_per_run}
                   onChange={(e) => set({ limits: { ...draft.limits, max_cost_per_run: Number(e.target.value) } })} />
          </Field>
        </div>
      </Section>

      <Section icon={Play} title="Запустить вручную" i={2}>
        <ManualRun sc={loaded} dirty={dirty} onStarted={setOpenRun} />
      </Section>

      <section className="card reveal p-5" style={stagger(3)}>
        <div className="mb-3 flex items-center justify-between">
          <div className="font-medium">Журнал запусков</div>
          {loaded.recent_ideas.length > 0 && <span className="text-xs text-muted" title={loaded.recent_ideas.join("\n")}>идей в памяти: {loaded.recent_ideas.length}</span>}
        </div>
        <RunRows runs={loaded.recent_runs ?? []} onOpen={setOpenRun} />
        {(loaded.recent_runs ?? []).some((r) => r.cost > 0) && (
          <div className="mt-3 text-xs text-muted">Расход последних запусков: {usd((loaded.recent_runs ?? []).reduce((a, r) => a + r.cost, 0))}</div>
        )}
      </section>

      {/* панель сохранения: через портал, иначе анимация страницы «запирает» fixed внутри себя */}
      {createPortal(<div className="glass fixed inset-x-0 bottom-16 z-20 border-t border-line px-4 py-3 md:bottom-0 md:left-[68px] xl:left-60">
        <div className="mx-auto flex max-w-4xl items-center gap-3">
          <span className={clsx("flex-1 text-xs sm:text-sm", dirty ? "text-warn" : "text-muted")}>{dirty ? "Не сохранено" : <span className="hidden sm:inline">Все изменения сохранены</span>}</span>
          {dirty && <button className="btn btn-quiet hidden sm:inline-flex" onClick={() => setDraft(null)}>Отменить</button>}
          <button className="btn btn-ghost" disabled={save.isPending || !dirty} onClick={() => save.mutate({})}>
            <Save size={15} /> <span className="hidden sm:inline">Сохранить</span>
          </button>
          <button className={clsx("btn", loaded.enabled ? "btn-ghost" : "btn-primary")} disabled={save.isPending}
                  onClick={() => save.mutate({ enabled: !loaded.enabled })}>
            {save.isPending ? <Loader2 size={15} className="animate-spin" /> : loaded.enabled ? <X size={15} /> : <Check size={15} />}
            {loaded.enabled ? "Выключить" : dirty ? <><span className="hidden sm:inline">Сохранить и включить</span><span className="sm:hidden">Включить</span></> : "Включить"}
          </button>
        </div>
      </div>, document.body)}

      <RunDialog runId={openRun} onClose={() => setOpenRun(null)} />
    </div>
  );
}
