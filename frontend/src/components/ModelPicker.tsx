import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, Feather, Gauge, Loader2, Search, Sparkles, Zap } from "lucide-react";
import clsx from "clsx";
import { api } from "../lib/api";
import { curate, modelLabel, recommend, TIER_HINT, type ModelInfo, type Tier } from "../lib/llmModels";

const TIER_ICON: Record<Tier, typeof Sparkles> = { smart: Sparkles, balanced: Gauge, fast: Zap };

type Props = {
  provider: string;
  value: string;
  onChange: (v: string) => void;
  /** ключ задачи — от него зависит, какую модель советуем */
  task?: string;
  /** если поле пустое, сразу подставить рекомендуемую модель */
  autoPick?: boolean;
};

export function ModelPicker({ provider, value, onChange, task, autoPick = true }: Props) {
  const list = useQuery({
    queryKey: ["provider-models", provider], enabled: !!provider, retry: false, staleTime: 300_000,
    queryFn: () => api<string[]>(`/api/admin/llm/${provider}/models`),
  });
  const all = list.data ?? [];
  const curated = useMemo(() => curate(provider, all), [provider, all]);
  const rec = recommend(curated, task);

  // пустое поле (например, после смены ИИ) — подставляем рекомендуемую
  useEffect(() => {
    if (autoPick && !value && rec) onChange(rec.id);
  }, [autoPick, value, rec?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [q, setQ] = useState("");
  const [custom, setCustom] = useState("");
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; width: number; top?: number; bottom?: number; maxH: number }>();

  const place = () => {
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const below = window.innerHeight - r.bottom - 12;
    const above = r.top - 12;
    const width = Math.max(r.width, Math.min(380, window.innerWidth - 24));
    const left = Math.min(r.left, window.innerWidth - width - 12);
    if (below >= 320 || below >= above) setPos({ left, width, top: r.bottom + 6, maxH: Math.min(460, below) });
    else setPos({ left, width, bottom: window.innerHeight - r.top + 6, maxH: Math.min(460, above) });
  };
  useLayoutEffect(() => { if (open) place(); }, [open, showAll]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!pop.current?.contains(t) && !btn.current?.contains(t)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    const onMove = () => place();
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", onMove);
    window.addEventListener("scroll", onMove, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onMove);
      window.removeEventListener("scroll", onMove, true);
    };
  }, [open]);
  useEffect(() => { if (!open) { setShowAll(false); setQ(""); setCustom(""); } }, [open]);

  const pick = (id: string) => { onChange(id); setOpen(false); btn.current?.focus(); };
  const label = value ? modelLabel(provider, value) : null;
  const curatedSel = curated.find((c) => c.id === value);
  const filtered = all.filter((m) => m.toLowerCase().includes(q.trim().toLowerCase()));

  if (list.isError) {
    return <div className="input flex items-center text-muted">Сначала добавьте ключ во вкладке «Ключи»</div>;
  }

  return (
    <>
      <button ref={btn} type="button" className="input flex min-h-[42px] items-center gap-2 text-left" aria-haspopup="listbox" aria-expanded={open}
              onClick={() => setOpen((o) => !o)}>
        <span className="min-w-0 flex-1">
          {value ? (
            <span className="flex flex-wrap items-baseline gap-x-2">
              <span className="truncate font-medium">{label ?? value}</span>
              {label && <span className="truncate text-xs text-muted">{value}</span>}
              {rec?.id === value && <Badge>Рекомендуем</Badge>}
            </span>
          ) : (
            <span className="text-muted">{list.isLoading ? "Загружаю список…" : "Выберите модель"}</span>
          )}
          {curatedSel && <span className="block text-xs text-muted">{TIER_HINT[curatedSel.tier]}</span>}
        </span>
        {list.isLoading ? <Loader2 size={16} className="shrink-0 animate-spin text-muted" /> : <ChevronDown size={16} className={clsx("shrink-0 text-muted transition-transform", open && "rotate-180")} />}
      </button>

      {open && pos && createPortal(
        <div ref={pop} role="listbox"
             className="card fixed z-[100] flex flex-col overflow-hidden p-1.5 shadow-2xl"
             style={{ left: pos.left, width: pos.width, top: pos.top, bottom: pos.bottom, maxHeight: pos.maxH }}>
          <div className="min-h-0 overflow-y-auto">
            {curated.length > 0 && (
              <>
                <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wide text-muted">Подходящие модели</div>
                {curated.map((m) => <Option key={m.id} m={m} selected={m.id === value} recommended={m.id === rec?.id} onPick={pick} />)}
              </>
            )}
            {curated.length === 0 && !list.isLoading && (
              <div className="px-2.5 py-2 text-sm text-muted">Не нашёл знакомых моделей — выберите из полного списка ниже.</div>
            )}

            <div className="mx-1 my-1.5 border-t border-line" />
            {!showAll ? (
              <button type="button" className="w-full rounded-lg px-2.5 py-2 text-left text-sm text-muted hover:bg-surface-2 hover:text-main"
                      onClick={() => setShowAll(true)}>
                Показать все модели ({all.length})
              </button>
            ) : (
              <div className="space-y-1 px-1 pb-1">
                <div className="relative">
                  <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
                  <input autoFocus className="input !py-1.5 pl-8 text-sm" placeholder="Поиск по названию" value={q} onChange={(e) => setQ(e.target.value)} />
                </div>
                <p className="px-1.5 text-xs text-muted">Здесь есть модели для картинок, озвучки и тестовые версии — для текста они могут не работать.</p>
                <div className="max-h-56 overflow-y-auto">
                  {filtered.map((id) => (
                    <button key={id} type="button" onClick={() => pick(id)}
                            className={clsx("flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm hover:bg-surface-2", id === value && "text-[var(--accent-text)]")}>
                      <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{id}</span>
                      {id === value && <Check size={14} />}
                    </button>
                  ))}
                  {filtered.length === 0 && <div className="px-2.5 py-1.5 text-sm text-muted">Ничего не найдено</div>}
                </div>
              </div>
            )}

            <div className="mx-1 my-1.5 border-t border-line" />
            <form className="flex gap-1.5 px-1 pb-1" onSubmit={(e) => { e.preventDefault(); if (custom.trim()) pick(custom.trim()); }}>
              <input className="input !py-1.5 text-sm" placeholder="Или впишите id модели вручную" value={custom} onChange={(e) => setCustom(e.target.value)} />
              <button className="btn btn-ghost !py-1.5 text-sm" disabled={!custom.trim()}>OK</button>
            </form>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}

function Badge({ children }: { children: string }) {
  return <span className="shrink-0 rounded-full bg-[color-mix(in_oklab,var(--color-accent)_16%,transparent)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-text)]">{children}</span>;
}

function Option({ m, selected, recommended, onPick }: { m: ModelInfo; selected: boolean; recommended: boolean; onPick: (id: string) => void }) {
  const Icon = TIER_ICON[m.tier] ?? Feather;
  return (
    <button type="button" role="option" aria-selected={selected} onClick={() => onPick(m.id)}
            className={clsx("flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-surface-2", selected && "bg-surface-2")}>
      <span className={clsx("mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg bg-surface-3", recommended ? "text-[var(--accent-text)]" : "text-muted")}>
        <Icon size={15} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-medium">{m.label}</span>
          {recommended && <Badge>Рекомендуем</Badge>}
        </span>
        <span className="block text-xs text-muted">{TIER_HINT[m.tier]}</span>
        <span className="block truncate font-mono text-[11px] text-muted opacity-70">{m.id}</span>
      </span>
      {selected && <Check size={16} className="mt-1 shrink-0 text-[var(--accent-text)]" />}
    </button>
  );
}
