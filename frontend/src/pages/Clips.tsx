import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link2, Loader2, RotateCcw, Scissors, Trash2, Upload, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type Job } from "../lib/api";
import { Media } from "../components/GenCard";

const LAYOUTS = [
  { id: "crop", label: "Заполнить 9:16", hint: "Обрезать по бокам — для говорящей головы" },
  { id: "blur", label: "Целиком на размытом фоне", hint: "Ничего не теряется — для экрана, слайдов, двух людей" },
  { id: "original", label: "Как в исходнике", hint: "Без смены формата" },
];

const JOB_STATUS: Record<string, string> = {
  queued: "В очереди", running: "В работе", completed: "Готово", failed: "Ошибка", canceled: "Отменено",
};

function uploadWithProgress(file: File, onProgress: (ratio: number) => void): Promise<{ key: string; name: string }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file);
    xhr.open("POST", "/api/uploads/video");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: { detail?: string; key?: string; name?: string } = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* пусто */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as { key: string; name: string });
      else reject(new Error(typeof body.detail === "string" ? body.detail : `Ошибка загрузки (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Связь прервалась во время загрузки"));
    xhr.send(form);
  });
}

function JobCard({ job }: { job: Job }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["jobs", "clips"] });
  const onErr = (e: unknown) => toast.error((e as Error).message);
  const cancel = useMutation({ mutationFn: () => api(`/api/jobs/${job.id}/cancel`, { method: "POST" }), onSuccess: refresh, onError: onErr });
  const retry = useMutation({ mutationFn: () => api(`/api/jobs/${job.id}/retry`, { method: "POST" }), onSuccess: refresh, onError: onErr });
  const remove = useMutation({
    mutationFn: (withVideos: boolean) => api(`/api/jobs/${job.id}?with_videos=${withVideos}`, { method: "DELETE" }),
    onSuccess: () => { toast.success("Удалено"); refresh(); qc.invalidateQueries({ queryKey: ["library"] }); },
    onError: onErr,
  });
  const active = job.status === "queued" || job.status === "running";
  const source = job.title || (job.options.url as string) || "Загруженный файл";

  return (
    <div className="card space-y-3 p-4">
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate font-medium" title={source}>{source}</div>
          <div className="text-xs text-muted">
            {JOB_STATUS[job.status] ?? job.status}
            {active && job.stage ? ` · ${job.stage}` : ""}
            {job.cost > 0 ? ` · ${usd(job.cost)}` : ""}
          </div>
        </div>
        {active && (
          <button className="btn btn-ghost" disabled={cancel.isPending || job.cancel_requested} onClick={() => cancel.mutate()}>
            <X size={14} /> {job.cancel_requested ? "Отменяю…" : "Отменить"}
          </button>
        )}
        {job.status === "failed" && (
          <button className="btn btn-ghost" disabled={retry.isPending} onClick={() => retry.mutate()}>
            <RotateCcw size={14} /> Повторить
          </button>
        )}
        {!active && (
          <button className="btn btn-ghost text-danger" title="Удалить задачу"
                  onClick={() => {
                    if (!confirm("Удалить задачу?")) return;
                    const withVideos = (job.clips?.length ?? 0) > 0 && confirm("Удалить и готовые ролики из библиотеки? «Отмена» — оставить ролики.");
                    remove.mutate(withVideos);
                  }}>
            <Trash2 size={14} />
          </button>
        )}
      </div>
      {active && (
        <div className="h-1.5 overflow-hidden rounded-full bg-surface-2">
          <div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.max(3, job.progress)}%` }} />
        </div>
      )}
      {job.error && job.status !== "canceled" && <div className="text-sm text-danger">{job.error}</div>}
      {!!job.clips?.length && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {job.clips.map((g) => (
            <div key={g.id} className="overflow-hidden rounded-xl border border-line">
              <div className="bg-black"><Media gen={g} controls className="aspect-[9/16] object-contain" /></div>
              <div className="space-y-1 p-2">
                <div className="line-clamp-2 text-sm">{g.prompt}</div>
                <div className="text-xs text-muted">
                  {Number(g.params.score ?? 0)}/10 · {Math.round(Number(g.params.end) - Number(g.params.start))} с
                </div>
                {!!g.params.reason && <div className="line-clamp-3 text-xs text-muted">{String(g.params.reason)}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function Clips() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<"url" | "file">("url");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [count, setCount] = useState(5);
  const [minSec, setMinSec] = useState(20);
  const [maxSec, setMaxSec] = useState(60);
  const [layout, setLayout] = useState("crop");
  const [subtitles, setSubtitles] = useState(true);
  const [instructions, setInstructions] = useState("");

  const jobs = useQuery({
    queryKey: ["jobs", "clips"],
    queryFn: () => api<{ items: Job[] }>("/api/jobs?kind=clips"),
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.status === "queued" || j.status === "running") ? 3000 : 20000),
  });

  const start = useMutation({
    mutationFn: async () => {
      let upload_key = "";
      let title = "";
      if (mode === "file") {
        if (!file) throw new Error("Выберите файл");
        setUploadProgress(0);
        const r = await uploadWithProgress(file, setUploadProgress);
        upload_key = r.key;
        title = file.name;
      }
      return api<Job>("/api/clips", {
        method: "POST",
        json: { url: mode === "url" ? url.trim() : "", upload_key, title, count, min_seconds: minSec,
                max_seconds: maxSec, layout, subtitles, instructions },
      });
    },
    onSuccess: () => {
      toast.success("Задача в очереди — ролики появятся ниже и в библиотеке");
      setUrl(""); setFile(null); setUploadProgress(null);
      qc.invalidateQueries({ queryKey: ["jobs", "clips"] });
    },
    onError: (e) => { setUploadProgress(null); toast.error((e as Error).message); },
  });

  const ready = mode === "url" ? /^https?:\/\//i.test(url.trim()) : !!file;

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold"><Scissors size={20} /> Нарезка длинного видео</h1>
        <p className="text-sm text-muted">ИИ найдёт лучшие моменты и сделает из них вертикальные ролики с субтитрами.</p>
      </div>

      <div className="card space-y-4 p-4">
        <div className="flex gap-2">
          <button className={clsx("chip", mode === "url" && "chip-on")} onClick={() => setMode("url")}><Link2 size={14} /> Ссылка</button>
          <button className={clsx("chip", mode === "file" && "chip-on")} onClick={() => setMode("file")}><Upload size={14} /> Файл</button>
        </div>
        {mode === "url" ? (
          <div>
            <input className="input" placeholder="https://www.youtube.com/watch?v=… (также VK, Rutube и другие)" value={url}
                   onChange={(e) => setUrl(e.target.value)} />
            <div className="mt-1 text-xs text-muted">Если YouTube не отдаёт видео серверу, загрузите файл или добавьте cookies в админке.</div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <input ref={fileRef} type="file" accept="video/*" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <button className="btn btn-ghost" onClick={() => fileRef.current?.click()}><Upload size={14} /> Выбрать видео</button>
            <span className="truncate text-sm text-muted">{file ? `${file.name} · ${(file.size / 1024 ** 2).toFixed(0)} МБ` : "до 8 ГБ"}</span>
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <span className="label">Сколько роликов</span>
            <input className="input" type="number" min={1} max={15} value={count} onChange={(e) => setCount(Number(e.target.value))} />
          </div>
          <div>
            <span className="label">Длина от, с</span>
            <input className="input" type="number" min={5} max={180} value={minSec} onChange={(e) => setMinSec(Number(e.target.value))} />
          </div>
          <div>
            <span className="label">до, с</span>
            <input className="input" type="number" min={10} max={180} value={maxSec} onChange={(e) => setMaxSec(Number(e.target.value))} />
          </div>
        </div>

        <div>
          <span className="label">Кадр</span>
          <div className="flex flex-wrap gap-2">
            {LAYOUTS.map((l) => (
              <button key={l.id} title={l.hint} className={clsx("chip", layout === l.id && "chip-on")} onClick={() => setLayout(l.id)}>{l.label}</button>
            ))}
          </div>
        </div>

        <div>
          <span className="label">Что искать (необязательно)</span>
          <input className="input" placeholder="например: смешные моменты, советы про деньги, без рекламы спонсора" value={instructions}
                 onChange={(e) => setInstructions(e.target.value)} />
        </div>

        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={subtitles} onChange={(e) => setSubtitles(e.target.checked)} /> Субтитры по словам
        </label>

        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? <Loader2 size={16} className="animate-spin" /> : <Scissors size={16} />} Нарезать
          </button>
          {uploadProgress !== null && <span className="text-sm text-muted">Загрузка: {Math.round(uploadProgress * 100)}%</span>}
          <span className="text-xs text-muted">Распознавание речи ≈ $0.36 за час видео + запрос к ИИ</span>
        </div>
      </div>

      <div className="space-y-3">
        {jobs.data?.items.map((j) => <JobCard key={j.id} job={j} />)}
        {jobs.data && !jobs.data.items.length && <div className="text-sm text-muted">Пока нет задач</div>}
      </div>
    </div>
  );
}
