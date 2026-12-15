/* Редактор сценария: холст (как в n8n) или список шагов, лимиты, ручной запуск и журнал. */
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowLeft, ArrowUp, Check, Gauge, List, Loader2, Play, Plus, Save, Spline, Trash2, Workflow, X,
} from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { AnimatePresence, motion } from "motion/react";
import { api, usd, type ModelSummary, type ScMeta, type ScRun, type ScStep, type Scenario } from "../lib/api";
import { PageHeader, Section, SkeletonRows, Toggle, stagger } from "../components/ui";
import { err, RunDialog, RunRows, STEP_ICON, TRIGGER_ICON, useScMeta } from "./Scenarios";
import { Field, STEP_DEFAULTS, STEP_HINT, StepForm, TriggerForm, VARS, type Models } from "../components/ScenarioForms";
import ScenarioCanvas, { isGraph } from "../components/ScenarioCanvas";

type Draft = Pick<Scenario, "name" | "description" | "trigger" | "steps" | "limits">;

function StepCard({ step, index, total, meta, models, onChange, onMove, onRemove, graph }: {
  step: ScStep; index: number; total: number; meta: ScMeta; models: Models; graph: boolean;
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
          {!graph && <>
            <button type="button" className="btn btn-quiet btn-icon" disabled={index === 0} onClick={() => onMove(-1)} title="Выше"><ArrowUp size={15} /></button>
            <button type="button" className="btn btn-quiet btn-icon" disabled={index === total - 1} onClick={() => onMove(1)} title="Ниже"><ArrowDown size={15} /></button>
          </>}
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
  const [view, setView] = useState<"canvas" | "list">(() => (window.matchMedia("(min-width: 768px)").matches ? "canvas" : "list"));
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

  if (sc.isError) return <div className="max-w-3xl"><PageHeader title="Сценарий не найден" /><Link className="btn btn-ghost" to="/scenarios"><ArrowLeft size={16} /> К сценариям</Link></div>;
  if (!loaded || !draft || !meta.data) return <div className="max-w-4xl"><SkeletonRows count={5} /></div>;
  const m = meta.data;
  const set = (p: Partial<Draft>) => setDraft({ ...draft, ...p });
  const setSteps = (steps: ScStep[]) => set({ steps });
  const graph = isGraph(draft);
  const removeFromList = (id: string) => setDraft({
    ...draft,
    trigger: draft.trigger.start === id ? { ...draft.trigger, start: null } : draft.trigger,
    steps: draft.steps.filter((x) => x.id !== id).map((x) => ({ ...x, ...(x.next === id ? { next: null } : {}), ...(x.else === id ? { else: null } : {}) })),
  });
  const addToList = (type: string) => {
    const step: ScStep = { id: Math.random().toString(36).slice(2, 10), type, config: { ...STEP_DEFAULTS[type] } };
    if (!graph) return setSteps([...draft.steps, step]);
    // в сценарии со связями новый шаг встаёт в конец основной цепочки
    const byId = new Map(draft.steps.map((x) => [x.id, x]));
    let tail = draft.trigger.start ? byId.get(draft.trigger.start) : undefined;
    for (let i = 0; tail?.next && byId.has(tail.next) && i < 50; i++) tail = byId.get(tail.next);
    setDraft({
      ...draft,
      trigger: draft.trigger.start ? draft.trigger : { ...draft.trigger, start: step.id },
      steps: [...draft.steps.map((x) => (tail && x.id === tail.id ? { ...x, next: step.id } : x)), { ...step, next: null }],
    });
  };
  const lastRun = loaded.recent_runs?.[0];
  const hasLlmStep = draft.steps.some((s) => s.type === "idea" || (s.type === "condition" && s.config.kind === "ai"));

  return (
    <div className={clsx("space-y-5 pb-20", view === "canvas" ? "" : "max-w-4xl")}>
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
        <textarea className="mt-1 w-full resize-none bg-transparent text-sm text-muted outline-none [field-sizing:content]" rows={1}
                  value={draft.description} placeholder="Описание"
                  onChange={(e) => set({ description: e.target.value.replace(/\n/g, " ") })} />
      </div>

      {hasLlmStep && !m.llm_ready && (
        <div className="rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
          Для идей и ИИ-условий нужен ключ Claude, GPT или Gemini — добавьте его в админке, раздел «Ключи».
        </div>
      )}

      <div className="flex items-center gap-2">
        <div className="inline-flex rounded-xl border border-line bg-surface-2/60 p-1">
          {([["canvas", Spline, "Холст"], ["list", List, "Список"]] as const).map(([v, Icon, label]) => (
            <button key={v} className={clsx("inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition",
              view === v ? "bg-surface text-main shadow" : "text-muted hover:text-main")} onClick={() => setView(v)}>
              <Icon size={14} /> {label}
            </button>
          ))}
        </div>
        {loaded.enabled && loaded.next_run_at && <span className="text-xs text-muted">Следующий запуск: {new Date(loaded.next_run_at).toLocaleString("ru")}</span>}
      </div>

      {view === "canvas" ? (
        <ScenarioCanvas value={{ trigger: draft.trigger, steps: draft.steps }} sc={loaded} meta={m} models={models} lastRun={lastRun}
                        onChange={(g) => set({ trigger: g.trigger, steps: g.steps })} />
      ) : (
      <>
      <Section icon={TRIGGER_ICON[draft.trigger.type] ?? Play} title="Когда запускать" i={0}
               >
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
                        onRemove={() => removeFromList(s.id)} graph={graph}
                        onMove={(d) => {
                          const next = [...draft.steps];
                          [next[i], next[i + d]] = [next[i + d], next[i]];
                          setSteps(next);
                        }} />
            </div>
          ))}
        </AnimatePresence>
        {draft.steps.length === 0 && <div className="card p-6 text-center text-sm text-muted">Добавьте первый шаг</div>}
        {graph && draft.steps.length > 1 && <p className="px-1 text-xs text-muted">Порядок и ветки «да / нет» задаются связями на холсте.</p>}
        {draft.steps.length < 40 && <AddStep meta={m} onAdd={addToList} />}
      </div>

      </>
      )}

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
        <div className="mx-auto flex max-w-7xl items-center gap-3">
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
