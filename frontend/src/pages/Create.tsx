import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Loader2, Save, Search, Sparkles, Wand2, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import { ACTIVE, api, usd, type Generation, type Me, type ModelFull, type ModelSummary } from "../lib/api";
import SchemaForm, { Field, QUICK, label, type Values } from "../components/SchemaForm";
import GenCard from "../components/GenCard";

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
        {current ? current.title : "Выберите модель"} <ChevronDown size={14} />
      </button>
      {open && (
        <div className="card absolute left-0 top-10 z-40 max-h-[70vh] w-[min(92vw,480px)] overflow-hidden shadow-2xl">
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
                          className={clsx("block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-surface-2",
                            m.endpoint_id === value && "bg-accent/15")}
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
        </div>
      )}
    </div>
  );
}

export default function Create({ me }: { me: Me }) {
  const qc = useQueryClient();
  const models = useQuery({ queryKey: ["models"], queryFn: () => api<ModelSummary[]>("/api/models") });
  const presets = useQuery({ queryKey: ["presets"], queryFn: () => api<Preset[]>("/api/presets") });
  const [endpoint, setEndpoint] = useState(() => localStorage.getItem("ways:model") ?? "");
  const [values, setValues] = useState<Values>({});
  const [prompt, setPrompt] = useState("");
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
      <div className="card mx-auto max-w-lg p-8 text-center">
        <div className="mb-2 text-lg font-medium">Каталог моделей пуст</div>
        <p className="mb-4 text-sm text-muted">Обновите каталог Higgsfield в админке — модели и их параметры подтянутся автоматически.</p>
        {me.role === "owner" && <Link className="btn btn-primary" to="/admin/catalog">Открыть каталог</Link>}
      </div>
    );
  }

  const quick = QUICK.filter((n) => n in props);
  const est = estimate.data;

  return (
    <div className="mx-auto grid max-w-7xl gap-6 lg:grid-cols-[1fr_340px]">
      <div className="space-y-4">
        <div className="card p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            {models.data && <ModelPicker models={models.data} value={endpoint} onChange={changeModel} />}
            {presets.data?.filter((p) => p.endpoint_id === endpoint || !endpoint).slice(0, 6).map((p) => (
              <button key={p.id} className={clsx("chip", presetName === p.name && "chip-on")} onClick={() => applyPreset(p)}>
                {p.name}
              </button>
            ))}
          </div>
          {hasPrompt && (
            <textarea
              className="min-h-32 w-full resize-y bg-transparent text-lg outline-none placeholder:text-muted"
              placeholder="Опишите ролик: что в кадре, действие, камера, свет, настроение…"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) generate.mutate(); }}
            />
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {hasPrompt && (
              <button className="chip" disabled={!prompt.trim() || improve.isPending} onClick={() => improve.mutate()}
                      title="ИИ перепишет идею в подробный промпт под выбранную модель">
                {improve.isPending ? <Loader2 size={14} className="animate-spin" /> : <Wand2 size={14} />} Улучшить промпт
              </button>
            )}
            {quick.map((name) => (
              <div key={name} className="flex items-center gap-1.5">
                <span className="text-xs text-muted">{label(name, props[name])}:</span>
                <div className="max-w-[420px]">
                  <Field name={name} schema={props[name]} value={values[name]} onChange={(v) => setValues({ ...values, [name]: v })} />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <button className="flex w-full items-center justify-between p-4 text-sm" onClick={() => setAdvanced(!advanced)}>
            <span>Все параметры модели</span>
            <ChevronDown size={16} className={clsx("transition", advanced && "rotate-180")} />
          </button>
          {advanced && (
            <div className="space-y-4 border-t border-line p-4">
              {model.data && <SchemaForm schema={schema} values={values} onChange={setValues} skip={["prompt", ...quick]} />}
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
                <button className="btn btn-ghost" onClick={() => { setValues({}); setPresetName(""); }}>Сбросить</button>
              </div>
            </div>
          )}
        </div>

        <div className="card flex flex-wrap items-center gap-3 p-4">
          <div className="flex items-center gap-1.5">
            <span className="text-xs text-muted">Вариантов:</span>
            {[1, 2, 3, 4].map((n) => (
              <button key={n} className={clsx("chip !px-3", variants === n && "chip-on")} onClick={() => setVariants(n)}>{n}</button>
            ))}
          </div>
          <button className={clsx("chip", aiLabel && "chip-on")} onClick={() => setAiLabel(!aiLabel)}
                  title="Отметка «Создано ИИ» при публикации">
            Метка ИИ: {aiLabel ? "вкл" : "выкл"}
          </button>
          <div className="flex-1" />
          <div className="text-right text-sm">
            {est && (est.price_known ? <span>≈ {usd(est.cost * variants)}</span> : <span className="text-muted">цена не задана</span>)}
            {est?.budget_error && <div className="text-xs text-danger">{est.budget_error}</div>}
          </div>
          <button className="btn btn-primary" disabled={!endpoint || generate.isPending || (hasPrompt && !prompt.trim())}
                  onClick={() => generate.mutate()}>
            {generate.isPending ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />} Создать
          </button>
        </div>
      </div>

      <aside className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="text-sm font-medium">Очередь</div>
          <Link to="/library" className="text-xs text-muted hover:text-main">Вся библиотека →</Link>
        </div>
        {queue.data?.items.map((g) => <GenCard key={g.id} gen={g} />)}
        {queue.data && !queue.data.items.length && <div className="card p-6 text-center text-sm text-muted">Здесь появятся ваши ролики</div>}
      </aside>
    </div>
  );
}
