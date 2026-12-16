/* Тренды: что сейчас популярно в Google, YouTube и TikTok. Идея ролика по тренду, запуск сценария, настройки сбора. */
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ExternalLink, Flame, Hash, Lightbulb, Loader2, Music2, Newspaper, Play, RefreshCw, Search, Settings2, Sparkles,
  Workflow, X, type LucideIcon,
} from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import {
  api, compact, fmtDate, type Me, type ScRun, type Scenario, type Trend, type TrendIdea, type TrendSettings,
  type TrendStatus,
} from "../lib/api";
import { EmptyState, Modal, PageHeader, SkeletonCards, Toggle, stagger } from "../components/ui";
import { Chips, Field, ListInput, MultiChips } from "../components/ScenarioForms";
import { RunDialog } from "./Scenarios";

const err = (e: unknown) => toast.error((e as Error).message);

const KIND_ICON: Record<string, LucideIcon> = { topic: Newspaper, video: Play, hashtag: Hash, sound: Music2 };
const SOURCE_COLOR: Record<string, string> = {
  google: "bg-sky-500/15 text-sky-400", youtube: "bg-red-500/15 text-red-400", tiktok: "bg-fuchsia-500/15 text-fuchsia-400",
};
const STAGE: Record<string, string> = { rising: "растёт", peaking: "на пике", steady: "держится", declining: "спадает",
                                        falling: "спадает", stable: "держится" };

function metricText(t: Trend) {
  const n = compact(t.metric);
  if (!n) return "";
  if (t.source === "google") return `${n}+ запросов`;
  if (t.kind === "sound") return `в ${n} видео из выборки`;
  return `${n} просмотров`;
}

type List = { items: Trend[]; status: TrendStatus };

export default function Trends({ me }: { me: Me }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const owner = me.role === "owner";
  const [source, setSource] = useState("");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const [ideaFor, setIdeaFor] = useState<Trend | null>(null);
  const list = useQuery({
    queryKey: ["trends"], queryFn: () => api<List>("/api/trends"),
    refetchInterval: (query) => (query.state.data?.status.refreshing ? 5000 : 60_000),
  });
  const status = list.data?.status;
  const refresh = useMutation({
    mutationFn: () => api<TrendStatus>("/api/trends/refresh", { method: "POST" }),
    onSuccess: () => { toast.success("Сбор запущен — тренды появятся через минуту-две"); qc.invalidateQueries({ queryKey: ["trends"] }); },
    onError: err,
  });
  const autopilot = useMutation({
    mutationFn: () => api<Scenario>("/api/scenarios", { method: "POST", json: { template: "trend_autopilot" } }),
    onSuccess: (sc) => { qc.invalidateQueries({ queryKey: ["scenarios"] }); navigate(`/scenarios/${sc.id}`); },
    onError: err,
  });

  const items = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (list.data?.items ?? []).filter((t) => (!source || t.source === source) && (!kind || t.kind === kind) &&
      (!needle || `${t.title} ${t.text}`.toLowerCase().includes(needle)));
  }, [list.data, source, kind, q]);
  const present = useMemo(() => new Set<string>((list.data?.items ?? []).map((t) => t.source)), [list.data]);
  const kindsPresent = useMemo(() => new Set<string>((list.data?.items ?? []).filter((t) => !source || t.source === source).map((t) => t.kind)), [list.data, source]);

  return (
    <div className="space-y-6">
      <PageHeader title="Тренды" subtitle="Что сейчас популярно в Google, YouTube и TikTok — готовые поводы для роликов и автопилота">
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-ghost" disabled={autopilot.isPending} onClick={() => autopilot.mutate()}>
            <Workflow size={16} /> Автопилот по трендам
          </button>
          {owner && (
            <>
              <button className="btn btn-ghost" disabled={refresh.isPending || status?.refreshing} onClick={() => refresh.mutate()}>
                <RefreshCw size={16} className={clsx(status?.refreshing && "animate-spin")} />
                <span className="hidden sm:inline">{status?.refreshing ? "Собираю…" : "Собрать сейчас"}</span>
              </button>
              <button className={clsx("btn btn-ghost btn-icon", showSettings && "!border-accent/50 text-accent-strong")} title="Настройки сбора"
                      onClick={() => setShowSettings((v) => !v)}><Settings2 size={16} /></button>
            </>
          )}
        </div>
      </PageHeader>

      {status && <SourceStatus status={status} owner={owner} />}
      {owner && showSettings && status?.settings && <SettingsCard settings={status.settings} status={status} onClose={() => setShowSettings(false)} />}

      <div className="flex flex-wrap items-center gap-2">
        <Chips value={source} onChange={(v) => { setSource(v); setKind(""); }}
               options={[["", "Все"], ...Object.entries(status?.sources ?? {}).filter(([k]) => present.has(k)) as [string, string][]]} />
        <span className="mx-1 hidden h-6 w-px bg-line sm:block" />
        <Chips value={kind} onChange={setKind}
               options={[["", "Все виды"], ...Object.entries(status?.kinds ?? {}).filter(([k]) => kindsPresent.has(k)) as [string, string][]]} />
        <label className="relative ml-auto w-full sm:w-64">
          <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input className="input !pl-9" placeholder="Поиск" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
      </div>

      {list.isLoading ? <SkeletonCards count={6} /> : items.length ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((t, i) => <TrendCard key={t.id} t={t} i={i} onIdea={() => setIdeaFor(t)} />)}
        </div>
      ) : (
        <EmptyState icon={Flame} title={list.data?.items.length ? "Ничего не нашлось" : "Трендов пока нет"}
                    text={list.data?.items.length ? "Попробуйте другой фильтр." : owner
                      ? "Google Trends работает без ключа. Для YouTube добавьте бесплатный ключ YouTube Data API, для TikTok — ключ Apify в админке."
                      : "Владелец ещё не настроил сбор трендов."}>
          {owner && !list.data?.items.length && (
            <button className="btn btn-primary" disabled={refresh.isPending || status?.refreshing} onClick={() => refresh.mutate()}>
              <RefreshCw size={16} /> Собрать сейчас
            </button>
          )}
        </EmptyState>
      )}

      <IdeaDialog trend={ideaFor} me={me} onClose={() => setIdeaFor(null)} />
    </div>
  );
}

