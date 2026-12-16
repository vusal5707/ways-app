/* Сценарии: список, галерея шаблонов, журнал запусков. Редактор — ScenarioEdit. */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight, Bell, CalendarHeart, Clock, Copy, Filter, Film, Flame, Hourglass, Lightbulb, Link2, MoreHorizontal, Newspaper,
  Play, Plus, Rss, Scissors, Send, ShoppingBag, Sparkles, Timer, TrendingUp, Trash2, UserRound, Webhook, Workflow,
  X, type LucideIcon,
} from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { motion } from "motion/react";
import {
  api, fmtDate, RUN_COLOR, RUN_LABEL, usd, type ScMeta, type Scenario, type ScRun,
} from "../lib/api";
import { EmptyState, Modal, PageHeader, SkeletonRows, stagger } from "../components/ui";

export const STEP_ICON: Record<string, LucideIcon> = {
  idea: Lightbulb, condition: Filter, generate: Sparkles, link_video: Link2, ugc: UserRound, clips: Scissors,
  publish: Send, notify: Bell, delay: Hourglass,
};
export const TRIGGER_ICON: Record<string, LucideIcon> = {
  schedule: Clock, interval: Timer, rss: Rss, webhook: Webhook, calendar: CalendarHeart, trends: TrendingUp, manual: Play,
};
const TEMPLATE_ICON: Record<string, LucideIcon> = {
  autopilot: Sparkles, news: Newspaper, product: ShoppingBag, holiday: CalendarHeart, trend: TrendingUp,
  youtube_clips: Scissors, blank: Workflow, trend_autopilot: Flame,
};
const DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

export const err = (e: unknown) => toast.error((e as Error).message);

export function useScMeta() {
  return useQuery({ queryKey: ["scenario-meta"], queryFn: () => api<ScMeta>("/api/scenarios/meta"), staleTime: 60_000 });
}

export function triggerText(sc: Scenario): string {
  const t = sc.trigger;
  switch (t.type) {
    case "schedule": {
      const days = (t.days as number[] | undefined)?.length ? (t.days as number[]).map((d) => DAYS[d - 1]).join(", ") : "каждый день";
      return `${days} в ${(t.times as string[] | undefined)?.join(", ") || "—"}`;
    }
    case "interval": return `каждые ${t.hours} ч`;
    case "rss": return `новая запись в ленте · проверка раз в ${t.check_minutes} мин`;
    case "webhook": return "запрос с вашего сайта";
    case "calendar": return `праздники (${(t.dates as unknown[] | undefined)?.length ?? 0}) в ${t.time}`;
    case "trends": {
      const names: Record<string, string> = { google: "Google", youtube: "YouTube", tiktok: "TikTok" };
      const src = (t.sources as string[] | undefined)?.length ? (t.sources as string[]).map((s) => names[s] ?? s).join(", ") : "все источники";
      return `новый тренд · ${src} · проверка раз в ${t.check_minutes} мин`;
    }
    default: return "только вручную";
  }
}

export function StepChain({ steps, trigger }: { steps: string[]; trigger: string }) {
  const T = TRIGGER_ICON[trigger] ?? Play;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="grid h-7 w-7 place-items-center rounded-lg border border-line bg-surface-2 text-muted"><T size={14} /></span>
      {steps.map((s, i) => {
        const Icon = STEP_ICON[s] ?? Workflow;
        return (
          <span key={i} className="flex items-center gap-1.5">
            <ArrowRight size={12} className="text-muted/60" />
            <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent/12 text-accent-strong"><Icon size={14} /></span>
          </span>
        );
      })}
    </div>
  );
}

