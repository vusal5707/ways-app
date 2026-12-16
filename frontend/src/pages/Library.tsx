import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, Film, Heart, RotateCcw, Search, Send, Trash2, X } from "lucide-react";
import { motion } from "motion/react";
import clsx from "clsx";
import { toast } from "sonner";
import { ACTIVE, api, usd, type Generation } from "../lib/api";
import GenCard, { Media, StatusBadge, useLiveProgress } from "../components/GenCard";
import { EmptyState, Modal, PageHeader, Progress, SkeletonCards } from "../components/ui";
import PublishDialog from "../components/PublishDialog";
import { FormatsPanel } from "../components/Formats";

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

function Detail({ gen, onClose, onOpen }: { gen: Generation; onClose: () => void; onOpen: (g: Generation) => void }) {
  const progress = useLiveProgress(gen);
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
    <>
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <StatusBadge status={gen.status} />
          <button onClick={onClose} className="btn btn-quiet btn-icon"><X size={18} /></button>
        </div>
        <div className="grid gap-4 p-4 md:grid-cols-[1fr_280px]">
          <div className="overflow-hidden rounded-xl bg-black/90">
            {file ? <Media gen={gen} controls className="max-h-[70vh] object-contain" />
              : ACTIVE.has(gen.status) ? (
                <div className="grid aspect-video place-items-center p-6">
                  <div className="w-2/3 space-y-3 text-center text-sm text-muted">
                    {gen.status === "queued" ? "В очереди…" : `Генерируется · ${Math.round(progress ?? 0)}%`}
                    <Progress value={progress} />
                  </div>
                </div>
              ) : <div className="grid aspect-video place-items-center p-6 text-center text-sm text-danger/90">{gen.error || "Ошибка"}</div>}
          </div>
          <div className="space-y-3 text-sm">
            <div>
              <div className="label">Промпт</div>
              <div className="whitespace-pre-wrap leading-relaxed">{gen.prompt || "—"}</div>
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
              {!ACTIVE.has(gen.status) && !gen.endpoint_id.startsWith("ways/") && <button className="btn btn-ghost" onClick={() => retry.mutate()} title="Повторить"><RotateCcw size={16} /></button>}
              {ACTIVE.has(gen.status) ? (
                <button className="btn btn-ghost" onClick={() => cancel.mutate()}>Отменить</button>
              ) : (
                <button className="btn btn-ghost text-danger" onClick={() => confirm("Удалить ролик и файл?") && remove.mutate()}>
                  <Trash2 size={16} />
                </button>
              )}
            </div>
            <FormatsPanel gen={gen} onOpen={onOpen} />
          </div>
        </div>
        <PublishDialog open={publish} generationId={gen.id} onClose={() => setPublish(false)} />
    </>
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

  const items = data.data?.items;
  return (
    <div className="space-y-5">
      <PageHeader title="Библиотека" subtitle={data.data ? `${data.data.total} шт.` : " "}>
        <div className="flex flex-1 items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 transition sm:flex-none focus-within:border-accent focus-within:shadow-[0_0_0_3px_rgba(139,92,246,.2)]">
          <Search size={14} className="text-muted" />
          <input className="w-full bg-transparent py-2 text-sm outline-none sm:w-56" placeholder="Поиск по промпту" value={q}
                 onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        </div>
      </PageHeader>
      <div className="no-scrollbar -mx-4 flex gap-1 overflow-x-auto px-4 md:mx-0 md:px-0">
        {FILTERS.map((f) => (
          <button key={f.id} onClick={() => { setFilter(f.id); setPage(1); }}
                  className={clsx("relative shrink-0 rounded-full px-3.5 py-1.5 text-sm transition-colors",
                    filter === f.id ? "text-main" : "text-muted hover:text-main")}>
            {filter === f.id && <motion.span layoutId="lib-filter" className="absolute inset-0 rounded-full border border-accent/40 bg-accent/12"
                                             transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
            <span className="relative">{f.label}</span>
          </button>
        ))}
      </div>
      {!items ? <SkeletonCards count={8} masonry /> : items.length ? (
        <div className="masonry" key={`${filter}-${q}-${page}`}>
          {items.map((g, i) => <GenCard key={g.id} gen={g} i={i} onOpen={() => setOpen(g)} />)}
        </div>
      ) : (
        <EmptyState icon={Film} title={q ? "Ничего не найдено" : "Пока пусто"} text={q ? "Попробуйте другие слова." : "Здесь будут все ваши ролики и картинки."} />
      )}
      {pages > 1 && (
        <div className="flex justify-center gap-2">
          <button className="btn btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>Назад</button>
          <span className="self-center text-sm text-muted tabular-nums">{page} / {pages}</span>
          <button className="btn btn-ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>Дальше</button>
        </div>
      )}
      <Modal open={!!open} onClose={() => setOpen(null)} className="sm:max-w-4xl">
        {open && <Detail key={open.id} gen={items?.find((g) => g.id === open.id) ?? open} onClose={() => setOpen(null)} onOpen={setOpen} />}
      </Modal>
    </div>
  );
}
