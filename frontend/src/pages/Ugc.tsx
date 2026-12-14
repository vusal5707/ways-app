import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Loader2, UserRound, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, upload, usd, type Job, type ModelSummary } from "../lib/api";
import JobCard from "../components/JobCard";
import { EmptyState, PageHeader, SkeletonRows, stagger } from "../components/ui";

const TONES = [
  { id: "honest", label: "Честный отзыв" },
  { id: "excited", label: "Восторг-находка" },
  { id: "unboxing", label: "Распаковка" },
  { id: "problem", label: "Проблема → решение" },
];
const LENGTHS = [10, 15, 30];
type Photo = { key: string; url: string };

function PhotoPicker({ photos, max, onChange, label }: { photos: Photo[]; max: number; onChange: (p: Photo[]) => void; label: string }) {
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  async function add(files: FileList | null) {
    if (!files) return;
    setBusy(true);
    try {
      const added = [];
      for (const f of Array.from(files).slice(0, max - photos.length)) added.push(await upload(f));
      onChange([...photos, ...added]);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      {photos.map((p) => (
        <div key={p.key} className="relative h-20 w-20 overflow-hidden rounded-xl border border-line">
          <img src={p.url} className="h-full w-full object-cover" alt="" />
          <button className="absolute right-1 top-1 rounded-full bg-black/60 p-0.5 text-white"
                  onClick={() => onChange(photos.filter((x) => x.key !== p.key))}><X size={12} /></button>
        </div>
      ))}
      {photos.length < max && (
        <button title={label} disabled={busy} onClick={() => ref.current?.click()}
                className="grid h-20 w-20 place-items-center rounded-xl border border-dashed border-line-strong text-muted transition hover:border-accent/60 hover:text-accent-strong">
          {busy ? <Loader2 className="animate-spin" size={18} /> : <ImagePlus size={18} />}
        </button>
      )}
      <input ref={ref} type="file" accept="image/jpeg,image/png,image/webp" multiple={max > 1} className="hidden"
             onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
    </div>
  );
}

export default function Ugc() {
  const qc = useQueryClient();
  const models = useQuery({ queryKey: ["ugc-models"], queryFn: () => api<{ video: ModelSummary[]; image: ModelSummary[] }>("/api/ugc/models") });
  const [url, setUrl] = useState("");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [notes, setNotes] = useState("");
  const [tone, setTone] = useState("honest");
  const [seconds, setSeconds] = useState(15);
  const [actorMode, setActorMode] = useState<"ai" | "photo">("ai");
  const [actorNotes, setActorNotes] = useState("");
  const [actorPhoto, setActorPhoto] = useState<Photo[]>([]);
  const [video, setVideo] = useState("");
  const [image, setImage] = useState("");
  const [subtitles, setSubtitles] = useState(true);
  const [instructions, setInstructions] = useState("");

  useEffect(() => {
    if (models.data?.video.length && !models.data.video.some((m) => m.endpoint_id === video)) setVideo(models.data.video[0].endpoint_id);
    if (models.data?.image.length && !models.data.image.some((m) => m.endpoint_id === image)) setImage(models.data.image[0].endpoint_id);
  }, [models.data, video, image]);

  const jobs = useQuery({
    queryKey: ["jobs", "ugc"],
    queryFn: () => api<{ items: Job[] }>("/api/jobs?kind=ugc"),
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.status === "queued" || j.status === "running") ? 4000 : 20000),
  });

  const start = useMutation({
    mutationFn: () => api<Job>("/api/ugc", {
      method: "POST",
      json: { url: url.trim(), image_keys: photos.map((p) => p.key), notes, tone, seconds, subtitles, instructions,
              endpoint_id: video, actor_key: actorMode === "photo" ? actorPhoto[0]?.key ?? "" : "",
              actor_notes: actorMode === "ai" ? actorNotes : "", image_endpoint_id: actorMode === "ai" ? image : "" },
    }),
    onSuccess: () => {
      toast.success("Задача в очереди — ролик появится ниже и в библиотеке");
      setUrl(""); setPhotos([]); setNotes("");
      qc.invalidateQueries({ queryKey: ["jobs", "ugc"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const vm = models.data?.video.find((m) => m.endpoint_id === video);
  const im = models.data?.image.find((m) => m.endpoint_id === image);
  const cost = (vm?.price_per_second ?? 0) * seconds + (actorMode === "ai" ? im?.price_per_run ?? 0 : 0);
  const ready = (!!url.trim() || (photos.length > 0 && !!notes.trim())) && !!video &&
    (actorMode === "photo" ? actorPhoto.length > 0 : !!image);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader title="UGC-реклама" subtitle="Ролик «живой человек советует товар»: герой говорит на камеру телефона и держит товар." />

      <div className="card reveal space-y-5 p-5" style={stagger(0)}>
        <div>
          <span className="label">Ссылка на товар</span>
          <input className="input" placeholder="https://…" value={url} onChange={(e) => setUrl(e.target.value)} />
        </div>
        <div>
          <span className="label">Фото товара (необязательно со ссылкой, до 4)</span>
          <PhotoPicker photos={photos} max={4} onChange={setPhotos} label="Добавить фото товара" />
        </div>
        <div>
          <span className="label">{url.trim() ? "Что добавить о товаре (необязательно)" : "Описание товара (нужно без ссылки)"}</span>
          <textarea className="input h-20" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="название, главные плюсы, цена" />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <span className="label">Тон</span>
            <div className="flex flex-wrap gap-2">
              {TONES.map((t) => <button key={t.id} className={clsx("chip", tone === t.id && "chip-on")} onClick={() => setTone(t.id)}>{t.label}</button>)}
            </div>
          </div>
          <div>
            <span className="label">Длина</span>
            <div className="flex flex-wrap gap-2">
              {LENGTHS.map((l) => <button key={l} className={clsx("chip", seconds === l && "chip-on")} onClick={() => setSeconds(l)}>{l} с</button>)}
            </div>
          </div>
        </div>

        <div className="space-y-3 rounded-xl border border-line p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-2 flex items-center gap-2 text-sm font-medium"><UserRound size={15} /> Герой</span>
            <button className={clsx("chip", actorMode === "ai" && "chip-on")} onClick={() => setActorMode("ai")}>Нарисовать ИИ</button>
            <button className={clsx("chip", actorMode === "photo" && "chip-on")} onClick={() => setActorMode("photo")}>Своё фото</button>
          </div>
          {actorMode === "ai" ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <input className="input" value={actorNotes} onChange={(e) => setActorNotes(e.target.value)}
                     placeholder="например: девушка 25 лет, дома на кухне (или оставьте ИИ)" />
              <select className="input" value={image} onChange={(e) => setImage(e.target.value)}>
                {models.data?.image.map((m) => <option key={m.endpoint_id} value={m.endpoint_id}>{m.title}</option>)}
              </select>
            </div>
          ) : (
            <div>
              <PhotoPicker photos={actorPhoto} max={1} onChange={setActorPhoto} label="Фото героя" />
              <div className="mt-1 text-xs text-muted">Только человек, который согласен на ролик. Чужие лица и знаменитостей не используйте.</div>
            </div>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <span className="label">Видеомодель (снимает со звуком и речью)</span>
            <select className="input" value={video} onChange={(e) => setVideo(e.target.value)}>
              {models.data?.video.map((m) => (
                <option key={m.endpoint_id} value={m.endpoint_id}>
                  {m.title}{m.price_per_second !== null ? ` — ${usd(m.price_per_second)}/с` : " — цена не задана"}
                </option>
              ))}
            </select>
            {models.data && !models.data.video.length && <div className="mt-1 text-xs text-danger">Нет Seedance 2.0 reference to video — обновите каталог в админке</div>}
          </div>
          <div>
            <span className="label">Пожелания (необязательно)</span>
            <input className="input" value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="например: упомянуть скидку 10%" />
          </div>
        </div>

        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="accent-[var(--color-accent)]" checked={subtitles} onChange={(e) => setSubtitles(e.target.checked)} /> Субтитры по словам
        </label>

        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? <Loader2 size={16} className="animate-spin" /> : <UserRound size={16} />} Снять UGC
          </button>
          <span className="text-xs text-muted">{cost ? `≈ ${usd(cost)} в Higgsfield` : "Цены моделей не заданы в админке"} + сценарий и субтитры (центы)</span>
        </div>
      </div>

      <div className="space-y-3">
        {!jobs.data ? <SkeletonRows count={2} /> : jobs.data.items.length ? (
          jobs.data.items.map((j, i) => <JobCard key={j.id} job={j} i={i} queryKey={["jobs", "ugc"]} />)
        ) : (
          <EmptyState icon={UserRound} title="Пока нет UGC-роликов" text="Дайте ссылку на товар — ИИ напишет реплики, а Seedance снимет героя с товаром." />
        )}
      </div>
    </div>
  );
}