function Templates({ open, onClose }: { open: boolean; onClose: () => void }) {
  const meta = useScMeta();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: (template: string) => api<Scenario>("/api/scenarios", { method: "POST", json: { template } }),
    onSuccess: (sc) => {
      qc.invalidateQueries({ queryKey: ["scenarios"] });
      navigate(`/scenarios/${sc.id}`);
    },
    onError: err,
  });
  return (
    <Modal open={open} onClose={onClose} className="max-w-3xl">
      <div className="flex items-center justify-between border-b border-line px-5 py-4">
        <div>
          <div className="font-semibold">Новый сценарий</div>
          <div className="text-sm text-muted">Выберите шаблон — потом всё можно поменять</div>
        </div>
        <button className="btn btn-quiet btn-icon" onClick={onClose}><X size={18} /></button>
      </div>
      <div className="grid max-h-[70vh] gap-3 overflow-y-auto p-5 sm:grid-cols-2">
        {meta.data ? Object.entries(meta.data.templates).map(([key, t], i) => {
          const Icon = TEMPLATE_ICON[key] ?? Workflow;
          return (
            <button key={key} disabled={create.isPending} onClick={() => create.mutate(key)}
                    className="card card-hover reveal flex flex-col gap-3 p-4 text-left" style={stagger(i)}>
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent-strong"><Icon size={18} /></span>
                <span className="font-medium">{t.name}</span>
              </div>
              <span className="text-sm text-muted">{t.description}</span>
              <StepChain steps={t.steps} trigger={t.trigger} />
            </button>
          );
        }) : <SkeletonRows count={4} />}
      </div>
    </Modal>
  );
}

