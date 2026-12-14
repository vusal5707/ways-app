import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Link2, Loader2, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, upload, usd, type Job, type ModelSummary } from "../lib/api";
import JobCard from "../components/JobCard";
import { EmptyState, PageHeader, SkeletonRows, stagger } from "../components/ui";

const STYLES = [
  { id: "review", label: "Обзор" },
  { id: "ad", label: "Реклама" },
  { id: "news", label: "Новость / статья" },
];
const LENGTHS = [15, 30, 45, 60];
const VOICES = [
  { id: "nova", label: "Нова (жен.)" }, { id: "shimmer", label: "Шиммер (жен.)" }, { id: "coral", label: "Корал (жен.)" },
  { id: "onyx", label: "Оникс (муж.)" }, { id: "echo", label: "Эхо (муж.)" }, { id: "ash", label: "Эш (муж.)" },
];

type SceneModel = ModelSummary & { scene_cost: number };

export default function LinkVideo() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const models = useQuery({ queryKey: ["link-video-models"], queryFn: () => api<SceneModel[]>("/api/link-video/models") });
  const [url, setUrl] = useState("");
  const [photos, setPhotos] = useState<{ key: string; url: string }[]>([]);
  const [uploading, setUploading] = useState(false);
  const [notes, setNotes] = useState("");
  const [style, setStyle] = useState("review");
  const [seconds, setSeconds] = useState(30);
  const [endpoint, setEndpoint] = useState(() => localStorage.getItem("ways:scene-model") ?? "");
  const [voice, setVoice] = useState(true);
  const [voiceName, setVoiceName] = useState("nova");
  const [subtitles, setSubtitles] = useState(true);
  const [instructions, setInstructions] = useState("");

  useEffect(() => {
    if (models.data?.length && !models.data.some((m) => m.endpoint_id === endpoint)) setEndpoint(models.data[0].endpoint_id);
  }, [models.data, endpoint]);
  useEffect(() => { if (endpoint) localStorage.setItem("ways:scene-model", endpoint); }, [endpoint]);

  const jobs = useQuery({
    queryKey: ["jobs", "link_video"],
    queryFn: () => api<{ items: Job[] }>("/api/jobs?kind=link_video"),
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.status === "queued" || j.status === "running") ? 4000 : 20000),
  });

  async function addPhotos(files: FileList | null) {
    if (!files) return;
    setUploading(true);
    try {
      const added = [];
      for (const f of Array.from(files).slice(0, 6 - photos.length)) added.push(await upload(f));
      setPhotos([...photos, ...added]);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  const start = useMutation({
    mutationFn: () => api<Job>("/api/link-video", {
      method: "POST",
      json: { url: url.trim(), image_keys: photos.map((p) => p.key), notes, style, seconds, endpoint_id: endpoint,
              voice, voice_name: voiceName, subtitles: subtitles && voice, instructions },
    }),
    onSuccess: () => {
      toast.success("Задача в очереди — готовый ролик появится ниже и в библиотеке");
      setUrl(""); setPhotos([]); setNotes("");
      qc.invalidateQueries({ queryKey: ["jobs", "link_video"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const model = models.data?.find((m) => m.endpoint_id === endpoint);
  const scenes = Math.max(2, Math.min(8, Math.round(seconds / 5)));
  const ready = (!!url.trim() || (photos.length > 0 && !!notes.trim())) && !!endpoint;

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader title="Видео из ссылки или фото"
                  subtitle="Ссылка на товар или статью → сценарий, оживлённые кадры, озвучка и субтитры." />

      <div className="card reveal space-y-5 p-5" style={stagger(0)}>
        <div>
          <span className="label">Ссылка на товар или статью</span>
          <input className="input" placeholder="https://…" value={url} onChange={(e) => setUrl(e.target.value)} />
        </div>

        <div>
          <span className="label">Свои фото (необязательно, до 6) — пойдут первыми</span>
          <div className="flex flex-wrap items-center gap-2">
            {photos.map((p) => (
              <div key={p.key} className="relative h-20 w-20 overflow-hidden rounded-xl border border-line">
                <img src={p.url} className="h-full w-full object-cover" alt="" />
                <button className="absolute right-1 top-1 rounded-full bg-black/60 p-0.5 text-white"
                        onClick={() => setPhotos(photos.filter((x) => x.key !== p.key))}><X size={12} /></button>
              </div>
            ))}
            {photos.length < 6 && (
              <button className="grid h-20 w-20 place-items-center rounded-xl border border-dashed border-line-strong text-muted transition hover:border-accent/60 hover:text-accent-strong"
                      onClick={() => fileRef.current?.click()} disabled={uploading}>
                {uploading ? <Loader2 className="animate-spin" size={18} /> : <ImagePlus size={18} />}
              </button>
            )}
            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" multiple className="hidden"
                   onChange={(e) => { addPhotos(e.target.files); e.target.value = ""; }} />
          </div>
        </div>

        <div>
          <span className="label">{url.trim() ? "Что добавить о товаре (необязательно)" : "Описание товара или темы (нужно без ссылки)"}</span>
          <textarea className="input h-20" value={notes} onChange={(e) => setNotes(e.target.value)}
                    placeholder="название, главные плюсы, цена, для кого" />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <span className="label">Формат</span>
            <div className="flex flex-wrap gap-2">
              {STYLES.map((s) => (
                <button key={s.id} className={clsx("chip", style === s.id && "chip-on")} onClick={() => setStyle(s.id)}>{s.label}</button>
              ))}
            </div>
          </div>
          <div>
            <span className="label">Длина</span>
            <div className="flex flex-wrap gap-2">
              {LENGTHS.map((l) => (
                <button key={l} className={clsx("chip", seconds === l && "chip-on")} onClick={() => setSeconds(l)}>{l} с</button>
              ))}
            </div>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <span className="label">Модель для сцен (оживляет картинку)</span>
            <select className="input" value={endpoint} onChange={(e) => setEndpoint(e.target.value)}>
              {models.data?.map((m) => (
                <option key={m.endpoint_id} value={m.endpoint_id}>
                  {m.title}{m.scene_cost ? ` — ${usd(m.scene_cost)} за сцену` : " — цена не задана"}
                </option>
              ))}
            </select>
            {models.data && !models.data.length && <div className="mt-1 text-xs text-danger">Нет моделей «image to video» — обновите каталог в админке</div>}
          </div>
          <div>
            <span className="label">Голос</span>
            <div className="flex gap-2">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-[var(--color-accent)]" checked={voice} onChange={(e) => setVoice(e.target.checked)} /> Озвучка
              </label>
              <select className="input" value={voiceName} disabled={!voice} onChange={(e) => setVoiceName(e.target.value)}>
                {VOICES.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
              </select>
            </div>
          </div>
        </div>

        <div>
          <span className="label">Пожелания (необязательно)</span>
          <input className="input" value={instructions} onChange={(e) => setInstructions(e.target.value)}
                 placeholder="например: с юмором, обращаться на «ты», упомянуть бесплатную доставку" />
        </div>

        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="accent-[var(--color-accent)]" checked={subtitles && voice} disabled={!voice} onChange={(e) => setSubtitles(e.target.checked)} /> Субтитры по словам
        </label>

        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? <Loader2 size={16} className="animate-spin" /> : <Link2 size={16} />} Сделать ролик
          </button>
          <span className="text-xs text-muted">
            {scenes} сцен{model?.scene_cost ? ` ≈ ${usd(model.scene_cost * scenes)}` : ""} + сценарий и озвучка (центы)
          </span>
        </div>
      </div>

      <div className="space-y-3">
        {!jobs.data ? <SkeletonRows count={2} /> : jobs.data.items.length ? (
          jobs.data.items.map((j, i) => <JobCard key={j.id} job={j} i={i} queryKey={["jobs", "link_video"]} />)
        ) : (
          <EmptyState icon={Link2} title="Пока нет роликов" text="Вставьте ссылку на товар из любого магазина или на статью." />
        )}
      </div>
    </div>
  );
}
