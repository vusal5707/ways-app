/* Форма параметров, построенная по JSON-схеме модели Higgsfield. */
import { useState } from "react";
import { ImagePlus, Loader2, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { upload, type JsonSchema } from "../lib/api";

export type Values = Record<string, unknown>;

// Параметры, которые показываются чипами прямо под промптом
export const QUICK = ["aspect_ratio", "duration", "resolution", "sound", "quality", "mode", "num_images"];

export const isMediaField = (name: string, s: JsonSchema) =>
  /(image|video|audio|frame|reference|mask|file).*(url|urls)$|_url$|_urls$/i.test(name) &&
  (s.type === "string" || (s.type === "array" && s.items?.type === "string"));

export function label(name: string, s: JsonSchema) {
  const map: Record<string, string> = {
    aspect_ratio: "Формат", duration: "Длительность, с", resolution: "Разрешение", sound: "Звук", seed: "Seed",
    negative_prompt: "Негативный промпт", cfg_scale: "Сила следования промпту", quality: "Качество",
    image_url: "Первый кадр", end_image_url: "Последний кадр", image_urls: "Референсы", video_url: "Видео-образец",
    num_images: "Количество", mode: "Режим", camera_fixed: "Камера неподвижна", motion_strength: "Сила движения",
  };
  return map[name] ?? s.title ?? name.replace(/_/g, " ");
}

function MediaInput({ value, onChange, multiple, accept }: {
  value: unknown; onChange: (v: unknown) => void; multiple: boolean; accept: string;
}) {
  const [busy, setBusy] = useState(false);
  const list = multiple ? ((value as string[]) ?? []) : value ? [value as string] : [];

  async function pick(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    try {
      const urls: string[] = [];
      for (const f of Array.from(files)) urls.push((await upload(f)).url);
      onChange(multiple ? [...list, ...urls] : urls[0]);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      {list.map((url) => (
        <div key={url} className="relative h-16 w-16 overflow-hidden rounded-lg border border-line">
          {/\.(mp4|webm|mov)$/i.test(url) ? <video src={url} className="h-full w-full object-cover" muted />
            : <img src={url} className="h-full w-full object-cover" />}
          <button type="button" className="absolute right-0.5 top-0.5 rounded-full bg-black/70 p-0.5 text-white"
                  onClick={() => onChange(multiple ? list.filter((u) => u !== url) : "")}>
            <X size={12} />
          </button>
        </div>
      ))}
      {(multiple || list.length === 0) && (
        <label className="grid h-16 w-16 cursor-pointer place-items-center rounded-lg border border-dashed border-line text-muted hover:text-main">
          {busy ? <Loader2 size={18} className="animate-spin" /> : <ImagePlus size={18} />}
          <input type="file" className="hidden" accept={accept} multiple={multiple} onChange={(e) => pick(e.target.files)} />
        </label>
      )}
      {!multiple && (
        <input className="input min-w-0 flex-1" placeholder="или ссылка https://…" value={(value as string) ?? ""}
               onChange={(e) => onChange(e.target.value)} />
      )}
    </div>
  );
}

export function Field({ name, schema, value, onChange }: {
  name: string; schema: JsonSchema; value: unknown; onChange: (v: unknown) => void;
}) {
  const s = schema;
  const current = value ?? s.default;

  if (isMediaField(name, s)) {
    const accept = /video/i.test(name) ? "video/*" : /audio/i.test(name) ? "audio/*" : "image/*";
    return <MediaInput value={value} onChange={onChange} multiple={s.type === "array"} accept={accept} />;
  }
  if (s.enum) {
    return (
      <div className="flex flex-wrap gap-1.5">
        {s.enum.map((opt) => (
          <button type="button" key={String(opt)} className={clsx("chip", current === opt && "chip-on")}
                  onClick={() => onChange(opt)}>
            {String(opt)}
          </button>
        ))}
      </div>
    );
  }
  if (s.type === "boolean") {
    return (
      <button type="button" className={clsx("chip", current ? "chip-on" : "")} onClick={() => onChange(!current)}>
        {current ? "Вкл" : "Выкл"}
      </button>
    );
  }
  if (s.type === "integer" || s.type === "number") {
    const step = s.multipleOf ?? (s.type === "integer" ? 1 : 0.01);
    const num = current === undefined || current === "" ? "" : Number(current);
    const parse = (raw: string) => (raw === "" ? undefined : s.type === "integer" ? parseInt(raw, 10) : parseFloat(raw));
    return (
      <div className="flex items-center gap-3">
        {s.minimum !== undefined && s.maximum !== undefined && (
          <input type="range" min={s.minimum} max={s.maximum} step={step} value={num === "" ? s.minimum : num}
                 onChange={(e) => onChange(parse(e.target.value))} />
        )}
        <input className="input !w-24" type="number" min={s.minimum} max={s.maximum} step={step} value={num}
               onChange={(e) => onChange(parse(e.target.value))} />
      </div>
    );
  }
  if (s.type === "string") {
    const long = (s.maxLength ?? 0) > 200 || /prompt|text|description/i.test(name);
    return long ? (
      <textarea className="input min-h-20" value={(current as string) ?? ""} maxLength={s.maxLength}
                onChange={(e) => onChange(e.target.value)} />
    ) : (
      <input className="input" value={(current as string) ?? ""} maxLength={s.maxLength}
             onChange={(e) => onChange(e.target.value)} />
    );
  }
  // массивы и объекты — как JSON
  return <JsonInput value={value} onChange={onChange} />;
}

function JsonInput({ value, onChange }: { value: unknown; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(value === undefined ? "" : JSON.stringify(value, null, 2));
  const [bad, setBad] = useState(false);
  return (
    <textarea
      className={clsx("input min-h-20 font-mono text-xs", bad && "!border-danger")}
      value={text}
      placeholder="JSON"
      onChange={(e) => {
        setText(e.target.value);
        if (!e.target.value.trim()) { setBad(false); onChange(undefined); return; }
        try { onChange(JSON.parse(e.target.value)); setBad(false); } catch { setBad(true); }
      }}
    />
  );
}

export default function SchemaForm({ schema, values, onChange, skip }: {
  schema: JsonSchema; values: Values; onChange: (v: Values) => void; skip: string[];
}) {
  const props = Object.entries(schema.properties ?? {}).filter(([name]) => !skip.includes(name));
  if (!props.length) return <div className="text-sm text-muted">У этой модели больше нет параметров.</div>;
  const required = new Set(schema.required ?? []);
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {props.map(([name, s]) => (
        <div key={name} className={clsx((s.type === "object" || s.type === "array" || isMediaField(name, s)) && "sm:col-span-2")}>
          <span className="label" title={s.description}>
            {label(name, s)}{required.has(name) && <span className="text-danger"> *</span>}
          </span>
          <Field name={name} schema={s} value={values[name]} onChange={(v) => onChange({ ...values, [name]: v })} />
          {s.description && s.description !== s.title && (
            <div className="mt-1 text-[11px] text-muted">{s.description}</div>
          )}
        </div>
      ))}
    </div>
  );
}
