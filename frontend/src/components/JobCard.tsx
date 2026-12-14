/* Карточка многошаговой задачи (нарезка, видео из ссылки, UGC): шаг, прогресс, готовые ролики. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, RotateCcw, Trash2, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type Job } from "../lib/api";
import { Media } from "./GenCard";
import { Progress, stagger } from "./ui";

const JOB_STATUS: Record<string, string> = {
  queued: "В очереди", running: "В работе", completed: "Готово", failed: "Ошибка", canceled: "Отменено",
};
const DOT: Record<string, string> = {
  queued: "bg-warn dot-live", running: "bg-accent dot-live", completed: "bg-ok", failed: "bg-danger", canceled: "bg-zinc-500",
};

export default function JobCard({ job, queryKey, i = 0 }: { job: Job; queryKey: string[]; i?: number }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey });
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
  const caption = typeof job.result.caption === "string" ? job.result.caption : "";

  return (
    <div className="card reveal space-y-3 p-4" style={stagger(i)}>
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate font-medium" title={source}>{source}</div>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
            <span className={clsx("dot", DOT[job.status])} />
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
          <button className="btn btn-ghost" disabled={retry.isPending} onClick={() => retry.mutate()} title="Продолжить с того же шага">
            <RotateCcw size={14} /> Повторить
          </button>
        )}
        {!active && (
          <button className="btn btn-quiet btn-icon text-danger" title="Удалить задачу"
                  onClick={() => {
                    if (!confirm("Удалить задачу?")) return;
                    const withVideos = (job.clips?.length ?? 0) > 0 && confirm("Удалить и готовые ролики из библиотеки? «Отмена» — оставить ролики.");
                    remove.mutate(withVideos);
                  }}>
            <Trash2 size={15} />
          </button>
        )}
      </div>
      {active && <Progress value={job.status === "queued" && !job.progress ? null : job.progress} />}
      {job.error && job.status !== "canceled" && <div className="text-sm text-danger">{job.error}</div>}
      {!!job.scenes?.total && active && (
        <div className="text-xs text-muted">
          Сцены Higgsfield: готово {job.scenes.done} из {job.scenes.total}{job.scenes.failed ? `, с ошибкой ${job.scenes.failed}` : ""}
        </div>
      )}
      {caption && (
        <div className="flex items-start gap-2 rounded-xl bg-surface-2 p-3 text-sm">
          <div className="flex-1 whitespace-pre-wrap">{caption}</div>
          <button className="text-muted hover:text-main" title="Скопировать подпись"
                  onClick={() => { navigator.clipboard.writeText(caption); toast.success("Подпись скопирована"); }}>
            <Copy size={14} />
          </button>
        </div>
      )}
      {!!job.clips?.length && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {job.clips.map((g) => (
            <div key={g.id} className="overflow-hidden rounded-xl border border-line bg-surface-2">
              <div className="bg-black"><Media gen={g} controls className="aspect-[9/16] object-contain" /></div>
              <div className="space-y-1 p-2.5">
                <div className="line-clamp-2 text-sm">{g.prompt}</div>
                {g.params.score !== undefined && (
                  <div className="text-xs text-muted tabular-nums">
                    <span className="text-accent-strong">{Number(g.params.score)}/10</span> · {Math.round(Number(g.params.end) - Number(g.params.start))} с
                  </div>
                )}
                {!!g.params.reason && <div className="line-clamp-3 text-xs text-muted">{String(g.params.reason)}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
