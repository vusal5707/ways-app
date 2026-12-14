import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Link2, Loader2, MessageCircle, Send, Share2, Sparkles, Unlink } from "lucide-react";
import { Section, SkeletonRows } from "./ui";
import clsx from "clsx";
import { toast } from "sonner";
import { api, PUBLISH_SETTINGS_KEY, type Alerts, type PublishConf, type PublishSettings, type UpProfiles } from "../lib/api";
import { usePublishSettings } from "./PublishDialog";

const err = (e: unknown) => toast.error((e as Error).message);

function Toggle({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <button type="button" onClick={() => onChange(!on)}
              className={clsx("mt-0.5 h-5 w-9 shrink-0 rounded-full p-0.5 transition", on ? "bg-accent" : "bg-surface-2 ring-1 ring-line")}>
        <span className={clsx("block h-4 w-4 rounded-full bg-white transition", on && "translate-x-4")} />
      </button>
      <span>
        <span className="block text-sm">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}

function Telegram({ s, i }: { s: PublishSettings; i: number }) {
  const qc = useQueryClient();
  const link = useMutation({
    mutationFn: () => api<{ url: string; bot: string }>("/api/telegram/link", { method: "POST" }),
    onSuccess: (d) => {
      window.open(d.url, "_blank");
      toast.info(`Откройте бота @${d.bot} и нажмите «Запустить». Потом обновите страницу.`);
    },
    onError: err,
  });
  const unlink = useMutation({
    mutationFn: () => api<PublishSettings>("/api/telegram/link", { method: "DELETE" }),
    onSuccess: (d) => qc.setQueryData(PUBLISH_SETTINGS_KEY, d),
    onError: err,
  });
  const test = useMutation({
    mutationFn: () => api("/api/telegram/test", { method: "POST" }),
    onSuccess: () => toast.success("Сообщение отправлено"),
    onError: err,
  });
  const tg = s.telegram;
  return (
    <Section icon={MessageCircle} title="Telegram" i={i} aside="Ролики на одобрение с кнопками и уведомления">
      {!tg.bot_ready ? (
        <p className="text-sm text-muted">Бот ещё не подключён: владелец добавляет токен бота в админке, раздел «Ключи».</p>
      ) : tg.linked ? (
        <>
          <p className="flex items-center gap-2 text-sm"><span className="dot dot-live bg-ok" />Привязан{tg.username ? ` @${tg.username}` : tg.name ? ` (${tg.name})` : ""}. Ролики на одобрение и уведомления приходят туда.</p>
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-ghost" onClick={() => test.mutate()} disabled={test.isPending}><Send size={16} /> Проверить</button>
            <button className="btn btn-ghost" onClick={() => link.mutate()}><Link2 size={16} /> Привязать другой</button>
            <button className="btn btn-ghost text-danger" onClick={() => confirm("Отвязать Telegram?") && unlink.mutate()}><Unlink size={16} /> Отвязать</button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-muted">Привяжите Telegram, чтобы получать ролики на одобрение с кнопками «Опубликовать», «Позже», «Переделать».</p>
          <button className="btn btn-primary" onClick={() => link.mutate()} disabled={link.isPending}>
            {link.isPending ? <Loader2 size={16} className="animate-spin" /> : <Link2 size={16} />} Привязать Telegram
          </button>
        </>
      )}
    </Section>
  );
}

export default function PublishSettingsCard({ start = 0 }: { start?: number }) {
  const qc = useQueryClient();
  const settings = usePublishSettings();
  const profiles = useQuery({ queryKey: ["up-profiles"], queryFn: () => api<UpProfiles>("/api/publish/profiles"),
                              enabled: !!settings.data?.uploadpost_ready });
  const [conf, setConf] = useState<PublishConf | null>(null);
  const [alerts, setAlerts] = useState<Alerts | null>(null);
  const [slotText, setSlotText] = useState("");

  useEffect(() => {
    if (settings.data && !conf) {
      setConf(settings.data.publish);
      setAlerts(settings.data.alerts);
      setSlotText(settings.data.publish.slots.join(", "));
    }
  }, [settings.data, conf]);

  const save = useMutation({
    mutationFn: () => api<PublishSettings>("/api/publish/settings", {
      method: "PUT",
      json: { publish: { ...conf, slots: slotText.split(/[\s,;]+/).filter(Boolean) }, alerts } }),
    onSuccess: (d) => {
      qc.setQueryData(PUBLISH_SETTINGS_KEY, d);
      setConf(d.publish);
      setSlotText(d.publish.slots.join(", "));
      toast.success("Настройки публикации сохранены");
    },
    onError: err,
  });

  if (!settings.data || !conf || !alerts) return <SkeletonRows count={3} />;
  const s = settings.data;
  const set = (patch: Partial<PublishConf>) => setConf({ ...conf, ...patch });
  const setCap = (patch: Partial<PublishConf["caption"]>) => setConf({ ...conf, caption: { ...conf.caption, ...patch } });
  const profile = profiles.data?.profiles.find((p) => p.username === conf.profile);
  const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [conf.timezone];

  return (
    <>
      <Telegram s={s} i={start} />
      <Section icon={Share2} title="Публикация" i={start + 1} aside="Куда и когда уходят ролики">
        {!s.uploadpost_ready ? (
          <p className="text-sm text-warn">Нет ключа Upload-Post: владелец добавляет его в админке, раздел «Ключи».</p>
        ) : (
          <div>
            <span className="label">Профиль Upload-Post</span>
            {profiles.data?.error && <p className="mb-2 text-sm text-danger">{profiles.data.error}</p>}
            <div className="flex flex-wrap gap-2">
              {profiles.data?.profiles.map((p) => (
                <button key={p.username} className={clsx("chip", conf.profile === p.username && "chip-on")}
                        onClick={() => set({ profile: p.username })}>
                  {p.display_name || p.username}
                </button>
              ))}
              {profiles.isLoading && <span className="text-sm text-muted">Загрузка профилей…</span>}
              {profiles.data && !profiles.data.error && !profiles.data.profiles.length && (
                <span className="text-sm text-muted">Профилей нет. Создайте профиль и подключите соцсети на app.upload-post.com.</span>
              )}
            </div>
            {profile && (
              <p className="mt-2 text-xs text-muted">
                Подключено: {Object.entries(profile.accounts).map(([k, a]) =>
                  `${s.platforms[k] ?? k}${a.reauth ? " (нужно переподключить)" : ""}`).join(", ") || "ничего"}
              </p>
            )}
          </div>
        )}

        <div>
          <span className="label">Соцсети по умолчанию</span>
          <div className="flex flex-wrap gap-2">
            {Object.entries(s.platforms).map(([id, label]) => {
              const on = conf.platforms.includes(id);
              const missing = profile && !profile.accounts[id];
              return (
                <button key={id} className={clsx("chip", on && "chip-on", missing && "opacity-50")}
                        title={missing ? "Не подключено в этом профиле" : undefined}
                        onClick={() => set({ platforms: on ? conf.platforms.filter((x) => x !== id) : [...conf.platforms, id] })}>
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-3">
          <Toggle on={conf.auto_send} onChange={(v) => set({ auto_send: v })} label="Каждый готовый ролик сразу на одобрение"
                  hint="Новое видео само появится в «Публикациях» и придёт в Telegram с подписью от ИИ" />
          <Toggle on={conf.approval} onChange={(v) => set({ approval: v })} label="Спрашивать перед публикацией"
                  hint="Если выключить, ролики, которые вы отправляете на публикацию с сайта, уйдут без вопроса" />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <span className="label">После «да» публиковать</span>
            <div className="flex gap-2">
              <button className={clsx("chip", conf.when === "now" && "chip-on")} onClick={() => set({ when: "now" })}>Сразу</button>
              <button className={clsx("chip", conf.when === "slot" && "chip-on")} onClick={() => set({ when: "slot" })}>В ближайший слот</button>
            </div>
          </div>
          <div>
            <span className="label">Слоты публикации</span>
            <input className="input" value={slotText} onChange={(e) => setSlotText(e.target.value)} placeholder="10:00, 19:00" />
          </div>
          <div>
            <span className="label">Часовой пояс</span>
            <select className="input" value={conf.timezone} onChange={(e) => set({ timezone: e.target.value })}>
              {zones.map((z) => <option key={z} value={z}>{z}</option>)}
            </select>
          </div>
        </div>

        <div className="grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
          <PlatformOptions conf={conf} set={set} />
        </div>
        <SaveButton save={save} />
      </Section>

      <Section icon={Sparkles} title="Подписи от ИИ" i={start + 2} aside="Модель для подписей выбирается в админке, «Модели ИИ»">
          <Toggle on={conf.caption.auto} onChange={(v) => setCap({ auto: v })} label="Писать подпись и хештеги автоматически" />
          <div className="grid gap-3 sm:grid-cols-2">
            <div><span className="label">Язык</span><input className="input" value={conf.caption.language} onChange={(e) => setCap({ language: e.target.value })} /></div>
            <div><span className="label">Тон</span><input className="input" value={conf.caption.tone} onChange={(e) => setCap({ tone: e.target.value })} placeholder="дерзкий, с юмором" /></div>
            <div>
              <span className="label">Длина</span>
              <div className="flex gap-2">
                {([["short", "Коротко"], ["medium", "Средне"], ["long", "Подробно"]] as const).map(([v, l]) => (
                  <button key={v} className={clsx("chip", conf.caption.length === v && "chip-on")} onClick={() => setCap({ length: v })}>{l}</button>
                ))}
              </div>
            </div>
            <div>
              <span className="label">Хештегов: {conf.caption.hashtags}</span>
              <input type="range" min={0} max={15} value={conf.caption.hashtags} onChange={(e) => setCap({ hashtags: Number(e.target.value) })} />
            </div>
          </div>
          <Toggle on={conf.caption.emoji} onChange={(v) => setCap({ emoji: v })} label="Эмодзи в подписи" />
          <div><span className="label">Подпись в конце каждого поста</span><input className="input" value={conf.caption.signature} onChange={(e) => setCap({ signature: e.target.value })} placeholder="Ссылка в профиле 👆" /></div>
          <div><span className="label">Пожелания для ИИ</span><textarea className="input min-h-16" value={conf.caption.extra} onChange={(e) => setCap({ extra: e.target.value })} placeholder="Например: обращаться на «ты», заканчивать вопросом к зрителю" /></div>

        <SaveButton save={save} />
      </Section>

      <Section icon={Bell} title="Уведомления" i={start + 3} aside="Приходят в привязанный Telegram">
        <div className="space-y-3">
          <Toggle on={alerts.gen_failed} onChange={(v) => setAlerts({ ...alerts, gen_failed: v })} label="Ролик не получился" />
          <Toggle on={alerts.pub_failed} onChange={(v) => setAlerts({ ...alerts, pub_failed: v })} label="Публикация не удалась" />
          <Toggle on={alerts.published} onChange={(v) => setAlerts({ ...alerts, published: v })} label="Ролик опубликован" />
          <Toggle on={alerts.system} onChange={(v) => setAlerts({ ...alerts, system: v })} label="Сервер: мало места на диске" />
        </div>

        <SaveButton save={save} />
      </Section>
    </>
  );
}

function SaveButton({ save }: { save: { mutate: () => void; isPending: boolean } }) {
  return (
    <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
      {save.isPending && <Loader2 size={16} className="animate-spin" />} Сохранить
    </button>
  );
}

function PlatformOptions({ conf, set }: { conf: PublishConf; set: (p: Partial<PublishConf>) => void }) {
  return (
    <>
          <div>
            <span className="label">YouTube</span>
            <select className="input" value={conf.youtube_privacy} onChange={(e) => set({ youtube_privacy: e.target.value as PublishConf["youtube_privacy"] })}>
              <option value="public">Открытый доступ</option>
              <option value="unlisted">По ссылке</option>
              <option value="private">Приватный</option>
            </select>
          </div>
          <div>
            <span className="label">TikTok</span>
            <select className="input" value={conf.tiktok_privacy} onChange={(e) => set({ tiktok_privacy: e.target.value })}>
              <option value="">Как в аккаунте</option>
              <option value="PUBLIC_TO_EVERYONE">Всем</option>
              <option value="FOLLOWER_OF_CREATOR">Подписчикам</option>
              <option value="MUTUAL_FOLLOW_FRIENDS">Друзьям</option>
              <option value="SELF_ONLY">Только мне</option>
            </select>
          </div>
          <div>
            <span className="label">Instagram</span>
            <div className="flex gap-2">
              <button className={clsx("chip", conf.instagram_type === "REELS" && "chip-on")} onClick={() => set({ instagram_type: "REELS" })}>Reels</button>
              <button className={clsx("chip", conf.instagram_type === "STORIES" && "chip-on")} onClick={() => set({ instagram_type: "STORIES" })}>Stories</button>
            </div>
          </div>
          <div><span className="label">Первый комментарий</span><input className="input" value={conf.first_comment} onChange={(e) => set({ first_comment: e.target.value })} placeholder="необязательно" /></div>
    </>
  );
}
