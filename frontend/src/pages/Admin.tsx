import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, RefreshCw, Trash2, XCircle } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type BudgetSummary, type KeyInfo, type ModelSummary, type StopState, type UpProfiles } from "../lib/api";
import { StopButton } from "../components/Layout";

const TABS = [
  { to: "system", label: "Состояние" },
  { to: "keys", label: "Ключи" },
  { to: "ai", label: "Модели ИИ" },
  { to: "budget", label: "Бюджет" },
  { to: "catalog", label: "Каталог Higgsfield" },
  { to: "social", label: "Соцсети" },
  { to: "update", label: "Обновление" },
];

const err = (e: unknown) => toast.error((e as Error).message);
const fmtBytes = (n: number) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} ГБ` : `${(n / 1e6).toFixed(0)} МБ`);

function StatusDot({ ok }: { ok: boolean | null }) {
  return <span className={clsx("dot", ok === null ? "bg-zinc-500" : ok ? "bg-emerald-500" : "bg-danger")} />;
}

// ------------------------------------------------------------------ состояние
function System() {
  const sys = useQuery({
    queryKey: ["system"], refetchInterval: 10_000,
    queryFn: () => api<{ stop: StopState; worker: { alive: boolean; at: string | null }; keys: KeyInfo[];
                         storage: { total: number; free: number; used_by_media: number } }>("/api/admin/system"),
  });
  const s = sys.data;
  if (!s) return <div className="text-muted">Загрузка…</div>;
  const freePct = s.storage.total ? (s.storage.free / s.storage.total) * 100 : 0;
  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-center gap-4 p-4">
        <div className="flex-1">
          <div className="font-medium">{s.stop.stop_all ? "Всё остановлено" : "Сервис работает"}</div>
          <div className="text-sm text-muted">
            {s.stop.stop_all ? `Остановил ${s.stop.stopped_by} ${s.stop.stopped_at ? new Date(s.stop.stopped_at).toLocaleString("ru") : ""}. Уже идущие генерации доделываются, новые не запускаются.`
              : "«Стоп всё» мгновенно прекращает запуск новых генераций."}
          </div>
        </div>
        <StopButton stop={s.stop} />
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="card p-4">
          <div className="flex items-center gap-2 font-medium"><StatusDot ok={s.worker.alive} /> Обработчик генераций</div>
          <div className="mt-1 text-sm text-muted">{s.worker.alive ? "работает" : "не отвечает — проверьте контейнер worker"}</div>
        </div>
        <div className="card p-4">
          <div className="flex items-center gap-2 font-medium"><StatusDot ok={freePct > 10} /> Диск сервера</div>
          <div className="mt-1 text-sm text-muted">
            свободно {fmtBytes(s.storage.free)} из {fmtBytes(s.storage.total)} · видео занимают {fmtBytes(s.storage.used_by_media)}
          </div>
        </div>
        {s.keys.map((k) => (
          <div key={k.service} className="card p-4">
            <div className="flex items-center gap-2 font-medium"><StatusDot ok={k.set ? k.check_ok : false} /> {k.name}</div>
            <div className="mt-1 text-sm text-muted">{!k.set ? "ключ не задан" : k.check_message || "не проверен"}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ соцсети
function Social() {
  const data = useQuery({ queryKey: ["up-profiles"], queryFn: () => api<UpProfiles>("/api/publish/profiles") });
  const names = useQuery({ queryKey: ["publish-settings"], queryFn: () => api<{ platforms: Record<string, string> }>("/api/publish/settings") });
  const d = data.data;
  const label = (k: string) => names.data?.platforms[k] ?? k;
  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-center gap-3 p-4 text-sm">
        <StatusDot ok={d ? d.connected : null} />
        <div className="flex-1">
          {d?.connected ? <>Upload-Post подключён{d.plan ? `, тариф ${d.plan}` : ""}{d.limit ? `, профилей до ${d.limit}` : ""}</>
            : d?.error || "Проверяем…"}
        </div>
        <button className="btn btn-ghost" onClick={() => data.refetch()} disabled={data.isFetching}>
          <RefreshCw size={16} className={data.isFetching ? "animate-spin" : ""} /> Обновить
        </button>
        <a className="btn btn-ghost" href="https://app.upload-post.com/manage-users" target="_blank" rel="noreferrer">Подключить соцсети</a>
      </div>
      {d?.profiles.map((p) => (
        <div key={p.username} className="card p-4">
          <div className="mb-3 font-medium">{p.display_name || p.username} <span className="text-xs text-muted">{p.username}</span></div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(p.accounts).map(([k, a]) => (
              <div key={k} className="flex items-center gap-2 rounded-xl bg-surface-2 px-3 py-2 text-sm">
                <StatusDot ok={!a.reauth} />
                <span className="font-medium">{label(k)}</span>
                <span className="truncate text-muted">{a.name}</span>
                {a.reauth && <span className="ml-auto text-xs text-danger">переподключить</span>}
              </div>
            ))}
            {!Object.keys(p.accounts).length && <div className="text-sm text-muted">Соцсети не подключены</div>}
          </div>
        </div>
      ))}
      {d?.connected && !d.profiles.length && <div className="card p-6 text-center text-muted">Профилей нет — создайте его в Upload-Post</div>}
    </div>
  );
}

// ------------------------------------------------------------------ ключи
const KEY_HELP: Record<string, string> = {
  higgsfield: "Ключ из console.higgsfield.ai в виде KEY_ID:KEY_SECRET",
  anthropic: "Ключ API из platform.claude.com (sk-ant-…)",
  openai: "Ключ API из platform.openai.com (sk-…)",
  gemini: "Ключ из aistudio.google.com",
  uploadpost: "API-ключ из app.upload-post.com → API Keys. Соцсети подключаются там же, в Manage Users",
  telegram: "Токен бота от @BotFather (123456:ABC…). Затем в Настройках нажмите «Привязать Telegram»",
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
      {keys.data?.map((k) => (
        <div key={k.service} className="card space-y-3 p-4">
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
            <input className="input" type="password" autoComplete="off" placeholder={k.set ? "Новый ключ, чтобы заменить" : KEY_HELP[k.service]}
                   value={draft[k.service] ?? ""} onChange={(e) => setDraft({ ...draft, [k.service]: e.target.value })} />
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
  if (!data.data) return <div className="text-muted">Загрузка…</div>;
  const set = (task: string, patch: Partial<TaskConf>) => setConf({ ...conf, [task]: { ...conf[task], ...patch } });

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">Для каждой задачи выберите ИИ и запасной вариант — он сработает, если основной недоступен.</p>
      {Object.entries(data.data.tasks).map(([task, title]) => {
        const c = conf[task];
        if (!c) return null;
        return (
          <div key={task} className="card space-y-3 p-4">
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
  if (!data.data || !limits) return <div className="text-muted">Загрузка…</div>;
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
        <div className="card p-4"><div className="text-xs text-muted">Сегодня</div><div className="text-xl font-semibold">{usd(s.today)}</div></div>
        <div className="card p-4"><div className="text-xs text-muted">За месяц</div><div className="text-xl font-semibold">{usd(s.month)}</div></div>
        <div className="card p-4"><div className="text-xs text-muted">Зарезервировано (идут сейчас)</div><div className="text-xl font-semibold">{usd(s.reserved_today)}</div></div>
      </div>
      <div className="card grid gap-4 p-4 sm:grid-cols-3">
        {field("daily_usd", "Лимит на день", "Новые генерации не запустятся, если превысят его")}
        {field("monthly_usd", "Лимит на месяц", "Считается с 1-го числа (UTC)")}
        {field("per_generation_usd", "Лимит на одну генерацию", "Защита от случайно дорогих настроек")}
      </div>
      <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>Сохранить</button>
      <p className="text-xs text-muted">Цена считается по ставкам из раздела «Каталог Higgsfield». Если у модели ставка не задана, генерация считается бесплатной — задайте цены для моделей, которыми пользуетесь.</p>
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
          <div key={m.endpoint_id} className={clsx("flex flex-wrap items-center gap-3 px-4 py-3", !m.enabled && "opacity-50")}>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm">{m.title}</div>
              <div className="truncate text-xs text-muted">{m.endpoint_id} · {m.category === "video" ? "видео" : "картинки"}</div>
            </div>
            <PriceInput m={m} />
            <button className={clsx("chip", m.enabled && "chip-on")} onClick={() => toggle.mutate(m)}>{m.enabled ? "Вкл" : "Выкл"}</button>
          </div>
        ))}
        {data.data && !rows.length && <div className="p-6 text-center text-sm text-muted">Пусто — нажмите «Обновить каталог»</div>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ обновление
type UpdateView = {
  online: boolean; configured: boolean; token: boolean; repo: string; branch: string; busy: boolean; pending: string | null;
  update_available: boolean; log: string;
  status: { state: string; step_label: string; message: string; started_at: string | null; updated_at: string | null };
  available: { ok: boolean; checked_at: string | null; current: string | null; latest: string | null; message: string; date: string | null; error: string };
};

function Update() {
  const qc = useQueryClient();
  const data = useQuery({
    queryKey: ["update"], queryFn: () => api<UpdateView>("/api/admin/update"),
    refetchInterval: (s) => (s.state.data?.busy ? 2000 : 15000),
  });
  const act = useMutation({
    mutationFn: (action: "check" | "update") => api<UpdateView>("/api/admin/update", { method: "POST", json: { action } }),
    onSuccess: (r) => qc.setQueryData(["update"], r), onError: err,
  });
  const v = data.data;
  if (!v) return <div className="text-muted">Загрузка…</div>;
  const short = (sha: string | null) => (sha ? sha.slice(0, 7) : "—");
  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <StatusDot ok={v.online} />
          <div className="font-medium">{v.online ? "Модуль обновления работает" : "Модуль обновления не запущен"}</div>
          <div className="flex-1" />
          <button className="btn btn-ghost" disabled={!v.online || v.busy} onClick={() => act.mutate("check")}>
            <RefreshCw size={14} /> Проверить
          </button>
          <button className="btn btn-primary" disabled={!v.online || v.busy || !v.update_available}
                  onClick={() => confirm("Обновить сервер до последней версии? Сайт перезапустится на минуту-две.") && act.mutate("update")}>
            {v.busy ? <Loader2 size={14} className="animate-spin" /> : null} Обновить
          </button>
        </div>
        <div className="grid gap-2 text-sm sm:grid-cols-3">
          <div><span className="label">Сейчас</span><code>{short(v.available.current)}</code></div>
          <div><span className="label">На GitHub</span><code>{short(v.available.latest)}</code> {v.available.message && <span className="text-muted">— {v.available.message}</span>}</div>
          <div><span className="label">Репозиторий</span>{v.repo || "не задан"} {v.branch && `(${v.branch})`}</div>
        </div>
        {v.available.error && <div className="flex items-center gap-2 text-sm text-danger"><XCircle size={14} /> {v.available.error}</div>}
        {!v.update_available && v.available.ok && <div className="text-sm text-emerald-500">Установлена последняя версия</div>}
        {v.status.message && (
          <div className={clsx("rounded-lg p-3 text-sm", v.status.state === "failed" ? "bg-danger/10 text-danger" : "bg-surface-2")}>
            {v.status.step_label && <b>{v.status.step_label}: </b>}{v.status.message}
          </div>
        )}
        {!v.online && <p className="text-xs text-muted">Запустите контейнер updater на сервере (docker compose up -d updater) и проверьте UPDATE_REPO и UPDATE_GITHUB_TOKEN в .env.</p>}
      </div>
      {v.log && (
        <details className="card p-4" open={v.busy}>
          <summary className="cursor-pointer text-sm">Журнал последнего обновления</summary>
          <pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-xs text-muted">{v.log}</pre>
        </details>
      )}
    </div>
  );
}

export default function Admin() {
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-xl font-semibold">Админка</h1>
      <div className="flex gap-1 overflow-x-auto border-b border-line">
        {TABS.map((t) => (
          <NavLink key={t.to} to={`/admin/${t.to}`}
                   className={({ isActive }) => clsx("whitespace-nowrap border-b-2 px-3 py-2 text-sm",
                     isActive ? "border-accent text-main" : "border-transparent text-muted hover:text-main")}>
            {t.label}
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
