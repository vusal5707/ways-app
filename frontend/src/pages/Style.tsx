/* Мой стиль: логотип-водяной знак, цвета бренда и оформление субтитров. Применяется к роликам автоматически. */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Captions, Eye, ImagePlus, Loader2, Palette, RotateCcw, Save, Stamp, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import "@fontsource/montserrat/400.css";
import "@fontsource/montserrat/700.css";
import "@fontsource/roboto/400.css";
import "@fontsource/roboto/700.css";
import "@fontsource/open-sans/400.css";
import "@fontsource/open-sans/700.css";
import "@fontsource/pt-sans/400.css";
import "@fontsource/pt-sans/700.css";
import "@fontsource/bebas-neue/400.css";
import "@fontsource/comfortaa/400.css";
import "@fontsource/comfortaa/700.css";
import { api, type BrandStyle, type LogoPosition, type StyleConfig } from "../lib/api";
import { PageHeader, Section, Skeleton, Toggle } from "../components/ui";

type Sub = StyleConfig["subtitles"];
type Logo = StyleConfig["logo"];

const POSITIONS: LogoPosition[] = ["top-left", "top-center", "top-right", "center-left", "center", "center-right",
  "bottom-left", "bottom-center", "bottom-right"];
const SAMPLE = "Так будут выглядеть субтитры в ваших роликах".split(" ");

