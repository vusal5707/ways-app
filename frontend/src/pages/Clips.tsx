import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileVideo, Link2, Loader2, Scissors, Upload } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, type Job } from "../lib/api";
import JobCard from "../components/JobCard";
import { EmptyState, PageHeader, Progress, SkeletonRows, stagger } from "../components/ui";

const LAYOUTS = [
  { id: "crop", label: "Заполнить 9:16", hint: "Обрезать по бокам — для говорящей головы" },
  { id: "blur", label: "Целиком на размытом фоне", hint: "Ничего не теряется — для экрана, слайдов, двух людей" },
  { id: "original", label: "Как в исходнике", hint: "Без смены формата" },
];

export function uploadWithProgress(file: File, onProgress: (ratio: number) => void): Promise<{ key: string; name: string }> {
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
      <PageHeader title="Нарезка длинного видео"
                  subtitle="ИИ найдёт лучшие моменты и сделает из них вертикальные ролики с субтитрами." />

      <div className="card reveal space-y-5 p-5" style={stagger(0)}>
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
            <button className="flex w-full items-center gap-3 rounded-xl border border-dashed border-line-strong p-4 text-left transition hover:border-accent/60"
                    onClick={() => fileRef.current?.click()}>
              <span className="grid h-10 w-10 place-items-center rounded-xl bg-accent/12 text-accent-strong"><FileVideo size={18} /></span>
              <span className="min-w-0">
                <span className="block truncate text-sm">{file ? file.name : "Выбрать видео"}</span>
                <span className="block text-xs text-muted">{file ? `${(file.size / 1024 ** 2).toFixed(0)} МБ` : "mp4, mov, webm, mkv — до 8 ГБ"}</span>
              </span>
            </button>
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
          <input type="checkbox" className="accent-[var(--color-accent)]" checked={subtitles} onChange={(e) => setSubtitles(e.target.checked)} /> Субтитры по словам
        </label>

        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? <Loader2 size={16} className="animate-spin" /> : <Scissors size={16} />} Нарезать
          </button>
          {uploadProgress !== null && (
            <span className="flex w-40 items-center gap-2 text-xs text-muted">
              <Progress value={uploadProgress * 100} className="flex-1" /> {Math.round(uploadProgress * 100)}%
            </span>
          )}
          <span className="text-xs text-muted">Распознавание речи ≈ $0.36 за час видео + запрос к ИИ</span>
        </div>
      </div>

      <div className="space-y-3">
        {!jobs.data ? <SkeletonRows count={2} /> : jobs.data.items.length ? (
          jobs.data.items.map((j, i) => <JobCard key={j.id} job={j} i={i} queryKey={["jobs", "clips"]} />)
        ) : (
          <EmptyState icon={Scissors} title="Пока нет нарезок" text="Дайте ссылку на YouTube или загрузите запись эфира, подкаста, вебинара." />
        )}
      </div>
    </div>
  );
}
