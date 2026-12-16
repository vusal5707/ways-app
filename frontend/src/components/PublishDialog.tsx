import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Send, Sparkles, X } from "lucide-react";
import { Modal, SkeletonRows } from "./ui";
import { AspectIcon, bestFormat, formatOptions, useFormats } from "./Formats";
import clsx from "clsx";
import { toast } from "sonner";
import {
  api, fromLocalInput, PUBLISH_SETTINGS_KEY, toLocalInput, type Publication, type PublishSettings,
} from "../lib/api";

type Props = { open: boolean; generationId: string; pub?: Publication; onClose: () => void; onDone?: (p: Publication) => void };

export function usePublishSettings() {
  return useQuery({ queryKey: PUBLISH_SETTINGS_KEY, queryFn: () => api<PublishSettings>("/api/publish/settings") });
}

const tagsToText = (tags: string[]) => tags.map((t) => "#" + t).join(" ");
const textToTags = (text: string) => text.split(/[\s,]+/).map((t) => t.replace(/^#/, "").trim()).filter(Boolean);

/** Публикация ролика: соцсети, тексты, метка ИИ, одобрение и время. Для готовой публикации — правка. */
export default function PublishDialog(props: Props) {
  return (
    <Modal open={props.open} onClose={props.onClose} className="sm:max-w-2xl">
      {props.open && <Form {...props} />}
    </Modal>
  );
}

function Form({ generationId, pub, onClose, onDone }: Props) {
  const qc = useQueryClient();
  const settings = usePublishSettings();
  const conf = settings.data?.publish;
  const editing = !!pub;

  const [platforms, setPlatforms] = useState<string[] | null>(pub?.platforms ?? null);
  const [title, setTitle] = useState(pub?.title ?? "");
  const [caption, setCaption] = useState(pub?.caption ?? "");
  const [tags, setTags] = useState(pub ? tagsToText(pub.hashtags) : "");
  const [aiLabel, setAiLabel] = useState<boolean | null>(pub?.ai_label ?? null);
  const [approval, setApproval] = useState<boolean | null>(null);
  const [when, setWhen] = useState<"now" | "slot" | "at" | null>(pub ? pub.when : null);
  const [at, setAt] = useState(toLocalInput(pub?.scheduled_at ?? null));
  const [overrides, setOverrides] = useState<Record<string, string>>(pub?.overrides ?? {});
  const [hint, setHint] = useState("");
  // свой формат ролика для каждой сети (если ролик пересобран в другие форматы)
  const family = useFormats(generationId, !editing);
  const variants = formatOptions(family.data);
  const [formats, setFormats] = useState<Record<string, string>>({});

  const chosen = platforms ?? conf?.platforms ?? [];
  const approvalOn = approval ?? conf?.approval ?? true;
  const whenValue = when ?? conf?.when ?? "now";
  const hasFormats = !editing && variants.length > 1;
  const formatFor = (platform: string) => formats[platform] ?? bestFormat(platform, variants, generationId);
  const groups = hasFormats ? new Set(chosen.map(formatFor)).size : 1;

  const suggest = useMutation({
    mutationFn: () => api<{ title: string; caption: string; hashtags: string[] }>("/api/publications/caption", {
      method: "POST", json: { generation_id: generationId, hint, previous: caption, platforms: chosen } }),
    onSuccess: (c) => { setTitle(c.title); setCaption(c.caption); setTags(tagsToText(c.hashtags)); },
    onError: (e) => toast.error((e as Error).message),
  });

  const save = useMutation({
    mutationFn: () => {
      const body = {
        platforms: chosen, title, caption, hashtags: textToTags(tags), overrides,
        ai_label: aiLabel ?? undefined,
        scheduled_at: whenValue === "at" ? fromLocalInput(at) : undefined,
      };
      if (editing) return api<Publication>(`/api/publications/${pub!.id}`, { method: "PATCH", json: body });
      const perNetwork = hasFormats ? Object.fromEntries(chosen.map((id) => [id, formatFor(id)])) : {};
      return api<Publication & { created?: number }>("/api/publications", {
        method: "POST", json: { ...body, generation_id: generationId, approval: approvalOn, when: whenValue, formats: perNetwork } });
    },
    onSuccess: (p: Publication & { created?: number }) => {
      const many = p.created && p.created > 1 ? ` (${p.created} публикации — по формату на группу сетей)` : "";
      toast.success((editing ? "Сохранено" : approvalOn ? "Отправлено на одобрение" : "Публикация запланирована") + many);
      qc.invalidateQueries({ queryKey: ["publications"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone?.(p);
      onClose();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  if (!settings.data || !conf) {
    return <Shell onClose={onClose} title="Публикация"><div className="p-4"><SkeletonRows count={3} /></div></Shell>;
  }
  const names = settings.data.platforms;
  const missing = !settings.data.uploadpost_ready ? "В админке не добавлен ключ Upload-Post"
    : !conf.profile && !pub?.profile ? "В настройках публикации не выбран профиль Upload-Post" : "";

  return (
    <Shell onClose={onClose} title={editing ? "Изменить публикацию" : "Опубликовать"}>
      <div className="space-y-4 p-4 text-sm">
        {missing && <div className="rounded-xl border border-warn/30 bg-warn/10 p-3 text-warn">{missing}. Без этого ролик не уйдёт в соцсети.</div>}
        <div>
          <span className="label">Куда</span>
          <div className="flex flex-wrap gap-2">
            {Object.entries(names).map(([id, label]) => (
              <button key={id} className={clsx("chip", chosen.includes(id) && "chip-on")}
                      onClick={() => setPlatforms(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id])}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {hasFormats && chosen.length > 0 && (
          <div>
            <span className="label">Формат для каждой сети</span>
            <div className="space-y-1.5 rounded-xl border border-line bg-surface-2 p-2.5">
              {chosen.map((id) => (
                <div key={id} className="flex flex-wrap items-center gap-1.5">
                  <span className="w-24 shrink-0 text-xs text-muted">{names[id]}</span>
                  {variants.map((v) => (
                    <button key={v.id} className={clsx("chip !gap-1.5 !px-2 !py-0.5 text-xs", formatFor(id) === v.id && "chip-on")}
                            onClick={() => setFormats({ ...formats, [id]: v.id })}>
                      <AspectIcon aspect={v.aspect} /> {v.label}
                    </button>
                  ))}
                </div>
              ))}
              {groups > 1 && <div className="pt-1 text-xs text-muted">Разные форматы уйдут отдельными публикациями ({groups}) с одним текстом.</div>}
            </div>
          </div>
        )}

        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <span className="label !mb-0 flex-1">Текст</span>
            <input className="input !w-48 !py-1 text-xs" placeholder="что поменять (необязательно)" value={hint}
                   onChange={(e) => setHint(e.target.value)} />
            <button className="btn btn-ghost !py-1 text-xs" onClick={() => suggest.mutate()} disabled={suggest.isPending}>
              {suggest.isPending ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />} Написать ИИ
            </button>
          </div>
          <input className="input" placeholder="Заголовок (для YouTube обязателен)" maxLength={300} value={title}
                 onChange={(e) => setTitle(e.target.value)} />
          <textarea className="input min-h-24" placeholder={editing ? "Подпись" : "Подпись. Оставьте пустой — ИИ напишет сам"}
                    value={caption} onChange={(e) => setCaption(e.target.value)} />
          <input className="input" placeholder="#хештеги через пробел" value={tags} onChange={(e) => setTags(e.target.value)} />
          <details>
            <summary className="cursor-pointer text-xs text-muted">Свой текст для отдельных сетей</summary>
            <div className="mt-2 space-y-2">
              {chosen.map((id) => (
                <textarea key={id} className="input min-h-16 text-xs" placeholder={`${names[id]}: если пусто — общий текст`}
                          value={overrides[id] ?? ""} onChange={(e) => setOverrides({ ...overrides, [id]: e.target.value })} />
              ))}
            </div>
          </details>
        </div>

        <div className="flex flex-wrap gap-4">
          <div>
            <span className="label">Метка «Создано ИИ»</span>
            <div className="flex gap-2">
              {[true, false].map((v) => (
                <button key={String(v)} className={clsx("chip", (aiLabel ?? pub?.ai_label ?? true) === v && "chip-on")}
                        onClick={() => setAiLabel(v)}>{v ? "Ставить" : "Нет"}</button>
              ))}
            </div>
          </div>
          {!editing && (
            <div>
              <span className="label">Перед публикацией</span>
              <div className="flex gap-2">
                <button className={clsx("chip", approvalOn && "chip-on")} onClick={() => setApproval(true)}>Спросить меня</button>
                <button className={clsx("chip", !approvalOn && "chip-on")} onClick={() => setApproval(false)}>Сразу</button>
              </div>
            </div>
          )}
        </div>

        <div>
          <span className="label">{approvalOn && !editing ? "Когда публиковать после «да»" : "Когда публиковать"}</span>
          <div className="flex flex-wrap items-center gap-2">
            {!editing && <button className={clsx("chip", whenValue === "now" && "chip-on")} onClick={() => setWhen("now")}>Сразу</button>}
            {!editing && (
              <button className={clsx("chip", whenValue === "slot" && "chip-on")} onClick={() => setWhen("slot")}>
                В ближайший слот {conf.slots.length ? `(${conf.slots.join(", ")})` : ""}
              </button>
            )}
            <button className={clsx("chip", whenValue === "at" && "chip-on")} onClick={() => setWhen("at")}>Точное время</button>
            {whenValue === "at" && (
              <input type="datetime-local" className="input !w-auto" value={at} onChange={(e) => setAt(e.target.value)} />
            )}
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button className="btn btn-ghost" onClick={onClose}>Отмена</button>
          <button className="btn btn-primary" disabled={!chosen.length || save.isPending || (whenValue === "at" && !at)}
                  onClick={() => save.mutate()}>
            {save.isPending ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
            {editing ? "Сохранить" : approvalOn ? "На одобрение" : "Запланировать"}
          </button>
        </div>
      </div>
    </Shell>
  );
}

function Shell({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <>
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/90 px-4 py-3 backdrop-blur">
        <div className="font-medium">{title}</div>
        <button className="btn btn-quiet btn-icon" onClick={onClose}><X size={18} /></button>
      </div>
      {children}
    </>
  );
}
