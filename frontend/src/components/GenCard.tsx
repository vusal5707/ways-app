import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Heart, Play } from "lucide-react";
import clsx from "clsx";
import { ACTIVE, STATUS_LABEL, usd, type Generation } from "../lib/api";
import { Progress, stagger } from "./ui";

export function Media({ gen, controls = false, className }: { gen: Generation; controls?: boolean; className?: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [loaded, setLoaded] = useState(false);
  const file = gen.files[0];
  if (!file) return null;
  const cls = clsx("media-fade w-full", loaded && "loaded", className);
  if (file.kind === "image") return <img src={file.url} alt={gen.prompt} className={cls} loading="lazy" onLoad={() => setLoaded(true)} />;
  if (file.kind === "audio") return <audio src={file.url} controls className="w-full" />;
  return (
    <video
      ref={ref}
      src={file.url}
      className={cls}
      muted={!controls}
      loop
      playsInline
      preload="metadata"
      controls={controls}
      autoPlay={controls}
      onLoadedData={() => setLoaded(true)}
      onLoadedMetadata={() => setLoaded(true)}
      onMouseEnter={() => !controls && ref.current?.play().catch(() => {})}
      onMouseLeave={() => {
        if (!controls && ref.current) {
          ref.current.pause();
          ref.current.currentTime = 0;
        }
      }}
    />
  );
}

export function StatusBadge({ status }: { status: Generation["status"] }) {
  const active = ACTIVE.has(status);
  const color = status === "completed" ? "bg-ok" : active ? "bg-warn" : "bg-danger";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted">
      <span className={clsx("dot", color, active && "dot-live")} /> {STATUS_LABEL[status] ?? status}
    </span>
  );
}

/** Примерный прогресс по времени: быстро растёт в начале и плавно приближается к 95% */
export function useLiveProgress(gen: Generation) {
  const active = gen.status === "submitted";
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
  if (gen.status === "queued") return null;
  if (!active) return 100;
  const sec = Math.max(0, (now - new Date(gen.created_at).getTime()) / 1000);
  return Math.min(95, 100 * (1 - Math.exp(-sec / 90)));
}

function Pending({ gen }: { gen: Generation }) {
  const progress = useLiveProgress(gen);
  return (
    <div className="relative grid aspect-[4/5] place-items-center overflow-hidden bg-surface-2">
      <div className="absolute inset-0 opacity-60"
           style={{ background: "radial-gradient(60% 50% at 50% 40%, rgba(139,92,246,.35), transparent 70%)" }} />
      <div className="skeleton absolute inset-0 !rounded-none !bg-transparent" />
      <div className="relative w-2/3 space-y-3 text-center">
        <div className="text-xs text-muted">{gen.status === "queued" ? "В очереди…" : `Генерируется · ${Math.round(progress ?? 0)}%`}</div>
        <Progress value={progress} />
      </div>
    </div>
  );
}

export default function GenCard({ gen, onOpen, i = 0 }: { gen: Generation; onOpen?: () => void; i?: number }) {
  const active = ACTIVE.has(gen.status);
  const isVideo = gen.files[0]?.kind === "video";
  return (
    <button onClick={onOpen} style={stagger(i)}
            className="card card-hover reveal group block w-full overflow-hidden text-left">
      {gen.files.length > 0 ? (
        <div className="relative overflow-hidden bg-black">
          <Media gen={gen} className="transition-transform duration-700 group-hover:scale-[1.03]" />
          <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/50 via-transparent to-transparent opacity-0 transition-opacity duration-300 group-hover:opacity-100" />
          {isVideo && (
            <span className="pointer-events-none absolute bottom-2 left-2 grid h-7 w-7 place-items-center rounded-full bg-black/50 text-white backdrop-blur transition-opacity group-hover:opacity-0">
              <Play size={12} className="ml-0.5 fill-white" />
            </span>
          )}
          {gen.endpoint_id === "ways/reformat" && typeof gen.params.aspect === "string" && (
            <span className="absolute left-2 top-2 rounded-md bg-black/55 px-1.5 py-0.5 text-[11px] font-medium text-white backdrop-blur">
              {gen.params.aspect}
            </span>
          )}
          {gen.favorite && <Heart size={16} className="absolute right-2 top-2 fill-accent text-accent drop-shadow" />}
        </div>
      ) : active ? (
        <Pending gen={gen} />
      ) : (
        <div className="grid aspect-video place-items-center bg-danger/5 text-danger/80">
          <div className="flex flex-col items-center gap-2 px-4 text-center">
            <AlertTriangle size={20} />
            <span className="line-clamp-2 text-xs">{gen.error || STATUS_LABEL[gen.status]}</span>
          </div>
        </div>
      )}
      <div className="space-y-1.5 p-3">
        <div className="line-clamp-2 text-sm leading-snug">{gen.prompt || <span className="text-muted">Без промпта</span>}</div>
        <div className="flex items-center justify-between gap-2">
          <StatusBadge status={gen.status} />
          <span className="truncate text-xs text-muted">
            {gen.status === "completed" ? `${usd(gen.cost)} · ` : ""}{gen.model_title}
          </span>
        </div>
      </div>
    </button>
  );
}