function SourceStatus({ status, owner }: { status: TrendStatus; owner: boolean }) {
  return (
    <div className="grid grid-cols-3 gap-2 sm:gap-3">
      {Object.entries(status.sources).map(([src, name], i) => {
        const states = Object.entries(status.state).filter(([k]) => k.startsWith(`${src}:`));
        const on = status.enabled[src];
        const needsKey = (src === "youtube" && !status.keys.youtube) || (src === "tiktok" && !status.keys.apify);
        const bad = states.find(([, s]) => !s.ok);
        const last = states.map(([, s]) => s.at).sort().at(-1) ?? null;
        const count = states.reduce((a, [, s]) => a + (s.ok ? s.count : 0), 0);
        let text = "", dot = "bg-zinc-500";
        if (!on) text = "Выключено";
        else if (needsKey) { text = src === "youtube" ? "Нужен ключ YouTube Data API" : "Нужен ключ Apify"; dot = "bg-warn"; }
        else if (bad) { text = bad[1].message; dot = "bg-danger"; }
        else if (last) { text = `${count} шт. · ${fmtDate(last)}`; dot = "bg-ok"; }
        else { text = "Ещё не собирали"; dot = "bg-zinc-400"; }
        return (
          <div key={src} className="card reveal flex min-w-0 items-center gap-3 p-3 sm:p-4" style={stagger(i)}>
            <span className={clsx("hidden h-9 w-9 shrink-0 place-items-center rounded-xl text-xs font-semibold sm:grid", SOURCE_COLOR[src])}>{name[0]}</span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-sm font-medium">
                <span className="truncate">{name.replace(" Trends", "")}</span>
                <span className="hidden text-xs font-normal text-muted sm:inline">{on ? (status.regions[src] ?? []).join(", ") : ""}</span>
              </div>
              <div className="flex items-center gap-1.5 text-xs text-muted">
                <span className={clsx("h-1.5 w-1.5 shrink-0 rounded-full", dot)} /><span className="truncate" title={text}>{text}</span>
              </div>
            </div>
            {owner && on && needsKey && <Link to="/admin" className="btn btn-quiet hidden text-xs sm:inline-flex">Ключи</Link>}
          </div>
        );
      })}
    </div>
  );
}

