import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Loader2, RectangleHorizontal, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, type Formats, type Generation, type Job } from "../lib/api";
import { Modal, Progress, Toggle } from "./ui";

export const formatsKey = (id: string) => ["formats", id];

/** Исходник ролика и все его форматы. Пока идёт пересборка — обновляется сам. */
export function useFormats(genId: string, enabled = true) {
  return useQuery({
    queryKey: formatsKey(genId),
    queryFn: () => api<Formats>(`/api/generations/${genId}/formats`),
    enabled,
    refetchInterval: (q) => (q.state.data?.job && ["queued", "running"].includes(q.state.data.job.status) ? 3000 : false),
  });
}

/** Значок пропорций кадра: маленький прямоугольник нужной формы. */
export function AspectIcon({ aspect, className }: { aspect: string; className?: string }) {
  const [w, h] = aspect.split(":").map(Number);
  const ok = w > 0 && h > 0;
  const scale = ok ? 14 / Math.max(w, h) : 1;
  return (
    <span className={clsx("inline-grid h-4 w-4 shrink-0 place-items-center", className)}>
      <span className="rounded-[2px] border-[1.5px] border-current"
            style={{ width: ok ? Math.max(5, w * scale) : 12, height: ok ? Math.max(5, h * scale) : 9 }} />
    </span>
  );
}

const ACTIVE_JOB = (j: Job | null) => !!j && ["queued", "running"].includes(j.status);

/** Блок в карточке ролика: какие форматы уже есть, прогресс пересборки и кнопка «Другие форматы». */
export function FormatsPanel({ gen, onOpen }: { gen: Generation; onOpen: (g: Generation) => void }) {
  const ready = gen.category === "video" && gen.status === "completed" && gen.files.length > 0;
  const data = useFormats(gen.id, ready);
  const [dialog, setDialog] = useState(false);
  const qc = useQueryClient();
  const f = data.data;
  const job = f?.job ?? null;
  const jobDone = job?.status === "completed" ? job.id : "";
  useEffect(() => {
    if (jobDone) qc.invalidateQueries({ queryKey: ["library"] });  // новые форматы — в сетку библиотеки
  }, [jobDone, qc]);
  if (!ready) return null;
  const items = f ? [{ ...f.source, label: `Исходник${f.source.aspect ? " " + f.source.aspect : ""}` },
    ...f.variants.map((v) => ({ ...v, label: v.aspect }))] : [];

  return (
    <div className="space-y-2">
      <div className="label !mb-0">Форматы</div>
      {!f ? <div className="skeleton h-8 w-40" /> : (
        <div className="flex flex-wrap gap-1.5">
          {items.map((g) => (
            <button key={g.id} onClick={() => g.id !== gen.id && onOpen(g)}
                    className={clsx("chip !gap-1.5 !px-2.5 !py-1 text-xs", g.id === gen.id && "chip-on")}
                    title={g.id === gen.id ? "Открыт сейчас" : "Открыть"}>
              <AspectIcon aspect={g.aspect} /> {g.label}
            </button>
          ))}
        </div>
      )}
      {ACTIVE_JOB(job) && (
        <div className="space-y-1.5 rounded-xl border border-line bg-surface-2 p-2.5 text-xs text-muted">
          <div className="flex items-center gap-1.5"><Loader2 size={12} className="animate-spin" /> {job!.stage || "В очереди"}</div>
          <Progress value={job!.progress} />
        </div>
      )}
      {job?.status === "failed" && (
        <div className="flex gap-1.5 rounded-xl border border-danger/30 bg-danger/10 p-2.5 text-xs text-danger">
          <AlertTriangle size={14} className="mt-px shrink-0" /> Пересборка не удалась: {job.error}
        </div>
      )}
      {typeof job?.result?.note === "string" && job.result.note && job.status === "completed" && (
        <div className="text-xs text-muted">{job.result.note}</div>
      )}
      <button className="btn btn-ghost w-full !justify-center" disabled={!f || ACTIVE_JOB(job)} onClick={() => setDialog(true)}>
        <RectangleHorizontal size={16} /> Другие форматы
      </button>
      {f && <ReformatDialog open={dialog} formats={f} onClose={() => setDialog(false)} />}
    </div>
  );
}

const FOCUS = [
  { id: "auto", label: "Умно", hint: "ищет, где в кадре главное" },
  { id: "center", label: "По центру" },
  { id: "start", label: "Слева / сверху" },
  { id: "end", label: "Справа / снизу" },
];

function ReformatDialog({ open, formats, onClose }: { open: boolean; formats: Formats; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} className="sm:max-w-lg">
      {open && <ReformatForm formats={formats} onClose={onClose} />}
    </Modal>
  );
}