export default function StylePage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["style"], queryFn: () => api<BrandStyle>("/api/style") });
  const [cfg, setCfg] = useState<StyleConfig | null>(null);
  const saved = q.data?.config;
  useEffect(() => { if (saved && !cfg) setCfg(saved); }, [saved, cfg]);
  const dirty = !!cfg && !!saved && JSON.stringify(cfg) !== JSON.stringify(saved);

  const save = useMutation({
    mutationFn: () => api<BrandStyle>("/api/style", { method: "PUT", json: { config: cfg } }),
    onSuccess: (d) => { qc.setQueryData(["style"], d); setCfg(d.config); toast.success("Стиль сохранён: новые ролики будут в нём"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const fileRef = useRef<HTMLInputElement>(null);
  const logo = useMutation({
    mutationFn: async (file: File | null) => {
      if (!file) return api<BrandStyle>("/api/style/logo", { method: "DELETE" });
      const form = new FormData();
      form.append("file", file);
      return api<BrandStyle>("/api/style/logo", { method: "POST", body: form });
    },
    onSuccess: (d, file) => {
      qc.setQueryData(["style"], d);
      setCfg((c) => c && { ...c, logo: { ...c.logo, key: d.config.logo.key } });
      toast.success(file ? "Логотип загружен" : "Логотип удалён");
    },
    onError: (e) => toast.error((e as Error).message),
  });

  if (!cfg || !q.data) {
    return <div className="space-y-4"><PageHeader title="Мой стиль" /><Skeleton className="h-96" /></div>;
  }
  const setLogo = (p: Partial<Logo>) => setCfg({ ...cfg, logo: { ...cfg.logo, ...p } });
  const setSub = (p: Partial<Sub>) => setCfg({ ...cfg, subtitles: { ...cfg.subtitles, ...p } });
  const setColors = (p: Partial<StyleConfig["colors"]>) => setCfg({ ...cfg, colors: { ...cfg.colors, ...p } });
  const s = cfg.subtitles;
  const logoUrl = q.data.logo_url;

  return (
    <div className="space-y-4">
      <PageHeader title="Мой стиль" subtitle="Логотип, цвета и субтитры — ставятся на ролики сами">
        <button className="btn btn-quiet" disabled={!dirty} onClick={() => setCfg(saved!)} title="Отменить изменения">
          <RotateCcw size={16} /><span className="hidden sm:inline">Отменить</span>
        </button>
        <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />} Сохранить
        </button>
      </PageHeader>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="order-2 min-w-0 space-y-4 lg:order-1">
          <Section icon={Stamp} title="Логотип" i={0}
                   aside="Водяной знак поверх видео. Лучше PNG с прозрачным фоном.">
            <div className="flex flex-wrap items-center gap-3">
              <div className="checker grid h-20 w-32 place-items-center overflow-hidden rounded-xl border border-line">
                {logoUrl ? <img src={logoUrl} alt="Логотип" className="max-h-16 max-w-28 object-contain" />
                  : <ImagePlus size={22} className="text-muted" />}
              </div>
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-ghost" disabled={logo.isPending} onClick={() => fileRef.current?.click()}>
                  {logo.isPending ? <Loader2 size={16} className="animate-spin" /> : <ImagePlus size={16} />}
                  {logoUrl ? "Заменить" : "Загрузить"}
                </button>
                {logoUrl && (
                  <button className="btn btn-quiet" disabled={logo.isPending} onClick={() => logo.mutate(null)}>
                    <Trash2 size={16} /> Убрать
                  </button>
                )}
              </div>
              <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
                     onChange={(e) => { const f = e.target.files?.[0]; if (f) logo.mutate(f); e.target.value = ""; }} />
            </div>
            <div className={clsx("space-y-4", !logoUrl && "pointer-events-none opacity-50")}>
              <div className="grid gap-4 sm:grid-cols-[auto_1fr]">
                <div>
                  <span className="label">Где</span>
                  <div className="grid w-[132px] grid-cols-3 gap-1.5 rounded-xl border border-line bg-surface-2 p-1.5" style={{ aspectRatio: "9 / 12" }}>
                    {POSITIONS.map((p) => (
                      <button key={p} type="button" title={p} onClick={() => setLogo({ position: p })}
                              className={clsx("rounded-md transition", cfg.logo.position === p
                                ? "bg-accent shadow-[0_0_12px_-2px_rgba(139,92,246,.9)]" : "bg-surface-3 hover:bg-[var(--border-strong)]")} />
                    ))}
                  </div>
                </div>
                <div className="space-y-3">
                  <Slider label="Размер" value={cfg.logo.size} min={5} max={50} unit="%" onChange={(v) => setLogo({ size: v })} />
                  <Slider label="Прозрачность" value={cfg.logo.opacity} min={10} max={100} unit="%" onChange={(v) => setLogo({ opacity: v })} />
                  <Slider label="Отступ от края" value={cfg.logo.margin} min={0} max={20} unit="%" onChange={(v) => setLogo({ margin: v })} />
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Toggle on={cfg.logo.on_generations} onChange={(v) => setLogo({ on_generations: v })}
                        label="На обычных генерациях" hint="Ролики из «Создать» и сценариев" />
                <Toggle on={cfg.logo.on_studio} onChange={(v) => setLogo({ on_studio: v })}
                        label="На роликах студии" hint="Нарезка, UGC, видео из ссылки" />
              </div>
            </div>
          </Section>

          <Section icon={Palette} title="Цвета бренда" i={1} aside="Из них собираются субтитры и фон превью.">
            <div className="grid gap-3 sm:grid-cols-3">
              <ColorField label="Основной" value={cfg.colors.primary} onChange={(v) => setColors({ primary: v })} />
              <ColorField label="Акцент" value={cfg.colors.accent} onChange={(v) => setColors({ accent: v })} />
              <ColorField label="Текст" value={cfg.colors.text} onChange={(v) => setColors({ text: v })} />
            </div>
            <button className="btn btn-ghost" onClick={() => setSub({ color: cfg.colors.text, highlight: cfg.colors.accent, box_color: cfg.colors.primary })}>
              <Wand2 size={16} /> Покрасить субтитры в цвета бренда
            </button>
          </Section>

          <Section icon={Captions} title="Субтитры" i={2}
                   aside="Для нарезки, UGC и видео из ссылки — везде, где включены субтитры.">
            <div>
              <span className="label">Шрифт</span>
              <div className="flex flex-wrap gap-2">
                {q.data.fonts.map((f) => (
                  <button key={f} className={clsx("chip", s.font === f && "chip-on")} style={{ fontFamily: cssFont(f) }}
                          onClick={() => setSub({ font: f })}>{f}</button>
                ))}
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Slider label="Размер" value={s.size} min={40} max={160} onChange={(v) => setSub({ size: v })} />
              <div>
                <span className="label">Слов на экране</span>
                <div className="flex gap-1.5">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button key={n} className={clsx("chip min-w-9 justify-center", s.words === n && "chip-on")} onClick={() => setSub({ words: n })}>{n}</button>
                  ))}
                </div>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Toggle on={s.bold} onChange={(v) => setSub({ bold: v })} label="Жирный" />
              <Toggle on={s.uppercase} onChange={(v) => setSub({ uppercase: v })} label="ЗАГЛАВНЫЕ БУКВЫ" />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <ColorField label="Цвет текста" value={s.color} onChange={(v) => setSub({ color: v })} swatches={cfg.colors} />
              <ColorField label="Подсветка слова" value={s.highlight} onChange={(v) => setSub({ highlight: v })} swatches={cfg.colors} />
            </div>
            <Choice label="Как выделять слово, которое звучит" value={s.highlight_mode} onChange={(v) => setSub({ highlight_mode: v })}
                    options={[["color", "Цветом"], ["scale", "Цветом и крупнее"], ["none", "Не выделять"]]} />
            <Toggle on={s.box} onChange={(v) => setSub({ box: v })} label="Плашка под текстом" hint="Читается на любом фоне" />
            {s.box ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <ColorField label="Цвет плашки" value={s.box_color} onChange={(v) => setSub({ box_color: v })} swatches={cfg.colors} />
                <Slider label="Непрозрачность плашки" value={s.box_opacity} min={0} max={100} unit="%" onChange={(v) => setSub({ box_opacity: v })} />
              </div>
            ) : (
              <div className="grid gap-3 sm:grid-cols-3">
                <ColorField label="Обводка" value={s.outline_color} onChange={(v) => setSub({ outline_color: v })} swatches={cfg.colors} />
                <Slider label="Толщина обводки" value={s.outline} min={0} max={16} onChange={(v) => setSub({ outline: v })} />
                <Slider label="Тень" value={s.shadow} min={0} max={10} onChange={(v) => setSub({ shadow: v })} />
              </div>
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              <Choice label="Положение" value={s.position} onChange={(v) => setSub({ position: v })}
                      options={[["top", "Сверху"], ["middle", "По центру"], ["bottom", "Снизу"]]} />
              {s.position !== "middle" && (
                <Slider label="Отступ от края" value={s.offset} min={3} max={45} unit="%" onChange={(v) => setSub({ offset: v })} />
              )}
            </div>
            <button className="btn btn-quiet" onClick={() => setCfg({ ...cfg, subtitles: q.data.defaults.subtitles })}>
              <RotateCcw size={16} /> Вернуть субтитры по умолчанию
            </button>
          </Section>
        </div>

        <div className="order-1 lg:order-2 lg:sticky lg:top-4">
          <Preview cfg={cfg} logoUrl={logoUrl} />
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ превью

function Preview({ cfg, logoUrl }: { cfg: StyleConfig; logoUrl: string | null }) {
  const [mode, setMode] = useState<"live" | "real">("live");
  return (
    <div className="card reveal space-y-3 p-4">
      <div className="flex items-center gap-2">
        <Eye size={16} className="text-accent-strong" /><span className="text-sm font-medium">Превью</span>
        <div className="ml-auto flex gap-1.5">
          <button className={clsx("chip !px-2.5 !py-1 !text-xs", mode === "live" && "chip-on")} onClick={() => setMode("live")}>Быстрое</button>
          <button className={clsx("chip !px-2.5 !py-1 !text-xs", mode === "real" && "chip-on")} onClick={() => setMode("real")}>Как в ролике</button>
        </div>
      </div>
      <div className="mx-auto w-full max-w-[300px] max-lg:max-w-[180px]">
        {mode === "live" ? <LiveFrame cfg={cfg} logoUrl={logoUrl} /> : <RealFrame cfg={cfg} />}
      </div>
      <p className="text-center text-xs text-muted">
        {mode === "live" ? "Меняется сразу. Точный вид — во вкладке «Как в ролике»."
          : "Кадр собран тем же способом, что и ваши ролики. Фон — кадр из вашего последнего видео, если оно есть."}
      </p>
    </div>
  );
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(300);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function LiveFrame({ cfg, logoUrl }: { cfg: StyleConfig; logoUrl: string | null }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const k = w / 1080; // кадр 1080×1920, всё в пикселях кадра умножаем на k
  const h = w * 16 / 9;
  const s = cfg.subtitles;
  const words = SAMPLE.slice(0, s.words).map((t) => (s.uppercase ? t.toUpperCase() : t));
  const current = Math.min(1, words.length - 1);
  const { logo } = cfg;
  const [v, hz] = logo.position === "center" ? ["center", "center"] : logo.position.split("-");
  const margin = w * logo.margin / 100;
  const logoStyle: CSSProperties = {
    position: "absolute", width: `${logo.size}%`, opacity: logo.opacity / 100,
    ...(hz === "left" ? { left: margin } : hz === "right" ? { right: margin } : { left: "50%" }),
    ...(v === "top" ? { top: margin } : v === "bottom" ? { bottom: margin } : { top: "50%" }),
    translate: `${hz === "center" ? "-50%" : "0"} ${v === "center" ? "-50%" : "0"}`,
  };
  const textStyle: CSSProperties = {
    fontFamily: cssFont(s.font), fontWeight: s.bold ? 700 : 400, fontSize: s.size * k, lineHeight: 1.15, color: s.color,
    ...(s.box
      ? { background: hexA(s.box_color, s.box_opacity), padding: `${Math.max(6, s.outline) * k}px ${Math.max(6, s.outline) * k * 1.2}px`,
          boxDecorationBreak: "clone", WebkitBoxDecorationBreak: "clone" }
      : { WebkitTextStroke: s.outline ? `${s.outline * 2 * k}px ${s.outline_color}` : undefined, paintOrder: "stroke fill",
          textShadow: s.shadow ? `${s.shadow * k}px ${s.shadow * k}px 0 rgba(0,0,0,.5)` : undefined }),
  };
  const pos: CSSProperties = s.position === "middle" ? { top: "50%", translate: "0 -50%" }
    : s.position === "top" ? { top: h * s.offset / 100 } : { bottom: h * s.offset / 100 };
  return (
    <div ref={ref} className="relative w-full overflow-hidden rounded-2xl border border-line shadow-lg"
         style={{ aspectRatio: "9 / 16", background: `radial-gradient(120% 80% at 50% 40%, ${cfg.colors.primary}, #0b0b10 85%)` }}>
      <div className="absolute inset-x-0 bottom-0 h-1/3 bg-gradient-to-t from-black/40 to-transparent" />
      {logoUrl && <img src={logoUrl} alt="" style={logoStyle} />}
      <div className="absolute inset-x-0 px-[7%] text-center" style={pos}>
        <span style={textStyle}>
          {words.map((t, i) => (
            <span key={i}>
              {i > 0 && " "}
              <span style={i === current && s.highlight_mode !== "none"
                ? { color: s.highlight, fontSize: s.highlight_mode === "scale" ? "118%" : undefined } : undefined}>{t}</span>
            </span>
          ))}
        </span>
      </div>
    </div>
  );
}

function RealFrame({ cfg }: { cfg: StyleConfig }) {
  const [url, setUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const body = JSON.stringify({ config: cfg });
  useEffect(() => {
    let alive = true;
    const t = setTimeout(async () => {
      setBusy(true);
      try {
        const resp = await fetch("/api/style/preview", { method: "POST", credentials: "same-origin",
                                                         headers: { "Content-Type": "application/json" }, body });
        if (!resp.ok) throw new Error((await resp.json().catch(() => null))?.detail ?? "Не получилось собрать кадр");
        const blob = await resp.blob();
        if (alive) { setUrl((old) => { if (old) URL.revokeObjectURL(old); return URL.createObjectURL(blob); }); setError(""); }
      } catch (e) {
        if (alive) setError((e as Error).message);
      } finally {
        if (alive) setBusy(false);
      }
    }, 500);
    return () => { alive = false; clearTimeout(t); };
  }, [body]);
  return (
    <div className="relative w-full overflow-hidden rounded-2xl border border-line bg-surface-2 shadow-lg" style={{ aspectRatio: "9 / 16" }}>
      {url && <img src={url} alt="Кадр с вашим стилем" className={clsx("h-full w-full object-cover transition", busy && "opacity-60")} />}
      {busy && <Loader2 className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 animate-spin text-white" />}
      {error && <p className="absolute inset-x-3 top-1/2 -translate-y-1/2 text-center text-sm text-danger">{error}</p>}
    </div>
  );
}

// ------------------------------------------------------------------ поля

function cssFont(name: string) {
  return `"${name}", ${name === "DejaVu Sans" ? "Verdana, " : ""}sans-serif`;
}

function hexA(hex: string, opacity: number) {
  const a = Math.round(Math.max(0, Math.min(100, opacity)) * 2.55).toString(16).padStart(2, "0");
  return hex + a;
}

function Slider({ label, value, min, max, unit = "", onChange }: {
  label: string; value: number; min: number; max: number; unit?: string; onChange: (v: number) => void;
}) {
  return (
    <label className="block">
      <span className="label flex justify-between"><span>{label}</span><span className="tabular-nums text-main">{value}{unit}</span></span>
      <input type="range" min={min} max={max} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </label>
  );
}

function Choice<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: [T, string][]; onChange: (v: T) => void;
}) {
  return (
    <div>
      <span className="label">{label}</span>
      <div className="flex flex-wrap gap-1.5">
        {options.map(([v, text]) => (
          <button key={v} className={clsx("chip", value === v && "chip-on")} onClick={() => onChange(v)}>{text}</button>
        ))}
      </div>
    </div>
  );
}

function ColorField({ label, value, onChange, swatches }: {
  label: string; value: string; onChange: (v: string) => void; swatches?: StyleConfig["colors"];
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  let extra: ReactNode = null;
  if (swatches) {
    extra = (
      <div className="flex gap-1">
        {Object.values(swatches).map((c, i) => (
          <button key={i} type="button" title={`Цвет бренда ${c}`} onClick={() => onChange(c)}
                  className="h-5 w-5 rounded-full border border-line-strong transition hover:scale-110" style={{ background: c }} />
        ))}
      </div>
    );
  }
  return (
    <div>
      <span className="label flex items-center justify-between gap-2"><span>{label}</span>{extra}</span>
      <div className="flex items-center gap-2 rounded-[10px] border border-line bg-surface-2 py-1 pl-1 pr-2 focus-within:border-accent">
        <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())}
               className="h-8 w-10 shrink-0 cursor-pointer rounded-md border-0 bg-transparent p-0" />
        <input className="min-w-0 flex-1 bg-transparent font-mono text-sm uppercase outline-none" value={text} maxLength={7}
               onChange={(e) => {
                 const v = e.target.value.startsWith("#") ? e.target.value : "#" + e.target.value;
                 setText(v);
                 if (/^#[0-9a-fA-F]{6}$/.test(v)) onChange(v.toUpperCase());
               }}
               onBlur={() => setText(value)} />
      </div>
    </div>
  );
}