export function RunDialog({ runId, onClose }: { runId: string | null; onClose: () => void }) {
  const qc = useQueryClient();
  const run = useQuery({
    queryKey: ["scenario-run", runId], enabled: !!runId,
    queryFn: () => api<ScRun>(`/api/scenario-runs/${runId}`),
    refetchInterval: (q) => (q.state.data && ["queued", "running", "waiting"].includes(q.state.data.status) ? 4000 : false),
  });
  const cancel = useMutation({
    mutationFn: () => api<ScRun>(`/api/scenario-runs/${runId}/cancel`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["scenario-run", runId] }); qc.invalidateQueries({ queryKey: ["scenario-runs"] }); },
    onError: err,
  });
  const r = run.data;
  const active = r && ["queued", "running", "waiting"].includes(r.status);
  return (
    <Modal open={!!runId} onClose={onClose} className="max-w-2xl">
      <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <div className="truncate font-semibold">{r?.scenario_name || "Запуск"}</div>
          <div className="truncate text-sm text-muted">{r?.title || (r ? fmtDate(r.created_at) : "")}</div>
        </div>
        <button className="btn btn-quiet btn-icon" onClick={onClose}><X size={18} /></button>
      </div>
      {!r ? <div className="p-5"><SkeletonRows count={3} /></div> : (
        <div className="max-h-[70vh] space-y-5 overflow-y-auto p-5">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="inline-flex items-center gap-2"><span className={clsx("dot", RUN_COLOR[r.status])} />{RUN_LABEL[r.status]}</span>
            <span className="text-muted">{fmtDate(r.created_at)}</span>
            {r.cost > 0 && <span className="text-muted">расход {usd(r.cost)}</span>}
            <div className="flex-1" />
            {r.videos.length > 0 && <Link className="btn btn-ghost" to="/library"><Film size={15} /> Ролики</Link>}
            {r.publications.length > 0 && <Link className="btn btn-ghost" to="/publications"><Send size={15} /> Публикации</Link>}
            {active && <button className="btn btn-ghost" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Отменить</button>}
          </div>
          {r.steps && r.steps.length > 0 && (
            <ol className="flex flex-wrap gap-2">
              {r.steps.map((s, i) => {
                const Icon = STEP_ICON[s.type] ?? Workflow;
                const state = r.path
                  ? (r.path.includes(s.id ?? "") ? "done" : s.id === r.current ? r.status : "todo")
                  : i < r.step_index || r.status === "completed" ? "done" : i === r.step_index ? r.status : "todo";
                return (
                  <li key={i} className={clsx("chip gap-1.5",
                    state === "done" && "border-ok/40 text-ok",
                    (state === "failed") && "border-danger/50 text-danger",
                    (state === "running" || state === "waiting" || state === "queued") && "chip-on")}>
                    <Icon size={13} /> {s.title}
                  </li>
                );
              })}
            </ol>
          )}
          {r.error && <div className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger">{r.error}</div>}
          {r.idea?.title && (
            <div className="rounded-xl border border-line p-3 text-sm">
              <div className="label">Идея</div>
              <div className="font-medium">{r.idea.title}</div>
              {r.idea.prompt && <div className="mt-1 text-xs text-muted">{r.idea.prompt}</div>}
            </div>
          )}
          <div>
            <div className="label">Журнал</div>
            <ul className="space-y-1.5 font-mono text-xs">
              {(r.log ?? []).map((l, i) => (
                <li key={i} className="flex gap-3">
                  <span className="shrink-0 text-muted">{new Date(l.at).toLocaleTimeString("ru", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
                  <span className={clsx(l.level === "error" && "text-danger", l.level === "warn" && "text-warn")}>{l.message}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Modal>
  );
}

export function RunRows({ runs, onOpen, showName }: { runs: ScRun[]; onOpen: (id: string) => void; showName?: boolean }) {
  if (!runs.length) return <div className="px-1 text-sm text-muted">Запусков ещё не было</div>;
  return (
    <div className="divide-y divide-line">
      {runs.map((r) => (
        <button key={r.id} onClick={() => onOpen(r.id)}
                className="flex w-full items-center gap-3 px-1 py-2.5 text-left text-sm transition hover:bg-surface-2/50">
          <span className={clsx("dot shrink-0", RUN_COLOR[r.status])} />
          <span className="w-24 shrink-0 text-muted">{RUN_LABEL[r.status]}</span>
          <span className="min-w-0 flex-1 truncate">
            {showName && <span className="text-muted">{r.scenario_name} · </span>}
            {r.title || r.error || "—"}
          </span>
          {r.cost > 0 && <span className="hidden text-muted sm:inline">{usd(r.cost)}</span>}
          <span className="shrink-0 text-xs text-muted">{fmtDate(r.created_at)}</span>
        </button>
      ))}
    </div>
  );
}

function ScenarioCard({ sc, i, onRun }: { sc: Scenario; i: number; onRun: (id: string) => void }) {
  const qc = useQueryClient();
  const [menu, setMenu] = useState(false);
  const navigate = useNavigate();
  const refresh = () => qc.invalidateQueries({ queryKey: ["scenarios"] });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api<Scenario>(`/api/scenarios/${sc.id}`, { method: "PATCH", json: { enabled } }),
    onSuccess: (d) => { refresh(); toast.success(d.enabled ? "Сценарий включён" : "Сценарий выключен"); },
    onError: err,
  });
  const run = useMutation({
    mutationFn: () => api<ScRun>(`/api/scenarios/${sc.id}/run`, { method: "POST", json: {} }),
    onSuccess: (r) => { refresh(); qc.invalidateQueries({ queryKey: ["scenario-runs"] }); onRun(r.id); },
    onError: err,
  });
  const dup = useMutation({
    mutationFn: () => api(`/api/scenarios/${sc.id}/duplicate`, { method: "POST" }),
    onSuccess: () => { refresh(); toast.success("Копия создана"); }, onError: err,
  });
  const del = useMutation({
    mutationFn: () => api(`/api/scenarios/${sc.id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success("Сценарий удалён"); }, onError: err,
  });
  const failed = sc.runs?.failed ?? 0;
  const done = sc.runs?.completed ?? 0;
  const needsInput = ["webhook", "rss"].includes(sc.trigger.type) ||
    sc.steps.some((s) => ["link_video", "ugc", "clips"].includes(s.type) && !s.config.url?.replace("{{trigger.link}}", ""));
  return (
    <motion.div layout className={clsx("card reveal relative flex min-w-0 flex-col gap-4 p-5", sc.enabled && "border-accent/30")} style={stagger(i)}>
      <div className="flex items-start gap-3">
        <Link to={`/scenarios/${sc.id}`} className="min-w-0 flex-1">
          <div className="truncate font-medium">{sc.name}</div>
          <div className="truncate text-sm text-muted">{triggerText(sc)}</div>
        </Link>
        <button type="button" title={sc.enabled ? "Выключить" : "Включить"} disabled={toggle.isPending}
                onClick={() => toggle.mutate(!sc.enabled)}
                className={clsx("mt-0.5 h-6 w-11 shrink-0 rounded-full p-0.5 transition", sc.enabled ? "bg-accent" : "bg-surface-2 ring-1 ring-line")}>
          <span className={clsx("block h-5 w-5 rounded-full bg-white transition", sc.enabled && "translate-x-5")} />
        </button>
      </div>
      <StepChain steps={sc.steps.map((s) => s.type)} trigger={sc.trigger.type} />
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        {sc.enabled && sc.next_run_at && <span>Следующий: {fmtDate(sc.next_run_at)}</span>}
        {sc.last_run_at && <span>Последний: {fmtDate(sc.last_run_at)}</span>}
        {done > 0 && <span className="text-ok">готово {done}</span>}
        {failed > 0 && <span className="text-danger">ошибок {failed}</span>}
        {!sc.enabled && <span>выключен</span>}
      </div>
      {sc.last_error && <div className="text-xs text-danger">{sc.last_error}</div>}
      <div className="flex items-center gap-2">
        <Link to={`/scenarios/${sc.id}`} className="btn btn-ghost flex-1">Настроить</Link>
        <button className="btn btn-ghost" disabled={run.isPending || !sc.steps.length}
                title={needsInput ? "Запустить сейчас (ссылку можно указать в настройках)" : "Запустить сейчас"}
                onClick={() => {
                  if (needsInput) {
                    navigate(`/scenarios/${sc.id}#run`);
                    return;
                  }
                  run.mutate();
                }}>
          <Play size={15} /> Запустить
        </button>
        <div className="relative">
          <button className="btn btn-quiet btn-icon" onClick={() => setMenu(!menu)} title="Ещё"><MoreHorizontal size={18} /></button>
          {menu && (
            <div className="card absolute bottom-11 right-0 z-10 w-44 p-1 text-sm" onMouseLeave={() => setMenu(false)}>
              <button className="flex w-full items-center gap-2 rounded-lg px-3 py-2 hover:bg-surface-2" onClick={() => { setMenu(false); dup.mutate(); }}>
                <Copy size={14} /> Копия
              </button>
              <button className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-danger hover:bg-surface-2"
                      onClick={() => { setMenu(false); if (confirm(`Удалить «${sc.name}»?`)) del.mutate(); }}>
                <Trash2 size={14} /> Удалить
              </button>
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}

export default function Scenarios() {
  const [gallery, setGallery] = useState(false);
  const [openRun, setOpenRun] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["scenarios"], queryFn: () => api<{ stopped: boolean; items: Scenario[] }>("/api/scenarios"),
                          refetchInterval: 30_000 });
  const runs = useQuery({
    queryKey: ["scenario-runs"], queryFn: () => api<ScRun[]>("/api/scenario-runs?limit=20"),
    refetchInterval: (q) => (q.state.data?.some((r) => ["queued", "running", "waiting"].includes(r.status)) ? 5000 : 30_000),
  });
  const items = list.data?.items ?? [];
  return (
    <div className="space-y-6">
      <PageHeader title="Сценарии" subtitle="Автопилот: событие или расписание → идея → ролик → одобрение в Telegram → публикация">
        <button className="btn btn-primary" onClick={() => setGallery(true)}><Plus size={16} /> Новый сценарий</button>
      </PageHeader>
      {list.data?.stopped && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          Включён «Стоп всё»: сценарии на паузе и не запускаются.
        </div>
      )}
      {list.isLoading ? <SkeletonRows count={3} /> : items.length === 0 ? (
        <EmptyState icon={Workflow} title="Сценариев пока нет"
                    text="Начните с «Утреннего автопилота»: каждое утро ИИ придумывает идею, Higgsfield делает ролик, вы одобряете его в Telegram.">
          <button className="btn btn-primary" onClick={() => setGallery(true)}><Plus size={16} /> Выбрать шаблон</button>
        </EmptyState>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((sc, i) => <ScenarioCard key={sc.id} sc={sc} i={i} onRun={setOpenRun} />)}
        </div>
      )}
      {items.length > 0 && (
        <section className="card reveal p-5" style={stagger(items.length)}>
          <div className="mb-3 font-medium">Последние запуски</div>
          {runs.data ? <RunRows runs={runs.data} onOpen={setOpenRun} showName /> : <SkeletonRows count={3} />}
        </section>
      )}
      <Templates open={gallery} onClose={() => setGallery(false)} />
      <RunDialog runId={openRun} onClose={() => setOpenRun(null)} />
    </div>
  );
}