function ReformatForm({ formats, onClose }: { formats: Formats; onClose: () => void }) {
  const qc = useQueryClient();
  const src = formats.source;
  const have = new Set([src.aspect, ...formats.variants.map((v) => v.aspect)]);
  // студийные ролики (нарезка, UGC, из ссылки) уже с логотипом и субтитрами внутри кадра
  const studio = src.endpoint_id.startsWith("ways/");
  const [chosen, setChosen] = useState<string[]>(() => formats.formats.map((f) => f.id).filter((id) => !have.has(id)));
  const [fit, setFit] = useState<"blur" | "crop">("blur");
  const [focus, setFocus] = useState("auto");
  const [logo, setLogo] = useState(!studio);
  const [subtitles, setSubtitles] = useState(false);

  const start = useMutation({
    mutationFn: () => api("/api/reformat", {
      method: "POST", json: { generation_id: src.id, formats: chosen, fit, focus, logo, subtitles } }),
    onSuccess: () => {
      toast.success("Пересборка запущена — форматы появятся в библиотеке");
      qc.invalidateQueries({ queryKey: formatsKey(src.id) });
      qc.invalidateQueries({ queryKey: ["formats"] });
      onClose();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <>
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/90 px-4 py-3 backdrop-blur">
        <div className="font-medium">Другие форматы</div>
        <button className="btn btn-quiet btn-icon" onClick={onClose}><X size={18} /></button>
      </div>
      <div className="space-y-4 p-4 text-sm">
        <div>
          <span className="label">Какие сделать {src.aspect && <span className="normal-case text-muted">· исходник {src.aspect}</span>}</span>
          <div className="grid grid-cols-2 gap-2">
            {formats.formats.map((f) => {
              const on = chosen.includes(f.id);
              return (
                <button key={f.id} onClick={() => setChosen(on ? chosen.filter((x) => x !== f.id) : [...chosen, f.id])}
                        className={clsx("flex items-center gap-3 rounded-xl border p-3 text-left transition",
                          on ? "border-accent/60 bg-accent/10" : "border-line hover:border-accent/30")}>
                  <AspectIcon aspect={f.id} className={on ? "text-accent" : "text-muted"} />
                  <span className="min-w-0">
                    <span className="block font-medium">{f.id}{have.has(f.id) && <span className="ml-1.5 text-xs font-normal text-muted">уже есть</span>}</span>
                    <span className="block truncate text-xs text-muted">{f.hint}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <span className="label">Как вписать кадр</span>
          <div className="grid grid-cols-2 gap-2">
            <button onClick={() => setFit("blur")} className={clsx("rounded-xl border p-3 text-left transition",
              fit === "blur" ? "border-accent/60 bg-accent/10" : "border-line hover:border-accent/30")}>
              <span className="block font-medium">Размытый фон</span>
              <span className="block text-xs text-muted">Кадр виден целиком, поля закрыты размытой копией</span>
            </button>
            <button onClick={() => setFit("crop")} className={clsx("rounded-xl border p-3 text-left transition",
              fit === "crop" ? "border-accent/60 bg-accent/10" : "border-line hover:border-accent/30")}>
              <span className="block font-medium">Обрезать</span>
              <span className="block text-xs text-muted">Заполнить весь кадр, лишнее по краям срезать</span>
            </button>
          </div>
        </div>

        {fit === "crop" && (
          <div>
            <span className="label">Что оставить в кадре</span>
            <div className="flex flex-wrap gap-2">
              {FOCUS.map((f) => (
                <button key={f.id} className={clsx("chip", focus === f.id && "chip-on")} onClick={() => setFocus(f.id)} title={f.hint}>
                  {f.label}
                </button>
              ))}
            </div>
            {focus === "auto" && <div className="mt-1.5 text-xs text-muted">Смотрит на детали и движение в кадре и держит их в центре внимания.</div>}
          </div>
        )}

        <div className="space-y-2">
          <Toggle on={logo} onChange={setLogo} label="Логотип из «Моего стиля»"
                  hint={studio ? "В этом ролике логотип уже вшит — второй обычно не нужен" : "Встанет на своё место в новом кадре"} />
          <Toggle on={subtitles} onChange={setSubtitles} label="Субтитры из «Моего стиля»"
                  hint={studio ? "В ролике уже есть субтитры — включайте, только если их там нет"
                    : "Распознавание речи OpenAI, около $0.006 за минуту"} />
        </div>

        {studio && fit === "crop" && (
          <div className="rounded-xl border border-warn/30 bg-warn/10 p-3 text-xs text-warn">
            Субтитры и логотип уже внутри кадра — при обрезке они могут уйти за край. Надёжнее «Размытый фон».
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-1">
          <span className="mr-auto text-xs text-muted">{subtitles ? "Платно только распознавание речи" : "Бесплатно, собирает сервер"}</span>
          <button className="btn btn-ghost" onClick={onClose}>Отмена</button>
          <button className="btn btn-primary" disabled={!chosen.length || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? <Loader2 size={16} className="animate-spin" /> : <RectangleHorizontal size={16} />}
            Собрать{chosen.length > 1 ? ` (${chosen.length})` : ""}
          </button>
        </div>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ публикация

/** Какой формат лучше для сети: первый из списка, который есть у ролика. */
const BEST: Record<string, string[]> = {
  tiktok: ["9:16"], instagram: ["9:16", "4:5"], facebook: ["9:16", "4:5", "1:1"], threads: ["9:16", "4:5"],
  pinterest: ["9:16", "4:5"], youtube: ["16:9"], linkedin: ["16:9", "1:1", "4:5"], x: ["16:9", "1:1"],
  bluesky: ["16:9", "1:1"], telegram: ["9:16", "16:9"],
};

export function bestFormat(platform: string, options: { id: string; aspect: string }[], fallback: string) {
  for (const aspect of BEST[platform] ?? []) {
    const hit = options.find((o) => o.aspect === aspect);
    if (hit) return hit.id;
  }
  return fallback;
}

/** Готовые варианты ролика для выбора при публикации (исходник + собранные форматы). */
export function formatOptions(f: Formats | undefined) {
  if (!f) return [];
  return [{ id: f.source.id, aspect: f.source.aspect, label: `Исходник${f.source.aspect ? " " + f.source.aspect : ""}` },
    ...f.variants.filter((v) => v.status === "completed").map((v) => ({ id: v.id, aspect: v.aspect, label: v.aspect }))];
}
