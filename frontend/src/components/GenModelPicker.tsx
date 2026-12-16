import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { toast } from "sonner";
import { Check, ChevronDown, Clapperboard, Crown, ImagePlus, Layers, Loader2, Search, Sparkles, Volume2, X, Zap } from "lucide-react";
import { upload, type ModelSummary } from "../lib/api";
import {
  BADGE, extraModes, familyPrice, groupFamilies, matches, MODE_NAME, pickVariant, priceText, TIER_HINT, tierName,
  type Family, type Mode,
} from "../lib/genModels";

const BADGE_ICON: Record<string, typeof Sparkles> = {
  [BADGE.rec]: Sparkles, [BADGE.best]: Crown, [BADGE.cheap]: Zap, [BADGE.sound]: Volume2,
};

function Badge({ children }: { children: string }) {
  return (
    <span className="shrink-0 rounded-full bg-[color-mix(in_oklab,var(--color-accent)_16%,transparent)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-text)]">
      {children}
    </span>
  );
}

function FamilyRow({ f, selected, onPick }: { f: Family; selected: boolean; onPick: () => void }) {
  const Icon = (f.info.badge && BADGE_ICON[f.info.badge]) || Clapperboard;
  const price = familyPrice(f);
  return (
    <button type="button" role="option" aria-selected={selected} onClick={onPick}
            className={clsx("flex w-full items-start gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-surface-2",
              selected && "bg-surface-2")}>
      <span className={clsx("mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-surface-3",
        f.info.badge ? "text-[var(--accent-text)]" : "text-muted")}>
        <Icon size={16} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-medium">{f.name}</span>
          {f.info.badge && <Badge>{f.info.badge}</Badge>}
        </span>
        {f.info.desc && <span className="block text-xs text-muted">{f.info.desc}</span>}
        <span className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] text-muted opacity-80">
          {f.tiers.length > 1 && <span>{f.tiers.map(tierName).join(" · ")}</span>}
          {price && <span className="text-main opacity-90">{price}</span>}
        </span>
      </span>
      {selected && <Check size={16} className="mt-1 shrink-0 text-[var(--accent-text)]" />}
    </button>
  );
}