function TrendCard({ t, i, onIdea }: { t: Trend; i: number; onIdea: () => void }) {
  const Icon = KIND_ICON[t.kind] ?? Flame;
  const tags = t.extra.hashtags ?? [];
  const stage = t.extra.stage ? STAGE[t.extra.stage] ?? t.extra.stage : "";
  const [broken, setBroken] = useState(false);
  return (
    <div className="card card-hover reveal flex min-w-0 flex-col gap-3 p-4" style={stagger(Math.min(i, 12))}>
      <div className="flex gap-3">
        {t.extra.image && !broken ? (
          <img src={t.extra.image} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)}
               className="h-16 w-16 shrink-0 rounded-xl border border-line object-cover" />
        ) : (
          <span className="grid h-16 w-16 shrink-0 place-items-center rounded-xl bg-accent/10 text-accent-strong"><Icon size={22} /></span>
        )}
        <div className="min-w-0 flex-1">
          <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className={clsx("rounded-md px-1.5 py-0.5 font-medium", SOURCE_COLOR[t.source])}>
              {{ google: "Google", youtube: "YouTube", tiktok: "TikTok" }[t.source]}
            </span>
            <span className="rounded-md bg-surface-2 px-1.5 py-0.5 text-muted">{t.region}</span>
            {t.kind === "video" && t.extra.short && <span className="rounded-md bg-surface-2 px-1.5 py-0.5 text-muted">короткое</span>}
            {stage && <span className="rounded-md bg-ok/15 px-1.5 py-0.5 text-ok">{stage}</span>}
            {t.new && <span className="rounded-md bg-accent/15 px-1.5 py-0.5 text-accent-strong">новое</span>}
          </div>
          <div className="line-clamp-2 font-medium leading-snug" title={t.title}>{t.title}</div>
          <div className="truncate text-xs text-muted">
            #{t.rank}{metricText(t) && ` · ${metricText(t)}`}{t.extra.channel && ` · ${t.extra.channel}`}
          </div>
        </div>
      </div>
      {t.text && t.kind !== "video" && <p className="line-clamp-2 text-sm text-muted">{t.text}</p>}
      {tags.length > 0 && <div className="truncate text-xs text-accent-strong/80">{tags.slice(0, 5).map((x) => `#${x}`).join(" ")}</div>}
      <div className="mt-auto flex gap-2">
        <button className="btn btn-ghost flex-1" onClick={onIdea}><Lightbulb size={15} className="text-accent-strong" /> Идея ролика</button>
        {t.url && <a className="btn btn-ghost btn-icon" href={t.url} target="_blank" rel="noreferrer" title="Открыть"><ExternalLink size={15} /></a>}
      </div>
    </div>
  );
}

