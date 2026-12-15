import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Bot, Share2, CalendarDays, CheckCircle2, CircleDollarSign, Cpu, Download, HardDrive, KeyRound, Layers, Loader2, RefreshCw, Timer, Trash2, Wallet, XCircle } from "lucide-react";
import { motion } from "motion/react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type BudgetSummary, type KeyInfo, type ModelSummary, type StopState, type UpProfiles } from "../lib/api";
import { StopButton } from "../components/Layout";
import { PageHeader, Progress, SkeletonRows, StatTile, stagger } from "../components/ui";

const TABS = [
  { to: "system", label: "Состояние", icon: Activity },
  { to: "keys", label: "Ключи", icon: KeyRound },
  { to: "ai", label: "Модели ИИ", icon: Bot },
  { to: "budget", label: "Бюджет", icon: Wallet },
  { to: "catalog", label: "Каталог Higgsfield", icon: Layers },
  { to: "social", label: "Соцсети", icon: Share2 },
  { to: "update", label: "Обновление", icon: Download },
];

const err = (e: unknown) => toast.error((e as Error).message);
const fmtBytes = (n: number) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} ГБ` : `${(n / 1e6).toFixed(0)} МБ`);

function StatusDot({ ok }: { ok: boolean | null }) {
  return <span className={clsx("dot", ok === null ? "bg-zinc-500" : ok ? "bg-ok dot-live" : "bg-danger")}
               style={ok ? { boxShadow: "0 0 10px rgba(16,185,129,.7)" } : ok === false ? { boxShadow: "0 0 10px rgba(244,63,94,.6)" } : undefined} />;
}

const Loading = () => <SkeletonRows count={4} />;

// ------------------------------------------------------------------ состояние
function System() {
  const sys = useQuery({
    queryKey: ["system"], refetchInterval: 10_000,
    queryFn: () => api<{ stop: StopState; worker: { alive: boolean; at: string | null }; keys: KeyInfo[];
                         storage: { total: number; free: number; used_by_media: number } }>("/api/admin/system"),
  });
  const s = sys.data;
  if (!s) return <Loading />;
  const freePct = s.storage.total ? (s.storage.free / s.storage.total) * 100 : 0;
  return (
    <div className="space-y-4">
      <div className={clsx("card reveal flex flex-wrap items-center gap-4 p-5", s.stop.stop_all && "border-danger/40 bg-danger/5")}>
        <span className={clsx("grid h-10 w-10 place-items-center rounded-xl", s.stop.stop_all ? "bg-danger/15 text-danger" : "bg-ok/12 text-ok")}>
          <Activity size={18} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="font-medium">{s.stop.stop_all ? "Всё остановлено" : "Сервис работает"}</div>
          <div className="text-sm text-muted">
            {s.stop.stop_all ? `Остановил ${s.stop.stopped_by} ${s.stop.stopped_at ? new Date(s.stop.stopped_at).toLocaleString("ru") : ""}. Уже идущие генерации доделываются, новые не запускаются.`
              : "«Стоп всё» мгновенно прекращает запуск новых генераций."}
          </div>
        </div>
        <StopButton stop={s.stop} />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="card reveal p-4" style={stagger(1)}>
          <div className="flex items-center gap-2 text-sm font-medium"><Cpu size={15} className="text-muted" /> Обработчик генераций <span className="flex-1" /><StatusDot ok={s.worker.alive} /></div>
          <div className="mt-2 text-sm text-muted">{s.worker.alive ? "работает" : "не отвечает — проверьте контейнер worker"}</div>
        </div>
        <div className="card reveal p-4" style={stagger(2)}>
          <div className="flex items-center gap-2 text-sm font-medium"><HardDrive size={15} className="text-muted" /> Диск сервера <span className="flex-1" /><StatusDot ok={freePct > 10} /></div>
          <div className="mt-2 text-sm text-muted">
            свободно {fmtBytes(s.storage.free)} из {fmtBytes(s.storage.total)} · видео {fmtBytes(s.storage.used_by_media)}
          </div>
          <Progress className="mt-3" value={100 - freePct} tone={freePct <= 10 ? "danger" : undefined} />
        </div>
      </div>
      {/* ключи одним списком: на телефоне девять отдельных плиток были бесконечной лентой */}
      <div className="card reveal overflow-hidden" style={stagger(3)}>
        <div className="flex items-center gap-2 px-4 pb-2 pt-4 text-sm font-medium">
          <KeyRound size={15} className="text-muted" /> Ключи сервисов
          <span className="text-xs font-normal text-muted">заданы {s.keys.filter((k) => k.set).length} из {s.keys.length}</span>
          <span className="flex-1" />
          <NavLink to="/admin/keys" className="text-xs text-muted hover:text-main">Настроить →</NavLink>
        </div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3">
          {s.keys.map((k) => (
            <NavLink key={k.service} to="/admin/keys"
                     className="flex items-center gap-3 border-t border-line px-4 py-3 text-sm transition hover:bg-surface-2">
              <StatusDot ok={k.set ? k.check_ok : null} />
              <span className="min-w-0 flex-1 truncate">{k.name}</span>
              <span className={clsx("max-w-[45%] shrink-0 truncate text-xs", k.set && k.check_ok === false ? "text-danger" : "text-muted")}
                    title={k.check_message}>
                {!k.set ? "не задан" : k.check_ok === false ? "ошибка" : k.check_ok ? "работает" : "не проверен"}
              </span>
            </NavLink>
          ))}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ ключи
const KEY_HELP: Record<string, string> = {
  higgsfield: "Ключ из console.higgsfield.ai в виде KEY_ID:KEY_SECRET",
  anthropic: "Ключ API из platform.claude.com (sk-ant-…)",
  openai: "Ключ API из platform.openai.com (sk-…)",
  gemini: "Ключ из aistudio.google.com",
  youtube_cookies: "Содержимое cookies.txt (расширение «Get cookies.txt LOCALLY», вход в YouTube с запасного аккаунта)",
  download_proxy: "http://логин:пароль@адрес:порт — домашний (residential) прокси",
  uploadpost: "API-ключ из app.upload-post.com → API Keys",
  telegram: "Токен бота от @BotFather (123456:ABC…)",
};

function Keys() {
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ["keys"], queryFn: () => api<KeyInfo[]>("/api/admin/keys") });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const done = (r: { keys: KeyInfo[]; ok: boolean; message: string }) => {
    qc.setQueryData(["keys"], r.keys);
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    (r.ok ? toast.success : toast.error)(r.message);
  };
  const save = useMutation({
    mutationFn: ({ service, value }: { service: string; value: string }) =>
      api<{ keys: KeyInfo[]; ok: boolean; message: string }>(`/api/admin/keys/${service}`, { method: "PUT", json: { value } }),
    onSuccess: (r, v) => { setDraft({ ...draft, [v.service]: "" }); done(r); },
    onError: err,
  });
  const check = useMutation({
    mutationFn: (service: string) => api<{ keys: KeyInfo[]; ok: boolean; message: string }>(`/api/admin/keys/${service}/check`, { method: "POST" }),
    onSuccess: done, onError: err,
  });
  const remove = useMutation({
    mutationFn: (service: string) => api<KeyInfo[]>(`/api/admin/keys/${service}`, { method: "DELETE" }),
    onSuccess: (r) => qc.setQueryData(["keys"], r), onError: err,
  });

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">Ключи хранятся в базе в зашифрованном виде и не показываются целиком. Никогда не отправляйте их в чат.</p>
      {!keys.data && <Loading />}
      {keys.data?.map((k, i) => (
        <div key={k.service} className="card reveal space-y-3 p-4" style={stagger(i)}>
          <div className="flex flex-wrap items-center gap-2">
            <StatusDot ok={k.set ? k.check_ok : false} />
            <div className="font-medium">{k.name}</div>
            {k.set && <code className="rounded bg-surface-2 px-2 py-0.5 text-xs">{k.hint}</code>}
            <div className="flex-1" />
            {k.set && (
              <>
                <button className="btn btn-ghost" disabled={check.isPending} onClick={() => check.mutate(k.service)}>
                  {check.isPending && check.variables === k.service ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />} Проверить
                </button>
                <button className="btn btn-ghost text-danger" onClick={() => confirm("Удалить ключ?") && remove.mutate(k.service)}>
                  <Trash2 size={14} />
                </button>
              </>
            )}
          </div>
          {k.check_message && <div className={clsx("text-xs", k.check_ok ? "text-emerald-500" : "text-danger")}>{k.check_message}</div>}
          <div className="flex gap-2">
            {k.service === "youtube_cookies" ? (
              <textarea className="input h-20 font-mono text-xs" autoComplete="off" spellCheck={false}
                        placeholder={k.set ? "Новые cookies, чтобы заменить" : KEY_HELP[k.service]}
                        value={draft[k.service] ?? ""} onChange={(e) => setDraft({ ...draft, [k.service]: e.target.value })} />
            ) : (
              <input className="input" type="password" autoComplete="off" placeholder={k.set ? "Новый ключ, чтобы заменить" : KEY_HELP[k.service]}
                     value={draft[k.service] ?? ""} onChange={(e) => setDraft({ ...draft, [k.service]: e.target.value })} />
            )}
            <button className="btn btn-primary" disabled={!draft[k.service]?.trim() || save.isPending}
                    onClick={() => save.mutate({ service: k.service, value: draft[k.service].trim() })}>Сохранить</button>
          </div>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ модели ИИ
type TaskConf = { provider: string; model: string; fallback_provider: string; fallback_model: string };
const PROVIDERS = [{ id: "anthropic", label: "Claude" }, { id: "openai", label: "GPT" }, { id: "gemini", label: "Gemini" }];

function ModelSelect({ provider, value, onChange }: { provider: string; value: string; onChange: (v: string) => void }) {
  const list = useQuery({
    queryKey: ["provider-models", provider], enabled: !!provider, retry: false, staleTime: 300_000,
    queryFn: () => api<string[]>(`/api/admin/llm/${provider}/models`),
  });
  return (
    <>
      <input className="input" list={`models-${provider}`} value={value} placeholder={list.isError ? "сначала добавьте ключ" : "модель"}
             onChange={(e) => onChange(e.target.value)} />
      <datalist id={`models-${provider}`}>{list.data?.map((m) => <option key={m} value={m} />)}</datalist>
    </>
  );
}

function Ai() {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: ["llm"], queryFn: () => api<{ tasks: Record<string, string>; settings: Record<string, TaskConf> }>("/api/admin/llm") });
  const [conf, setConf] = useState<Record<string, TaskConf>>({});
  useEffect(() => { if (data.data) setConf(data.data.settings); }, [data.data]);
  const save = useMutation({
    mutationFn: () => api("/api/admin/llm", { method: "PUT", json: conf }),
    onSuccess: () => { toast.success("Сохранено"); qc.invalidateQueries({ queryKey: ["llm"] }); },
    onError: err,
  });
  const [test, setTest] = useState<{ provider: string; model: string }>({ provider: "anthropic", model: "" });
  const runTest = useMutation({
    mutationFn: () => api<{ text: string }>("/api/admin/llm/test", { method: "POST", json: test }),
    onSuccess: (r) => toast.success(`Ответ: ${r.text.slice(0, 200)}`), onError: err,
  });
  if (!data.data) return <Loading />;
  const set = (task: string, patch: Partial<TaskConf>) => setConf({ ...conf, [task]: { ...conf[task], ...patch } });

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">Для каждой задачи выберите ИИ и запасной вариант — он сработает, если основной недоступен.</p>
      {Object.entries(data.data.tasks).map(([task, title]) => {
        const c = conf[task];
        if (!c) return null;
        return (
          <div key={task} className="card reveal space-y-3 p-4">
            <div className="font-medium">{title}</div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <span className="label">Основной</span>
                <div className="mb-2 flex gap-1.5">
                  {PROVIDERS.map((p) => (
                    <button key={p.id} className={clsx("chip", c.provider === p.id && "chip-on")} onClick={() => set(task, { provider: p.id })}>{p.label}</button>
                  ))}
                </div>
                <ModelSelect provider={c.provider} value={c.model} onChange={(model) => set(task, { model })} />
              </div>
              <div>
                <span className="label">Запасной</span>
                <div className="mb-2 flex gap-1.5">
                  <button className={clsx("chip", !c.fallback_provider && "chip-on")} onClick={() => set(task, { fallback_provider: "", fallback_model: "" })}>Нет</button>
                  {PROVIDERS.map((p) => (
                    <button key={p.id} className={clsx("chip", c.fallback_provider === p.id && "chip-on")} onClick={() => set(task, { fallback_provider: p.id })}>{p.label}</button>
                  ))}
                </div>
                {c.fallback_provider && <ModelSelect provider={c.fallback_provider} value={c.fallback_model} onChange={(m) => set(task, { fallback_model: m })} />}
              </div>
            </div>
          </div>
        );
      })}
      <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>Сохранить</button>

      <div className="card space-y-3 p-4">
        <div className="font-medium">Проверить модель</div>
        <div className="flex flex-wrap gap-2">
          {PROVIDERS.map((p) => (
            <button key={p.id} className={clsx("chip", test.provider === p.id && "chip-on")} onClick={() => setTest({ provider: p.id, model: "" })}>{p.label}</button>
          ))}
        </div>
        <div className="flex gap-2">
          <ModelSelect provider={test.provider} value={test.model} onChange={(model) => setTest({ ...test, model })} />
          <button className="btn btn-ghost" disabled={!test.model || runTest.isPending} onClick={() => runTest.mutate()}>
            {runTest.isPending ? <Loader2 size={14} className="animate-spin" /> : null} Отправить тест
          </button>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ бюджет
type Limits = { daily_usd: number | null; monthly_usd: number | null; per_generation_usd: number | null };

function Budget() {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: ["budget"], queryFn: () => api<{ limits: Limits; summary: BudgetSummary }>("/api/admin/budget") });
  const [limits, setLimits] = useState<Limits | null>(null);
  useEffect(() => { if (data.data) setLimits(data.data.limits); }, [data.data]);
  const save = useMutation({
    mutationFn: () => api("/api/admin/budget", { method: "PUT", json: limits }),
    onSuccess: () => { toast.success("Лимиты сохранены"); qc.invalidateQueries({ queryKey: ["budget"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); },
    onError: err,
  });
  if (!data.data || !limits) return <Loading />;
  const s = data.data.summary;
  const field = (key: keyof Limits, title: string, hint: string) => (
    <div>
      <span className="label">{title}</span>
      <div className="flex items-center gap-2">
        <span className="text-muted">$</span>
        <input className="input" type="number" min={0} step="0.5" value={limits[key] ?? ""} placeholder="без лимита"
               onChange={(e) => setLimits({ ...limits, [key]: e.target.value === "" ? null : Number(e.target.value) })} />
      </div>
      <div className="mt-1 text-xs text-muted">{hint}</div>
    </div>
  );
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <StatTile i={0} icon={CircleDollarSign} title="Сегодня" value={usd(s.today)} />
        <StatTile i={1} icon={CalendarDays} title="За месяц" value={usd(s.month)} />
        <StatTile i={2} icon={Timer} tone="warn" title="Зарезервировано (идут сейчас)" value={usd(s.reserved_today)} />
      </div>
      <div className="card reveal grid gap-4 p-4 sm:grid-cols-3" style={stagger(3)}>
        {field("daily_usd", "Лимит на день", "Новые генерации не запустятся, если превысят его")}
        {field("monthly_usd", "Лимит на месяц", "Считается с 1-го числа (UTC)")}
        {field("per_generation_usd", "Лимит на одну генерацию", "Защита от случайно дорогих настроек")}
      </div>
      <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>Сохранить</button>
      <ClipsLimits />
      <p className="text-xs text-muted">Цена считается по ставкам из раздела «Каталог Higgsfield». Если у модели ставка не задана, генерация считается бесплатной — задайте цены для моделей, которыми пользуетесь.</p>
    </div>
  );
}

type ClipsLimitsT = { max_minutes: number; max_gb: number };

function ClipsLimits() {
  const data = useQuery({ queryKey: ["clips-limits"], queryFn: () => api<ClipsLimitsT>("/api/admin/clips") });
  const [v, setV] = useState<ClipsLimitsT | null>(null);
  useEffect(() => { if (data.data) setV(data.data); }, [data.data]);
  const save = useMutation({
    mutationFn: () => api("/api/admin/clips", { method: "PUT", json: v }),
    onSuccess: () => toast.success("Лимиты нарезки сохранены"), onError: err,
  });
  if (!v) return null;
  return (
    <div className="card reveal space-y-3 p-4" style={stagger(4)}>
      <div className="text-sm font-medium">Нарезка длинных видео</div>
      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <span className="label">Самое длинное видео, мин</span>
          <input className="input" type="number" min={1} max={600} value={v.max_minutes}
                 onChange={(e) => setV({ ...v, max_minutes: Number(e.target.value) })} />
        </div>
        <div>
          <span className="label">Самый большой файл по ссылке, ГБ</span>
          <input className="input" type="number" min={0.1} max={50} step="0.5" value={v.max_gb}
                 onChange={(e) => setV({ ...v, max_gb: Number(e.target.value) })} />
        </div>
      </div>
      <div className="text-xs text-muted">Распознавание речи стоит около $0.36 за час видео (OpenAI) и тоже учитывается в бюджете.</div>
      <button className="btn btn-ghost" onClick={() => save.mutate()} disabled={save.isPending}>Сохранить</button>
    </div>
  );
}

// ------------------------------------------------------------------ каталог
function PriceInput({ m }: { m: ModelSummary }) {
  const qc = useQueryClient();
  const perSecond = m.category === "video";
  const initial = perSecond ? m.price_per_second : m.price_per_run;
  const [value, setValue] = useState(initial === null ? "" : String(initial));
  const save = useMutation({
    mutationFn: (raw: string) => api(`/api/admin/catalog/${m.endpoint_id}`, {
      method: "PATCH", json: raw === "" ? { clear_price: true } : perSecond ? { price_per_second: Number(raw) } : { price_per_run: Number(raw) },
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["catalog"] }); qc.invalidateQueries({ queryKey: ["models"] }); },
    onError: err,
  });
  return (
    <div className="flex items-center gap-1">
      <span className="text-xs text-muted">$</span>
      <input className="input !w-24 !py-1" type="number" min={0} step="0.001" value={value} placeholder="—"
             onChange={(e) => setValue(e.target.value)} onBlur={() => value !== (initial === null ? "" : String(initial)) && save.mutate(value)} />
      <span className="text-xs text-muted">{perSecond ? "/с" : "/шт"}</span>
    </div>
  );
}

function Catalog() {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: ["catalog"], queryFn: () => api<ModelSummary[]>("/api/admin/catalog") });
  const [q, setQ] = useState("");
  const sync = useMutation({
    mutationFn: () => api<{ added: number; updated: number; total: number }>("/api/admin/catalog/sync", { method: "POST" }),
    onSuccess: (r) => { toast.success(`Каталог обновлён: новых ${r.added}, обновлено ${r.updated}`); qc.invalidateQueries({ queryKey: ["catalog"] }); qc.invalidateQueries({ queryKey: ["models"] }); },
    onError: err,
  });
  const toggle = useMutation({
    mutationFn: (m: ModelSummary) => api(`/api/admin/catalog/${m.endpoint_id}`, { method: "PATCH", json: { enabled: !m.enabled } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["catalog"] }); qc.invalidateQueries({ queryKey: ["models"] }); },
  });
  const rows = (data.data ?? []).filter((m) => (m.title + m.endpoint_id).toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-primary" onClick={() => sync.mutate()} disabled={sync.isPending}>
          {sync.isPending ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} Обновить каталог
        </button>
        <span className="text-sm text-muted">Модели и параметры читаются из документации Higgsfield. Цены задаёте вы.</span>
        <div className="flex-1" />
        <input className="input !w-56" placeholder="Поиск" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card divide-y divide-[var(--border)] overflow-hidden">
        {rows.map((m) => (
          <div key={m.endpoint_id} className={clsx("flex flex-wrap items-center gap-3 px-4 py-3 transition-colors hover:bg-surface-2/60", !m.enabled && "opacity-50")}>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm">{m.title}</div>
              <div className="truncate text-xs text-muted">{m.endpoint_id} · {m.category === "video" ? "видео" : "картинки"}</div>
            </div>
            <PriceInput m={m} />
            <button className={clsx("chip", m.enabled && "chip-on")} onClick={() => toggle.mutate(m)}>{m.enabled ? "Вкл" : "Выкл"}</button>
          </div>
        ))}
        {!data.data && <div className="p-4"><Loading /></div>}
        {data.data && !rows.length && <div className="p-6 text-center text-sm text-muted">Пусто — нажмите «Обновить каталог»</div>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ обновление
type Change = { sha: string; message: string; date: string | null; author: string };
export type UpdateView = {
  online: boolean; configured: boolean; token: boolean; repo: string; branch: string; busy: boolean; pending: string | null;
  update_available: boolean; current_known: boolean; log: string;
  status: { state: string; step_label: string; message: string; started_at: string | null; updated_at: string | null };
  available: { ok: boolean; checked_at: string | null; current: string | null; latest: string | null; message: string; date: string | null;
               error: string; ahead: number | null; changes: Change[] };
};

const short = (sha: string | null) => (sha ? sha.slice(0, 7) : "—");
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
const plural = (n: number, one: string, few: string, many: string) =>
  n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? few : many;
const changesText = (n: number) => `${n} ${plural(n, "изменение", "изменения", "изменений")}`;

/** Итог проверки одной фразой — для всплывающего уведомления */
function announceCheck(v: UpdateView) {
  if (!v.available.ok) return toast.error("Проверить не удалось", { description: v.available.error || undefined });
  if (!v.update_available) return toast.success("У вас последняя версия", { description: `Проверено ${when(v.available.checked_at)}` });
  const n = v.available.ahead && v.available.ahead > 0 ? v.available.ahead : v.available.changes.length;
  return toast("Доступна новая версия", {
    description: v.current_known ? `${changesText(n)} — нажмите «Обновить»` : "Нажмите «Обновить», чтобы установить",
    icon: <Download size={16} className="text-accent-strong" />,
  });
}

function Update() {
  const qc = useQueryClient();
  // ждём ответа модуля после нажатия «Проверить» / «Обновить»: запоминаем, что было до нажатия
  const [waiting, setWaiting] = useState<{ action: "check" | "update"; checkedAt: string | null; since: number } | null>(null);
  const data = useQuery({
    queryKey: ["update"], queryFn: () => api<UpdateView>("/api/admin/update"),
    refetchInterval: (s) => (s.state.data?.busy || waiting ? 2000 : 15000),
  });
  const act = useMutation({
    mutationFn: (action: "check" | "update") => api<UpdateView>("/api/admin/update", { method: "POST", json: { action } }),
    onMutate: (action) => setWaiting({ action, checkedAt: data.data?.available.checked_at ?? null, since: Date.now() }),
    onSuccess: (r) => qc.setQueryData(["update"], r),
    onError: (e) => { setWaiting(null); err(e); },
  });
  const v = data.data;

  useEffect(() => {
    if (!waiting || !v || act.isPending) return;
    if (waiting.action === "check") {
      if (!v.pending && v.available.checked_at && v.available.checked_at !== waiting.checkedAt) {
        setWaiting(null); announceCheck(v);
      } else if (Date.now() - waiting.since > 60_000) {
        setWaiting(null); toast.error("Модуль обновления не ответил за минуту", { description: "Проверьте, что контейнер updater запущен" });
      }
    } else if (!v.busy) {
      setWaiting(null);
      if (v.status.state === "ok") toast.success("Обновление установлено", { description: v.status.message || undefined });
      else if (v.status.state === "failed") toast.error("Обновление не удалось", { description: v.status.message || undefined });
    }
  }, [v, waiting, act.isPending]);

  if (!v) return <Loading />;
  const checking = waiting?.action === "check" || v.pending === "check";
  const updating = v.busy && !checking;
  const av = v.available;
  const n = av.ahead && av.ahead > 0 ? av.ahead : av.changes.length;
  const doUpdate = () => confirm("Обновить сервер до последней версии? Сайт перезапустится на минуту-две.") && act.mutate("update");

  return (
    <div className="space-y-4">
      {/* итог последней проверки — крупно, чтобы было сразу видно */}
      {!updating && av.checked_at && (
        av.ok && v.update_available ? (
          <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}
                      className="card space-y-3 border-accent/40 p-4" style={{ boxShadow: "0 0 32px -14px rgba(139,92,246,.9)" }}>
            <div className="flex flex-wrap items-center gap-3">
              <span className="grid h-9 w-9 place-items-center rounded-xl bg-accent/15 text-accent-strong"><Download size={18} /></span>
              <div className="min-w-0 flex-1">
                <div className="font-semibold">Доступна новая версия</div>
                <div className="text-sm text-muted">
                  {v.current_known ? `${changesText(n)} с вашей версии` : "Какая версия стоит сейчас — неизвестно (сервер ставили вручную). После первого обновления проверка станет точной."}
                  {av.date && ` · опубликована ${when(av.date)}`}
                </div>
              </div>
              <button className="btn btn-primary" disabled={!v.online || v.busy} onClick={doUpdate}>
                <Download size={14} /> Обновить
              </button>
            </div>
            {av.changes.length > 0 && (
              <div>
                <div className="label mb-1">{v.current_known ? "Что нового" : "Последние изменения на GitHub"}</div>
                <ul className="space-y-1.5 text-sm">
                  {av.changes.map((c) => (
                    <li key={c.sha} className="flex gap-2">
                      <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                      <span className="min-w-0 flex-1">{c.message || "без описания"}</span>
                      <span className="shrink-0 text-xs text-muted">{when(c.date)}</span>
                    </li>
                  ))}
                </ul>
                {n > av.changes.length && <div className="mt-1 text-xs text-muted">и ещё {n - av.changes.length}</div>}
              </div>
            )}
          </motion.div>
        ) : av.ok ? (
          <div className="card flex items-center gap-3 border-emerald-500/30 p-4">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-emerald-500/15 text-emerald-500"><CheckCircle2 size={18} /></span>
            <div>
              <div className="font-semibold">У вас последняя версия</div>
              <div className="text-sm text-muted">Проверено {when(av.checked_at)} · <code>{short(av.current)}</code></div>
            </div>
          </div>
        ) : (
          <div className="card flex items-center gap-3 border-danger/30 p-4">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-danger/15 text-danger"><XCircle size={18} /></span>
            <div className="min-w-0">
              <div className="font-semibold">Проверить не удалось</div>
              <div className="text-sm text-muted">{av.error}</div>
            </div>
          </div>
        )
      )}

      <div className="card reveal space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <StatusDot ok={v.online} />
          <div className="font-medium">{v.online ? "Модуль обновления работает" : "Модуль обновления не запущен"}</div>
          <div className="flex-1" />
          <button className="btn btn-ghost" disabled={!v.online || v.busy || !!waiting} onClick={() => act.mutate("check")}>
            {checking ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} {checking ? "Проверяем…" : "Проверить"}
          </button>
          {!v.update_available && (
            <button className="btn btn-primary" disabled title="Обновлять нечего">Обновить</button>
          )}
          {v.update_available && updating && (
            <button className="btn btn-primary" disabled><Loader2 size={14} className="animate-spin" /> Обновляем…</button>
          )}
        </div>
        <div className="grid gap-2 text-sm sm:grid-cols-3">
          <div><span className="label">Сейчас</span><code>{v.current_known ? short(av.current) : "неизвестно"}</code></div>
          <div><span className="label">На GitHub</span><code>{short(av.latest)}</code> {av.message && <span className="text-muted">— {av.message}</span>}</div>
          <div><span className="label">Репозиторий</span>{v.repo || "не задан"} {v.branch && `(${v.branch})`}</div>
        </div>
        {!av.checked_at && v.online && <div className="text-sm text-muted">Ещё не проверяли — нажмите «Проверить».</div>}
        {(v.busy || checking) && <Progress />}
        {v.status.message && !checking && (
          <div className={clsx("rounded-lg p-3 text-sm", v.status.state === "failed" ? "bg-danger/10 text-danger" : "bg-surface-2")}>
            {v.status.step_label && <b>{v.status.step_label}: </b>}{v.status.message}
          </div>
        )}
        {!v.online && <p className="text-xs text-muted">Запустите контейнер updater на сервере (docker compose up -d updater) и проверьте UPDATE_REPO и UPDATE_GITHUB_TOKEN в .env.</p>}
      </div>
      {v.log && (
        <details className="card p-4" open={updating}>
          <summary className="cursor-pointer text-sm">Журнал последнего обновления</summary>
          <pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-xs text-muted">{v.log}</pre>
        </details>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ соцсети
function Social() {
  const data = useQuery({ queryKey: ["up-profiles"], queryFn: () => api<UpProfiles>("/api/publish/profiles") });
  const names = useQuery({ queryKey: ["publish-settings"], queryFn: () => api<{ platforms: Record<string, string> }>("/api/publish/settings") });
  const d = data.data;
  if (!d) return <Loading />;
  const label = (k: string) => names.data?.platforms[k] ?? k;
  return (
    <div className="space-y-4">
      <div className="card reveal flex flex-wrap items-center gap-3 p-4 text-sm">
        <StatusDot ok={d.connected} />
        <div className="min-w-0 flex-1">
          <div className="font-medium">{d.connected ? "Upload-Post подключён" : "Upload-Post не подключён"}</div>
          <div className="text-xs text-muted">
            {d.connected ? [d.plan && `тариф ${d.plan}`, d.limit && `профилей до ${d.limit}`].filter(Boolean).join(", ") : d.error}
          </div>
        </div>
        <button className="btn btn-ghost" onClick={() => data.refetch()} disabled={data.isFetching}>
          <RefreshCw size={16} className={data.isFetching ? "animate-spin" : ""} /> Обновить
        </button>
        <a className="btn btn-primary" href="https://app.upload-post.com/manage-users" target="_blank" rel="noreferrer">Подключить соцсети</a>
      </div>
      {d.profiles.map((p, i) => (
        <div key={p.username} className="card reveal p-4" style={stagger(i + 1)}>
          <div className="mb-3 flex items-baseline gap-2">
            <span className="font-medium">{p.display_name || p.username}</span>
            <span className="text-xs text-muted">{p.username}</span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(p.accounts).map(([k, a]) => (
              <div key={k} className="flex items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 py-2 text-sm">
                <StatusDot ok={!a.reauth} />
                <span className="font-medium">{label(k)}</span>
                <span className="truncate text-muted">{a.name}</span>
                {a.reauth && <span className="ml-auto shrink-0 text-xs text-danger">переподключить</span>}
              </div>
            ))}
            {!Object.keys(p.accounts).length && <div className="text-sm text-muted">Соцсети не подключены</div>}
          </div>
        </div>
      ))}
      {d.connected && !d.profiles.length && <div className="card p-6 text-center text-sm text-muted">Профилей нет: создайте его в Upload-Post</div>}
    </div>
  );
}

export default function Admin() {
  const upd = useQuery({ queryKey: ["update"], queryFn: () => api<UpdateView>("/api/admin/update"), refetchInterval: 60_000 });
  return (
    <div className="max-w-5xl space-y-5">
      <PageHeader title="Админка" subtitle="Ключи, модели, бюджет и состояние сервера" />
      <div className="no-scrollbar -mx-4 flex gap-1 overflow-x-auto px-4 md:mx-0 md:px-0">
        {TABS.map((t) => (
          <NavLink key={t.to} to={`/admin/${t.to}`}
                   className={({ isActive }) => clsx("relative flex shrink-0 items-center gap-2 rounded-full px-3.5 py-1.5 text-sm transition-colors",
                     isActive ? "text-main" : "text-muted hover:text-main")}>
            {({ isActive }) => (
              <>
                {isActive && <motion.span layoutId="admin-tab" className="absolute inset-0 rounded-full border border-accent/40 bg-accent/12"
                                          transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
                <t.icon size={14} className={clsx("relative", isActive && "text-accent-strong")} />
                <span className="relative">{t.label}</span>
                {t.to === "update" && upd.data?.update_available && (
                  <span className="dot relative bg-accent" title="Доступна новая версия" style={{ boxShadow: "0 0 8px rgba(139,92,246,.9)" }} />
                )}
              </>
            )}
          </NavLink>
        ))}
      </div>
      <Routes>
        <Route index element={<Navigate to="/admin/system" replace />} />
        <Route path="system" element={<System />} />
        <Route path="keys" element={<Keys />} />
        <Route path="ai" element={<Ai />} />
        <Route path="budget" element={<Budget />} />
        <Route path="catalog" element={<Catalog />} />
        <Route path="social" element={<Social />} />
        <Route path="update" element={<Update />} />
      </Routes>
    </div>
  );
}
