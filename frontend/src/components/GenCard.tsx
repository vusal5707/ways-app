import { useRef } from "react";
import { AlertTriangle, Heart, Loader2 } from "lucide-react";
import clsx from "clsx";
import { ACTIVE, STATUS_LABEL, usd, type Generation } from "../lib/api";

export function Media({ gen, controls = false, className }: { gen: Generation; controls?: boolean; className?: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const file = gen.files[0];
  if (!file) return null;
  if (file.kind === "image") return <img src={file.url} alt={gen.prompt} className={clsx("w-full", className)} loading="lazy" />;
  if (file.kind === "audio") return <audio src={file.url} controls className="w-full" />;
  return (
    <video
      ref={ref}
      src={file.url}
      className={clsx("w-full", className)}
      muted={!controls}
      loop
      playsInline
      preload="metadata"
      controls={controls}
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
  const color = status === "completed" ? "bg-emerald-500" : ACTIVE.has(status) ? "bg-amber-400" : "bg-danger";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted">
      <span className={clsx("dot", color)} /> {STATUS_LABEL[status] ?? status}
    </span>
  );
}

export default function GenCard({ gen, onOpen }: { gen: Generation; onOpen?: () => void }) {
  const active = ACTIVE.has(gen.status);
  return (
    <button onClick={onOpen} className="card group block w-full overflow-hidden text-left transition hover:border-accent/60">
      {gen.files.length > 0 ? (
        <div className="relative bg-black">
          <Media gen={gen} />
          {gen.favorite && <Heart size={16} className="absolute right-2 top-2 fill-accent text-accent" />}
        </div>
      ) : (
        <div className="grid aspect-video place-items-center bg-surface-2 text-muted">
          {active ? <Loader2 className="animate-spin" /> : <AlertTriangle />}
        </div>
      )}
      <div className="space-y-1 p-3">
        <div className="line-clamp-2 text-sm">{gen.prompt || <span className="text-muted">Без промпта</span>}</div>
        <div className="flex items-center justify-between gap-2">
          <StatusBadge status={gen.status} />
          <span className="truncate text-xs text-muted">{gen.model_title}</span>
        </div>
        {gen.status === "completed" && <div className="text-xs text-muted">{usd(gen.cost)}</div>}
      </div>
    </button>
  );
}