function IdeaDialog({ trend, me, onClose }: { trend: Trend | null; me: Me; onClose: () => void }) {
  const navigate = useNavigate();
  const [brief, setBrief] = useState<string>(() => String((me.prefs as Record<string, unknown>).trend_brief ?? ""));
  const [idea, setIdea] = useState<TrendIdea | null>(null);
  const [scenario, setScenario] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const scenarios = useQuery({ queryKey: ["scenarios"], enabled: !!trend,
                               queryFn: () => api<{ stopped: boolean; items: Scenario[] }>("/api/scenarios") });
  const make = useMutation({
    mutationFn: () => api<TrendIdea>(`/api/trends/${trend!.id}/idea`, { method: "POST", json: { brief } }),
    onSuccess: setIdea, onError: err,
  });
  const run = useMutation({
    mutationFn: () => api<ScRun>(`/api/trends/${trend!.id}/run`, { method: "POST", json: { scenario_id: scenario } }),
    onSuccess: (r) => { toast.success("Сценарий запущен по этому тренду"); setRunId(r.id); },
    onError: err,
  });
  const close = () => { setIdea(null); onClose(); };
  return (
    <>
      <Modal open={!!trend} onClose={close} className="max-w-xl">
        <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <div className="font-semibold">Ролик по тренду</div>
            <div className="truncate text-sm text-muted">{trend?.title}</div>
          </div>
          <button className="btn btn-quiet btn-icon" onClick={close}><X size={18} /></button>
        </div>
        <div className="space-y-5 p-5">
          <Field label="О чём ваш канал" hint="ИИ подгонит тренд под вашу тему. Запоминается.">
            <textarea className="input" rows={2} value={brief} onChange={(e) => setBrief(e.target.value)}
                      placeholder="например: магазин игровых аксессуаров, юмор, аудитория 16–30" />
          </Field>
          <button className="btn btn-primary w-full" disabled={make.isPending} onClick={() => make.mutate()}>
            {make.isPending ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
            {idea ? "Другая идея" : "Придумать идею"}
          </button>
          {idea && (
            <div className="space-y-3 rounded-xl border border-accent/30 bg-accent/5 p-4">
              <div className="font-medium">{idea.title}</div>
              <p className="text-sm">{idea.caption}</p>
              {idea.hashtags?.length > 0 && <div className="text-xs text-accent-strong">{idea.hashtags.map((h) => `#${h.replace(/^#/, "")}`).join(" ")}</div>}
              <details className="text-xs text-muted"><summary className="cursor-pointer">Промпт для видеомодели</summary><p className="mt-2">{idea.prompt}</p></details>
              <button className="btn btn-primary w-full" onClick={() => navigate(`/create?prompt=${encodeURIComponent(idea.prompt)}`)}>
                <Sparkles size={16} /> Создать ролик
              </button>
            </div>
          )}
          <div className="space-y-2 border-t border-line pt-4">
            <span className="label">Или запустить свой сценарий по этому тренду</span>
            <div className="flex gap-2">
              <select className="input flex-1" value={scenario} onChange={(e) => setScenario(e.target.value)}>
                <option value="">{scenarios.data?.items.length ? "Выберите сценарий" : "Сценариев пока нет"}</option>
                {scenarios.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              <button className="btn btn-ghost" disabled={!scenario || run.isPending} onClick={() => run.mutate()}><Play size={15} /> Запустить</button>
            </div>
            <p className="text-xs text-muted">Тренд попадёт в сценарий как {"{{trigger.title}}"}, {"{{trigger.text}}"} и {"{{trigger.hashtags}}"}.</p>
          </div>
        </div>
      </Modal>
      <RunDialog runId={runId} onClose={() => setRunId(null)} />
    </>
  );
}

function SettingsCard({ settings, status, onClose }: { settings: TrendSettings; status: TrendStatus; onClose: () => void }) {
  const qc = useQueryClient();
  const [s, setS] = useState<TrendSettings>(settings);
  const save = useMutation({
    mutationFn: () => api<TrendStatus>("/api/trends/settings", { method: "PUT", json: s }),
    onSuccess: (st) => {
      qc.setQueryData<List>(["trends"], (old) => old && { ...old, status: st });
      toast.success("Сохранено");
      onClose();
    },
    onError: err,
  });
  const put = (src: string, field: "sources" | "regions" | "every_hours", value: unknown) =>
    setS((old) => ({ ...old, [field]: { ...old[field], [src]: value } }));
  return (
    <div className="card reveal space-y-5 p-5">
      <div className="flex items-center justify-between">
        <div className="font-medium">Настройки сбора</div>
        <Toggle on={s.enabled} onChange={(v) => setS({ ...s, enabled: v })} label="Собирать автоматически" />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        {Object.entries(status.sources).map(([src, name]) => (
          <div key={src} className={clsx("space-y-3 rounded-xl border p-4", s.sources[src] ? "border-accent/30" : "border-line")}>
            <Toggle on={!!s.sources[src]} onChange={(v) => put(src, "sources", v)} label={name}
                    hint={{ google: "Бесплатно, без ключа", youtube: "Бесплатный ключ YouTube Data API", tiktok: "Платно через Apify, ≈$0.2–0.5 за сбор" }[src]} />
            {s.sources[src] && (
              <>
                <Field label="Страны (коды)" hint={src === "tiktok" ? "TikTok в России не работает: берите US, GB, DE и т. п." : "Например RU, US, KZ"}>
                  <ListInput value={s.regions[src] ?? []} rows={1} onChange={(v) => put(src, "regions", v.map((x) => x.toUpperCase()))} />
                </Field>
                <Field label="Собирать раз в, часов">
                  <input type="number" min={1} max={168} className="input w-28" value={s.every_hours[src] ?? 6}
                         onChange={(e) => put(src, "every_hours", Number(e.target.value))} />
                </Field>
                {src === "tiktok" && (
                  <>
                    <Field label="Что собирать">
                      <MultiChips value={s.tiktok_kinds} options={{ hashtag: "Хэштеги", sound: "Звуки", video: "Видео" }}
                                  onChange={(v) => setS({ ...s, tiktok_kinds: v })} />
                    </Field>
                    <Field label="Актор Apify" hint="Можно заменить на другой с тем же форматом">
                      <input className="input font-mono text-xs" value={s.tiktok_actor} onChange={(e) => setS({ ...s, tiktok_actor: e.target.value })} />
                    </Field>
                  </>
                )}
                {src === "youtube" && (
                  <Field label="Категория YouTube" hint="Пусто — все. Например 20 — игры, 10 — музыка, 24 — развлечения">
                    <input className="input w-28" value={s.youtube_category} onChange={(e) => setS({ ...s, youtube_category: e.target.value })} />
                  </Field>
                )}
              </>
            )}
          </div>
        ))}
      </div>
      <div className="flex justify-end gap-2">
        <button className="btn btn-quiet" onClick={onClose}>Отмена</button>
        <button className="btn btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Сохранить</button>
      </div>
    </div>
  );
}
