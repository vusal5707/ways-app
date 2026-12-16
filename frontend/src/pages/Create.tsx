import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, ChevronDown, Layers, Lightbulb, Loader2, RotateCcw, Save, Search, SlidersHorizontal, Sparkles, Tag, Wand2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { toast } from "sonner";
import { Link, useSearchParams } from "react-router-dom";
import { ACTIVE, api, usd, type Generation, type Me, type ModelFull, type ModelSummary } from "../lib/api";
import SchemaForm, { Field, QUICK, label, type Values } from "../components/SchemaForm";
import GenCard from "../components/GenCard";
import { EmptyState, Skeleton, Logo } from "../components/ui";

type Preset = { id: number; name: string; endpoint_id: string; params: Values };

function ModelPicker({ models, value, onChange }: { models: ModelSummary[]; value: string; onChange: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<"video" | "image">("video");
  const current = models.find((m) => m.endpoint_id === value);
  const filtered = models.filter((m) => m.category === cat &&
    (m.title + m.family_name + m.endpoint_id).toLowerCase().includes(q.toLowerCase()));
  const groups = filtered.reduce<Record<string, ModelSummary[]>>((acc, m) => {
    (acc[m.family_name || m.family] ??= []).push(m);
    return acc;
  }, {});

  return (
    <div className="relative">
      <button type="button" className="chip chip-on" onClick={() => setOpen(!open)}>
        <Layers size={13} /> {current ? current.title : "Выберите модель"}
        <ChevronDown size={14} className={clsx("transition-transform", open && "rotate-180")} />
      </button>
      <AnimatePresence>
      {open && (
        <motion.div initial={{ opacity: 0, y: -6, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: -6, scale: 0.98 }} transition={{ duration: 0.18 }}
                    className="card absolute left-0 top-10 z-40 max-h-[70vh] w-[min(92vw,480px)] origin-top-left overflow-hidden !shadow-2xl">
          <div className="flex items-center gap-2 border-b border-line p-3">
            <Search size={16} className="text-muted" />
            <input autoFocus className="flex-1 bg-transparent text-sm outline-none" placeholder="Поиск модели"
                   value={q} onChange={(e) => setQ(e.target.value)} />
            <button className={clsx("chip", cat === "video" && "chip-on")} onClick={() => setCat("video")}>Видео</button>
            <button className={clsx("chip", cat === "image" && "chip-on")} onClick={() => setCat("image")}>Картинки</button>
            <button onClick={() => setOpen(false)} className="text-muted"><X size={16} /></button>
          </div>
          <div className="max-h-[55vh] overflow-y-auto p-2">
            {Object.entries(groups).map(([family, items]) => (
              <div key={family} className="mb-2">
                <div className="px-2 py-1 text-xs font-medium text-muted">{family}</div>
                {items.map((m) => (
                  <button key={m.endpoint_id}
                          className={clsx("block w-full rounded-lg px-3 py-2 text-left text-sm transition-colors hover:bg-surface-2",
                            m.endpoint_id === value && "bg-accent/15 text-accent-strong")}
                          onClick={() => { onChange(m.endpoint_id); setOpen(false); }}>
                    <div>{m.title.replace(`${family} — `, "")}</div>
                    <div className="text-xs text-muted">
                      {m.price_per_second !== null ? `${usd(m.price_per_second)}/с` : m.price_per_run !== null ? `${usd(m.price_per_run)} за запуск` : "цена не задана"}
                    </div>
                  </button>
                ))}
              </div>
            ))}
            {!filtered.length && <div className="p-4 text-sm text-muted">Ничего не найдено</div>}
          </div>
        </motion.div>
      )}
      </AnimatePresence>
    </div>
  );
}

export default function Create({ me }: { me: Me }) {
  const qc = useQueryClient();
  const models = useQuery({ queryKey: ["models"], queryFn: () => api<ModelSummary[]>("/api/models") });
  const presets = useQuery({ queryKey: ["presets"], queryFn: () => api<Preset[]>("/api/presets") });
  const [endpoint, setEndpoint] = useState(() => localStorage.getItem("ways:model") ?? "");
  const [values, setValues] = useState<Values>({});
  const [search, setSearch] = useSearchParams();
  // идея со страницы «Тренды» приходит как ?prompt=
  const [prompt, setPrompt] = useState(() => search.get("prompt") ?? "");
  useEffect(() => { if (search.get("prompt")) setSearch({}, { replace: true }); }, [search, setSearch]);
  const [advanced, setAdvanced] = useState(false);
  const [variants, setVariants] = useState(1);
  const [aiLabel, setAiLabel] = useState(me.prefs.ai_label);
  const [presetName, setPresetName] = useState("");

  useEffect(() => {
    if (!endpoint && models.data?.length) setEndpoint(models.data.find((m) => m.category === "video")?.endpoint_id ?? models.data[0].endpoint_id);
  }, [models.data, endpoint]);
  useEffect(() => { if (endpoint) localStorage.setItem("ways:model", endpoint); }, [endpoint]);

  const model = useQuery({
    queryKey: ["model", endpoint], enabled: !!endpoint,
    queryFn: () => api<ModelFull>(`/api/models/${endpoint}`),
  });
  const schema = model.data?.input_schema ?? {};
  const props = schema.properties ?? {};
  const hasPrompt = "prompt" in props || !Object.keys(props).length;
  const params = useMemo(() => ({ ...values, ...(hasPrompt && prompt ? { prompt } : {}) }), [values, prompt, hasPrompt]);

  const estimate = useQuery({
    queryKey: ["estimate", endpoint, params], enabled: !!endpoint,
    queryFn: () => api<{ cost: number; price_known: boolean; budget_error: string | null }>(
      "/api/estimate", { method: "POST", json: { endpoint_id: endpoint, params } }),
  });

  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<{ items: Generation[] }>("/api/generations?per_page=12"),
    refetchInterval: (q) => (q.state.data?.items.some((g) => ACTIVE.has(g.status)) ? 4000 : 20000),
  });

  const improve = useMutation({
    mutationFn: () => api<{ prompt: string; provider: string; model: string; used_fallback: boolean }>(
      "/api/ai/improve-prompt", { method: "POST", json: { idea: prompt, endpoint_id: endpoint } }),
    onSuccess: (r) => {
      setPrompt(r.prompt);
      toast.success(`Промпт улучшен (${r.model}${r.used_fallback ? ", запасная модель" : ""})`);
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const generate = useMutation({
    mutationFn: () => api<Generation[]>("/api/generations", {
      method: "POST", json: { endpoint_id: endpoint, params, ai_label: aiLabel, variants, preset_name: presetName },
    }),
    onSuccess: (gens) => {
      toast.success(gens.length > 1 ? `Запущено вариантов: ${gens.length}` : "Генерация запущена");
      qc.invalidateQueries({ queryKey: ["queue"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const savePreset = useMutation({
    mutationFn: (name: string) => api<Preset>("/api/presets", { method: "POST", json: { name, endpoint_id: endpoint, params: values } }),
    onSuccess: (p) => { toast.success(`Пресет «${p.name}» сохранён`); qc.invalidateQueries({ queryKey: ["presets"] }); },
    onError: (e) => toast.error((e as Error).message),
  });

  function applyPreset(p: Preset) {
    setEndpoint(p.endpoint_id);
    setValues(p.params);
    setPresetName(p.name);
  }

  function changeModel(id: string) {
    setEndpoint(id);
    setValues({});
    setPresetName("");
  }

  if (models.isSuccess && !models.data.length) {
    return (
      <div className="mx-auto max-w-lg">
        <EmptyState icon={Layers} title="Каталог моделей пуст"
                    text="Обновите каталог Higgsfield в админке — модели и их параметры подтянутся автоматически.">
          {me.role === "owner" && <Link className="btn btn-primary" to="/admin/catalog">Открыть каталог</Link>}
        </EmptyState>
      </div>
    );
  }

  const quick = QUICK.filter((n) => n in props);
  const est = estimate.data;
  const canSend = !!endpoint && !generate.isPending && (!hasPrompt || !!prompt.trim());

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_340px]">
      <div className="min-w-0 space-y-5">
        <div className="pt-2 text-center md:pt-6">
          <div className="mx-auto mb-4 w-fit"><Logo size={44} /></div>
          <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">Что снимаем сегодня?</h1>
          <p className="mt-1 text-sm text-muted">Опишите идею своими словами — ИИ доработает промпт под модель</p>
        </div>

        {/* поле ввода в стиле чата */}
        <div className="card composer relative !rounded-3xl p-3 md:p-4">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            {models.data ? <ModelPicker models={models.data} value={endpoint} onChange={changeModel} /> : <Skeleton className="h-7 w-40 !rounded-full" />}
            {presets.data?.filter((p) => p.endpoint_id === endpoint || !endpoint).slice(0, 6).map((p) => (
              <button key={p.id} className={clsx("chip", presetName === p.name && "chip-on")} onClick={() => applyPreset(p)}>
                <Tag size={12} /> {p.name}
              </button>
            ))}
          </div>
          {hasPrompt && (
            <textarea
              className="min-h-28 w-full resize-none bg-transparent px-1 py-2 text-[17px] leading-relaxed outline-none placeholder:text-muted md:min-h-32"
              placeholder="Например: неоновый город ночью, дрон пролетает между небоскрёбами, дождь, отражения…"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && canSend) generate.mutate(); }}
            />
          )}
          {!!quick.length && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-1 pt-3">
              {quick.map((name) => (
                <div key={name} className="flex items-center gap-1.5">
                  <span className="text-xs text-muted">{label(name, props[name])}</span>
                  <div className="max-w-[420px]">
                    <Field name={name} schema={props[name]} value={values[name]} onChange={(v) => setValues({ ...values, [name]: v })} />
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-2 px-1">
            {hasPrompt && (
              <button className="chip" disabled={!prompt.trim() || improve.isPending} onClick={() => improve.mutate()}
                      title="ИИ перепишет идею в подробный промпт под выбранную модель">
                {improve.isPending ? <Loader2 size={14} className="animate-spin" /> : <Wand2 size={14} className="text-accent-strong" />} Улучшить промпт
              </button>
            )}
            <button className={clsx("chip", advanced && "chip-on")} onClick={() => setAdvanced(!advanced)}>
              <SlidersHorizontal size={13} /> Параметры
            </button>
            <div className="flex items-center gap-1 rounded-full border border-line bg-surface-2 p-0.5" title="Сколько вариантов сделать">
              {[1, 2, 3, 4].map((n) => (
                <button key={n} onClick={() => setVariants(n)}
                        className={clsx("relative h-6 w-7 rounded-full text-xs transition-colors", variants === n ? "text-white" : "text-muted hover:text-main")}>
                  {variants === n && <motion.span layoutId="variants" className="absolute inset-0 rounded-full bg-accent" transition={{ type: "spring", stiffness: 500, damping: 35 }} />}
                  <span className="relative">×{n}</span>
                </button>
              ))}
            </div>
            <button className={clsx("chip", aiLabel && "chip-on")} onClick={() => setAiLabel(!aiLabel)}
                    title="Отметка «Создано ИИ» при публикации">
              Метка ИИ {aiLabel ? "вкл" : "выкл"}
            </button>
            <div className="ml-auto flex items-center gap-3">
            <div className="text-right text-sm tabular-nums">
              {est && (est.price_known ? <span>≈ {usd(est.cost * variants)}</span> : <span className="text-xs text-muted">цена не задана</span>)}
              {est?.budget_error && <div className="text-xs text-danger">{est.budget_error}</div>}
            </div>
            <span className="kbd hidden md:inline">Ctrl ↵</span>
            <button className={clsx("grid h-10 w-10 place-items-center rounded-full text-white transition active:scale-95 disabled:opacity-40",
                                   canSend && "hover:shadow-[0_0_24px_rgba(139,92,246,.7)]")}
                    style={{ background: "linear-gradient(135deg,#a78bfa,#7c3aed 60%,#d946ef)" }}
                    disabled={!canSend} onClick={() => generate.mutate()} title="Создать">
              {generate.isPending ? <Loader2 size={18} className="animate-spin" /> : <ArrowUp size={18} />}
            </button>
            </div>
          </div>
        </div>

        <AnimatePresence initial={false}>
          {advanced && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }} className="overflow-hidden">
              <div className="card space-y-4 p-4 md:p-5">
                <div className="flex items-center justify-between">
                  <div className="text-sm font-medium">Все параметры модели</div>
                  <button className="btn btn-quiet btn-icon" onClick={() => setAdvanced(false)}><X size={16} /></button>
                </div>
                {model.data ? <SchemaForm schema={schema} values={values} onChange={setValues} skip={["prompt", ...quick]} />
                  : <div className="space-y-3"><Skeleton className="h-10" /><Skeleton className="h-10" /></div>}
                {!!model.data?.usage_notes.length && (
                  <details className="text-xs text-muted">
                    <summary className="cursor-pointer">Особенности модели</summary>
                    <ul className="mt-2 list-disc space-y-1 pl-5">{model.data.usage_notes.map((n) => <li key={n}>{n}</li>)}</ul>
                  </details>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <button className="btn btn-ghost" onClick={() => {
                    const name = window.prompt("Название пресета, например «неон 9:16»");
                    if (name?.trim()) savePreset.mutate(name.trim());
                  }}>
                    <Save size={16} /> Сохранить как пресет
                  </button>
                  <button className="btn btn-quiet" onClick={() => { setValues({}); setPresetName(""); }}><RotateCcw size={14} /> Сбросить</button>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {hasPrompt && !prompt && (
          <div className="flex flex-wrap justify-center gap-2">
            {IDEAS.map((idea, i) => (
              <button key={idea} className="chip reveal text-muted hover:text-main" style={{ "--i": i } as React.CSSProperties}
                      onClick={() => setPrompt(idea)}>
                <Lightbulb size={12} className="text-accent-strong" /> {idea}
              </button>
            ))}
          </div>
        )}
      </div>

      <aside className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="text-sm font-medium">Очередь</div>
          <Link to="/library" className="text-xs text-muted hover:text-main">Вся библиотека →</Link>
        </div>
        {!queue.data && [0, 1, 2].map((i) => <Skeleton key={i} className="h-40 !rounded-2xl" />)}
        {queue.data?.items.map((g, i) => <GenCard key={g.id} gen={g} i={i} />)}
        {queue.data && !queue.data.items.length && (
          <EmptyState icon={Sparkles} title="Здесь появятся ваши ролики" text="Прогресс генерации будет виден прямо тут." />
        )}
      </aside>
    </div>
  );
}

const IDEAS = [
  "Кофе наливают в чашку, макро, утренний свет",
  "Неоновый город ночью, пролёт дрона",
  "Кроссовок крутится в воздухе, студийный фон",
  "Волны разбиваются о скалы на закате",
];
