import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, Heart, RotateCcw, Search, Send, Trash2, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { ACTIVE, api, usd, type Generation } from "../lib/api";
import GenCard, { Media, StatusBadge } from "../components/GenCard";
import PublishDialog from "../components/PublishDialog";

const FILTERS = [
  { id: "all", label: "Все" },
  { id: "video", label: "Видео" },
  { id: "image", label: "Картинки" },
  { id: "favorite", label: "Избранное" },
  { id: "active", label: "В работе" },
  { id: "failed", label: "Ошибки" },
];

function query(filter: string, q: string, page: number) {
  const p = new URLSearchParams({ page: String(page), per_page: "40" });
  if (filter === "video" || filter === "image") p.set("category", filter);
  if (filter === "favorite") p.set("favorite", "true");
  if (filter === "active" || filter === "failed") p.set("status", filter);
  if (q) p.set("q", q);
  return `/api/generations?${p}`;
}

function Detail({ gen, onClose }: { gen: Generation; onClose: () => void }) {
  const qc = useQueryClient();
  const [publish, setPublish] = useState(false);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["library"] });
    qc.invalidateQueries({ queryKey: ["queue"] });
  };
  const patch = useMutation({
    mutationFn: (data: Partial<Generation>) => api<Generation>(`/api/generations/${gen.id}`, { method: "PATCH", json: data }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api(`/api/generations/${gen.id}`, { method: "DELETE" }),
    onSuccess: () => { toast.success("Удалено"); refresh(); onClose(); },
    onError: (e) => toast.error((e as Error).message),
  });
  const retry = useMutation({
    mutationFn: () => api(`/api/generations/${gen.id}/retry`, { method: "POST" }),
    onSuccess: () => { toast.success("Запущено снова"); refresh(); onClose(); },
    onError: (e) => toast.error((e as Error).message),
  });
  const cancel = useMutation({
    mutationFn: () => api(`/api/generations/${gen.id}/cancel`, { method: "POST" }),
    onSuccess: () => { toast.success("Отменено"); refresh(); onClose(); },
    onError: (e) => toast.error((e as Error).message),
  });
  const file = gen.files[0];

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4" onClick={onClose}>
      <div className="card max-h-[92vh] w-full max-w-4xl overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-line p-3">
          <StatusBadge status={gen.status} />
          <button onClick={onClose} className="text-muted hover:text-main"><X size={18} /></button>
        </div>
        <div className="grid gap-4 p-4 md:grid-cols-[1fr_280px]">
          <div className="overflow-hidden rounded-xl bg-black">
            {file ? <Media gen={gen} controls className="max-h-[70vh] object-contain" />
              : <div className="grid aspect-video place-items-center p-6 text-center text-sm text-muted">{gen.error || "Ещё генерируется…"}</div>}
          </div>
          <div className="space-y-3 text-sm">
            <div>
              <div className="label">Промпт</div>
              <div className="whitespace-pre-wrap">{gen.prompt || "—"}</div>
            </div>
            <div><div className="label">Модель</div>{gen.model_title}</div>
            <div className="flex gap-6">
              <div><div className="label">Цена</div>{usd(gen.cost || gen.estimated_cost)}</div>
              <div><div className="label">Создано</div>{new Date(gen.created_at).toLocaleString("ru")}</div>
            </div>
            <details>
              <summary className="cursor-pointer text-muted">Параметры</summary>
              <pre className="mt-2 overflow-x-auto rounded-lg bg-surface-2 p-2 text-xs">{JSON.stringify(gen.params, null, 2)}</pre>
            </details>
            <button className={clsx("chip", gen.ai_label && "chip-on")} onClick={() => patch.mutate({ ai_label: !gen.ai_label })}>
              Метка ИИ: {gen.ai_label ? "вкл" : "выкл"}
            </button>
            <div className="flex flex-wrap gap-2 pt-2">
              {file && gen.category === "video" && gen.status === "completed" && (
                <button className="btn btn-primary" onClick={() => setPublish(true)}><Send size={16} /> Опубликовать</button>
              )}
              {file && <a className="btn btn-ghost" href={file.url} download title="Скачать"><Download size={16} /></a>}
              <button className="btn btn-ghost" onClick={() => patch.mutate({ favorite: !gen.favorite })}>
                <Heart size={16} className={gen.favorite ? "fill-accent text-accent" : ""} />
              </button>
              <button className="btn btn-ghost" title="Скопировать промпт"
                      onClick={() => navigator.clipboard.writeText(gen.prompt).then(() => toast.success("Скопировано"))}>
                <Copy size={16} />
              </button>
              {!ACTIVE.has(gen.status) && <button className="btn btn-ghost" onClick={() => retry.mutate()} title="Повторить"><RotateCcw size={16} /></button>}
              {ACTIVE.has(gen.status) ? (
                <button className="btn btn-ghost" onClick={() => cancel.mutate()}>Отменить</button>
              ) : (
                <button className="btn btn-ghost text-danger" onClick={() => confirm("Удалить ролик и файл?") && remove.mutate()}>
                  <Trash2 size={16} />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
      {publish && <PublishDialog generationId={gen.id} onClose={() => setPublish(false)} />}
    </div>
  );
}

export default function Library() {
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Generation | null>(null);
  const data = useQuery({
    queryKey: ["library", filter, q, page],
    queryFn: () => api<{ items: Generation[]; total: number; per_page: number }>(query(filter, q, page)),
    refetchInterval: (s) => (s.state.data?.items.some((g) => ACTIVE.has(g.status)) ? 5000 : false),
  });
  const pages = data.data ? Math.max(1, Math.ceil(data.data.total / data.data.per_page)) : 1;

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-4 text-xl font-semibold">Библиотека</h1>
        {FILTERS.map((f) => (
          <button key={f.id} className={clsx("chip", filter === f.id && "chip-on")} onClick={() => { setFilter(f.id); setPage(1); }}>
            {f.label}
          </button>
        ))}
        <div className="flex-1" />
        <div className="flex items-center gap-2 rounded-xl border border-line bg-surface-2 px-3">
          <Search size={14} className="text-muted" />
          <input className="w-48 bg-transparent py-2 text-sm outline-none" placeholder="Поиск по промпту" value={q}
                 onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        </div>
      </div>
      <div className="masonry">
        {data.data?.items.map((g) => <GenCard key={g.id} gen={g} onOpen={() => setOpen(g)} />)}
      </div>
      {data.data && !data.data.items.length && <div className="card p-10 text-center text-muted">Пока пусто</div>}
      {pages > 1 && (
        <div className="flex justify-center gap-2">
          <button className="btn btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>Назад</button>
          <span className="self-center text-sm text-muted">{page} / {pages}</span>
          <button className="btn btn-ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>Дальше</button>
        </div>
      )}
      {open && <Detail gen={data.data?.items.find((g) => g.id === open.id) ?? open} onClose={() => setOpen(null)} />}
    </div>
  );
}
