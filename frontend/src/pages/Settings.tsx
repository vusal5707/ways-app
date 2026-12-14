import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { toast } from "sonner";
import { api, type Me } from "../lib/api";
import PublishSettingsCard from "../components/PublishSettings";

export default function Settings({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [name, setName] = useState(me.name);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");

  const save = useMutation({
    mutationFn: (data: Record<string, unknown>) => api<Me>("/api/auth/me", { method: "PATCH", json: data }),
    onSuccess: (data) => { qc.setQueryData(["me"], data); toast.success("Сохранено"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const password = useMutation({
    mutationFn: () => api("/api/auth/password", { method: "POST", json: { current, new: next } }),
    onSuccess: () => { toast.success("Пароль изменён"); setCurrent(""); setNext(""); },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <h1 className="text-xl font-semibold">Настройки</h1>
      <div className="card space-y-4 p-5">
        <div>
          <span className="label">Имя</span>
          <div className="flex gap-2">
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn btn-ghost" onClick={() => save.mutate({ name })}>Сохранить</button>
          </div>
        </div>
        <div>
          <span className="label">Тема</span>
          <div className="flex gap-2">
            {(["dark", "light"] as const).map((t) => (
              <button key={t} className={clsx("chip", me.prefs.theme === t && "chip-on")} onClick={() => save.mutate({ theme: t })}>
                {t === "dark" ? "Тёмная" : "Светлая"}
              </button>
            ))}
          </div>
        </div>
        <div>
          <span className="label">Метка «Создано ИИ» по умолчанию</span>
          <div className="flex gap-2">
            {[true, false].map((v) => (
              <button key={String(v)} className={clsx("chip", me.prefs.ai_label === v && "chip-on")}
                      onClick={() => save.mutate({ ai_label: v })}>
                {v ? "Ставить" : "Не ставить"}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted">
            Можно поменять для каждого ролика. TikTok, YouTube и Instagram требуют помечать реалистичный ИИ-контент
            и могут поставить метку сами по данным файла.
          </p>
        </div>
      </div>
      <PublishSettingsCard />
      <div className="card space-y-3 p-5">
        <div className="font-medium">Смена пароля</div>
        <input className="input" type="password" placeholder="Текущий пароль" value={current} onChange={(e) => setCurrent(e.target.value)} />
        <input className="input" type="password" placeholder="Новый пароль, от 8 символов" value={next} onChange={(e) => setNext(e.target.value)} />
        <button className="btn btn-primary" disabled={!current || next.length < 8} onClick={() => password.mutate()}>Сменить пароль</button>
      </div>
    </div>
  );
}
