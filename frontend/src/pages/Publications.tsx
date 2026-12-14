import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Check, ExternalLink, Pencil, RotateCcw, Send, Trash2, Undo2, Wand2 } from "lucide-react";
import { motion } from "motion/react";
import { EmptyState, PageHeader, SkeletonRows, stagger } from "../components/ui";
import clsx from "clsx";
import { toast } from "sonner";
import { api, fmtDate, PUB_COLOR, PUB_LABEL, type Publication } from "../lib/api";
import PublishDialog, { usePublishSettings } from "../components/PublishDialog";

const GROUPS = [
  { id: "awaiting", label: "Ждут решения" },
  { id: "scheduled", label: "В расписании" },
  { id: "done", label: "Опубликовано" },
  { id: "failed", label: "Ошибки" },
  { id: "closed", label: "Отклонённые" },
];

type List = { items: Publication[]; total: number; counts: Record<string, number> };

function dayKey(p: Publication) {
  const iso = p.status === "scheduled" || p.status === "publishing" ? p.scheduled_at : p.published_at ?? p.created_at;
  return iso ? new Date(iso).toLocaleDateString("ru", { weekday: "long", day: "numeric", month: "long" }) : "";
}

function PubCard({ p, names, i }: { p: Publication; names: Record<string, string>; i: number }) {
  const qc = useQueryClient();
  const [edit, setEdit] = useState(false);
  const act = useMutation({
    mutationFn: ({ path, json }: { path: string; json?: unknown }) =>
      api<Publication>(`/api/publications/${p.id}/${path}`, { method: "POST", json: json ?? {} }),
    onSuccess: (_d, v) => {
      const msg: Record<string, string> = { approve: "Одобрено", reject: "Отклонено", cancel: "Снято с расписания",
                                            retry: "Пробуем ещё раз", redo: "Ролик переделывается" };
      toast.success(msg[v.path] ?? "Готово");
      qc.invalidateQueries({ queryKey: ["publications"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const g = p.generation;
  const busy = act.isPending;

  return (
    <div className="card card-hover reveal flex gap-3 p-3" style={stagger(i)}>
      <div className="w-24 shrink-0 overflow-hidden rounded-xl bg-black/90 sm:w-28">
        {g?.video_url ? <video src={g.video_url} className="aspect-[9/16] h-full w-full object-cover" muted playsInline preload="metadata"
                               onMouseEnter={(e) => e.currentTarget.play()} onMouseLeave={(e) => e.currentTarget.pause()} />
          : <div className="grid aspect-[9/16] place-items-center text-xs text-muted">{g?.status === "completed" ? "нет видео" : "ролик готовится"}</div>}
      </div>
      <div className="min-w-0 flex-1 space-y-2 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs text-muted">
            <span className={clsx("dot", PUB_COLOR[p.status], ["new", "publishing"].includes(p.status) && "dot-live")} />{PUB_LABEL[p.status]}
          </span>
          {p.scheduled_at && (p.status === "scheduled" || p.status === "publishing") && (
            <span className="flex items-center gap-1 text-xs text-sky-400"><CalendarClock size={12} />{fmtDate(p.scheduled_at)}</span>
          )}
          {p.published_at && <span className="text-xs text-muted">{fmtDate(p.published_at)}</span>}
          {p.telegram && <span className="text-xs text-muted">· в Telegram</span>}
          {p.source === "redo" && <span className="text-xs text-muted">· переделка</span>}
        </div>
        <div className="font-medium">{p.title || <span className="text-muted">{p.status === "new" ? "Подпись пишется…" : "Без заголовка"}</span>}</div>
        {p.text && <div className="line-clamp-3 whitespace-pre-wrap text-muted">{p.text}</div>}
        <div className="flex flex-wrap gap-1.5">
          {p.platforms.map((id) => {
            const r = p.results.find((x) => x.platform === id);
            return (
              <span key={id} className={clsx("rounded-full border px-2 py-0.5 text-xs",
                r ? (r.success ? "border-ok/40 bg-ok/10 text-ok" : "border-danger/40 bg-danger/10 text-danger") : "border-line text-muted")}
                    title={r?.error || undefined}>
                {r?.url ? <a href={r.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1">{names[id] ?? id}<ExternalLink size={10} /></a>
                  : names[id] ?? id}
              </span>
            );
          })}
          {p.ai_label && <span className="rounded-full border border-line px-2 py-0.5 text-xs text-muted">метка ИИ</span>}
        </div>
        {p.error && <div className="text-xs text-danger">{p.error}</div>}
        <div className="flex flex-wrap gap-2 pt-1">
          {p.status === "awaiting" && <>
            <button className="btn btn-primary !py-1.5" disabled={busy} onClick={() => act.mutate({ path: "approve", json: { when: "now" } })}>
              <Check size={15} /> Опубликовать
            </button>
            <button className="btn btn-ghost !py-1.5" disabled={busy} onClick={() => act.mutate({ path: "approve", json: { when: "slot" } })}>
              <CalendarClock size={15} /> В слот
            </button>
          </>}
          {["new", "awaiting", "scheduled"].includes(p.status) && (
            <button className="btn btn-ghost !py-1.5" onClick={() => setEdit(true)}><Pencil size={15} /> Изменить</button>
          )}
          {p.status === "scheduled" && <>
            <button className="btn btn-ghost !py-1.5" disabled={busy} onClick={() => act.mutate({ path: "approve", json: { when: "now" } })}>
              <Send size={15} /> Сейчас
            </button>
            <button className="btn btn-ghost !py-1.5" disabled={busy} onClick={() => act.mutate({ path: "cancel" })}><Undo2 size={15} /> Снять</button>
          </>}
          {(p.status === "awaiting" || p.status === "new") && <>
            <button className="btn btn-ghost !py-1.5" disabled={busy}
                    onClick={() => confirm("Сделать ролик заново? Это новая генерация, она стоит денег.") && act.mutate({ path: "redo" })}>
              <Wand2 size={15} /> Переделать
            </button>
            <button className="btn btn-ghost !py-1.5 text-danger" disabled={busy} onClick={() => act.mutate({ path: "reject" })}>
              <Trash2 size={15} />
            </button>
          </>}
          {(p.status === "failed" || p.status === "partial") && (
            <button className="btn btn-ghost !py-1.5" disabled={busy} onClick={() => act.mutate({ path: "retry" })}>
              <RotateCcw size={15} /> Повторить {p.status === "partial" ? "где не вышло" : ""}
            </button>
          )}
        </div>
      </div>
      <PublishDialog open={edit} generationId={p.generation_id} pub={p} onClose={() => setEdit(false)} />
    </div>
  );
}

export default function Publications() {
  const [group, setGroup] = useState("awaiting");
  const settings = usePublishSettings();
  const data = useQuery({
    queryKey: ["publications", group],
    queryFn: () => api<List>(`/api/publications?group=${group}`),
    refetchInterval: 10_000,
  });
  const names = settings.data?.platforms ?? {};
  const s = settings.data;
  const warn = s && (!s.uploadpost_ready ? "Нет ключа Upload-Post — добавьте его в админке."
    : !s.publish.profile ? "Не выбран профиль Upload-Post." : !s.telegram.linked ? "Telegram не привязан — ролики на одобрение будут только здесь." : "");

  let lastDay = "";
  const items = data.data?.items;
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <PageHeader title="Публикации" subtitle="Одобрение, расписание и результаты в соцсетях" />
      <div className="no-scrollbar -mx-4 flex gap-1 overflow-x-auto px-4 md:mx-0 md:px-0">
        {GROUPS.map((g) => (
          <button key={g.id} onClick={() => setGroup(g.id)}
                  className={clsx("relative shrink-0 rounded-full px-3.5 py-1.5 text-sm transition-colors",
                    group === g.id ? "text-main" : "text-muted hover:text-main")}>
            {group === g.id && <motion.span layoutId="pub-tab" className="absolute inset-0 rounded-full border border-accent/40 bg-accent/12"
                                            transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
            <span className="relative">{g.label}</span>
            {!!data.data?.counts[g.id] && <span className="relative ml-1.5 text-xs tabular-nums text-muted">{data.data.counts[g.id]}</span>}
          </button>
        ))}
      </div>
      {warn && (
        <div className="card reveal flex items-center justify-between gap-3 border-warn/30 bg-warn/5 p-3 text-sm text-warn">
          {warn}<Link to="/settings" className="shrink-0 text-accent-strong">Настройки →</Link>
        </div>
      )}
      {!items && <SkeletonRows count={3} />}
      <div className="space-y-3" key={group}>
        {items?.map((p, i) => {
          const day = group === "scheduled" || group === "done" ? dayKey(p) : "";
          const header = day && day !== lastDay ? day : "";
          lastDay = day || lastDay;
          return (
            <div key={p.id} className="space-y-2">
              {header && <div className="pt-2 text-xs font-medium uppercase tracking-wide text-muted">{header}</div>}
              <PubCard p={p} names={names} i={i} />
            </div>
          );
        })}
      </div>
      {items && !items.length && (
        <EmptyState icon={Send} title={group === "awaiting" ? "Нет роликов на одобрении" : "Пусто"}
                    text={group === "awaiting" ? "Готовые ролики появятся здесь и в Telegram." : undefined}>
          {group === "awaiting" && <Link to="/library" className="btn btn-ghost">Открыть библиотеку</Link>}
        </EmptyState>
      )}
    </div>
  );
}