/** Выбор модели генерации: семейства вместо плоского списка вариантов. */
export function GenModelPicker({ models, value, onChange, hasImage }: {
  models: ModelSummary[]; value: string; onChange: (id: string) => void; hasImage: boolean;
}) {
  const families = useMemo(() => groupFamilies(models), [models]);
  const current = families.find((f) => f.variants.some((v) => v.m.endpoint_id === value));
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<"video" | "image">(current?.category ?? "video");
  const [showAll, setShowAll] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => { if (open && current) setCat(current.category); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) { setQ(""); setShowAll(false); return; }
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  const inCat = families.filter((f) => f.category === cat);
  const searching = !!q.trim();
  const found = inCat.filter((f) => matches(f, q));
  const featured = inCat.filter((f) => f.featured);
  // если в каталоге нет знакомых моделей — сразу показываем всё
  const top = searching ? found : featured.length ? featured : inCat;
  const rest = searching || !featured.length ? [] : inCat.filter((f) => !f.featured);

  const pick = (f: Family) => {
    onChange(pickVariant(f, { hasImage }).m.endpoint_id);
    setOpen(false);
  };

  return (
    <div className="relative" ref={box}>
      <button type="button" className="chip chip-on" onClick={() => setOpen(!open)} aria-haspopup="listbox" aria-expanded={open}>
        <Layers size={13} /> {current ? current.name : "Выберите модель"}
        <ChevronDown size={14} className={clsx("transition-transform", open && "rotate-180")} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: -6, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: -6, scale: 0.98 }} transition={{ duration: 0.18 }}
                      className="card absolute left-0 top-10 z-40 flex max-h-[70vh] w-[min(92vw,480px)] origin-top-left flex-col overflow-hidden !shadow-2xl">
            <div className="flex items-center gap-2 border-b border-line p-3">
              <Search size={16} className="text-muted" />
              <input autoFocus className="min-w-0 flex-1 bg-transparent text-sm outline-none" placeholder="Поиск модели"
                     value={q} onChange={(e) => setQ(e.target.value)} />
              <button type="button" className={clsx("chip", cat === "video" && "chip-on")} onClick={() => setCat("video")}>Видео</button>
              <button type="button" className={clsx("chip", cat === "image" && "chip-on")} onClick={() => setCat("image")}>Картинки</button>
              <button type="button" onClick={() => setOpen(false)} className="text-muted" aria-label="Закрыть"><X size={16} /></button>
            </div>
            <div role="listbox" className="min-h-0 overflow-y-auto p-1.5">
              {!searching && featured.length > 0 && (
                <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wide text-muted">Популярные</div>
              )}
              {top.map((f) => <FamilyRow key={f.key} f={f} selected={f === current} onPick={() => pick(f)} />)}
              {searching && !found.length && <div className="p-4 text-sm text-muted">Ничего не найдено</div>}
              {rest.length > 0 && (
                <>
                  <div className="mx-1 my-1.5 border-t border-line" />
                  {!showAll ? (
                    <button type="button" className="w-full rounded-lg px-2.5 py-2 text-left text-sm text-muted hover:bg-surface-2 hover:text-main"
                            onClick={() => setShowAll(true)}>
                      Показать все модели ({inCat.length})
                    </button>
                  ) : (
                    <>
                      <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wide text-muted">Остальные</div>
                      {rest.map((f) => <FamilyRow key={f.key} f={f} selected={f === current} onPick={() => pick(f)} />)}
                    </>
                  )}
                </>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/** Качество (Turbo / Standard / Pro / 4K), особые режимы и стартовый кадр — под выбранной моделью. */
export function GenModelOptions({ models, value, onChange, startImage, onStartImage }: {
  models: ModelSummary[]; value: string; onChange: (id: string) => void;
  startImage: string; onStartImage: (url: string) => void;
}) {
  const families = useMemo(() => groupFamilies(models), [models]);
  const fam = families.find((f) => f.variants.some((v) => v.m.endpoint_id === value));
  const cur = fam?.variants.find((v) => v.m.endpoint_id === value);
  const [busy, setBusy] = useState(false);
  if (!fam || !cur) return null;

  const extras = extraModes(fam);
  const isExtra = cur.mode !== "text" && cur.mode !== "image";
  // уровни качества, доступные в текущем режиме
  const modeVariants = fam.variants.filter((v) => (isExtra ? v.mode === cur.mode : v.mode === "text" || v.mode === "image"));
  const tiers = fam.tiers.filter((t) => modeVariants.some((v) => v.tier === t));
  const canImage = !isExtra && fam.modes.includes("image") && fam.category === "video";
  const go = (want: { tier?: string; mode?: Mode; hasImage?: boolean }) =>
    onChange(pickVariant(fam, { tier: cur.tier, mode: cur.mode, hasImage: !!startImage || cur.mode === "image", ...want }).m.endpoint_id);

  async function addImage(files: FileList | null) {
    const file = files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const { url } = await upload(file);
      onStartImage(url);
      go({ hasImage: true });
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (tiers.length < 2 && fam.modes.length < 2 && !canImage) return null;

  return (
    <>
      {tiers.length > 1 && (
        <div className="flex items-center gap-0.5 rounded-full border border-line bg-surface-2 p-0.5" title="Качество">
          {tiers.map((t) => {
            const v = modeVariants.find((x) => x.tier === t && x.mode === cur.mode) ?? modeVariants.find((x) => x.tier === t);
            const price = v && priceText(v.m);
            return (
              <button key={t} type="button" onClick={() => go({ tier: t })}
                      title={[TIER_HINT[t.toLowerCase()], price].filter(Boolean).join(" · ")}
                      className={clsx("relative h-6 rounded-full px-2.5 text-xs transition-colors", cur.tier === t ? "text-white" : "text-muted hover:text-main")}>
                {cur.tier === t && <motion.span layoutId="gen-tier" className="absolute inset-0 rounded-full bg-accent" transition={{ type: "spring", stiffness: 500, damping: 35 }} />}
                <span className="relative">{tierName(t)}</span>
              </button>
            );
          })}
        </div>
      )}
      {extras.length > 0 && fam.modes.length > 1 && (
        <select className="chip !py-1 outline-none" value={isExtra ? cur.mode : ""} title="Режим модели"
                onChange={(e) => go({ mode: (e.target.value || undefined) as Mode | undefined, tier: cur.tier })}>
          {(fam.modes.includes("text") || fam.modes.includes("image")) && <option value="">Обычный режим</option>}
          {extras.map((m) => <option key={m} value={m}>{MODE_NAME[m]}</option>)}
        </select>
      )}
      {canImage && (startImage ? (
        <span className="chip chip-on !py-0.5 !pl-0.5">
          <img src={startImage} className="size-6 rounded-full object-cover" alt="" />
          Из картинки
          <button type="button" aria-label="Убрать картинку" onClick={() => { onStartImage(""); go({ hasImage: false }); }}>
            <X size={13} />
          </button>
        </span>
      ) : (
        <label className="chip" title="Ролик начнётся с этой картинки — модель сама переключится в режим «из картинки»">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <ImagePlus size={13} />} Добавить кадр
          <input type="file" accept="image/*" className="hidden" onChange={(e) => { addImage(e.target.files); e.target.value = ""; }} />
        </label>
      ))}
    </>
  );
}
