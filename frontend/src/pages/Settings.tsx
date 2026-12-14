import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { KeyRound, Monitor, Moon, Sun, Tag, User } from "lucide-react";
import { motion } from "motion/react";
import { PageHeader, stagger } from "../components/ui";
import { toast } from "sonner";
import { api, type Me } from "../lib/api";

function Section({ icon: Icon, title, i, children }: { icon: typeof User; title: string; i: number; children: React.ReactNode }) {
  return (
    <section className="card reveal grid gap-4 p-5 md:grid-cols-[200px_1fr]" style={stagger(i)}>
      <div className="flex items-center gap-2 self-start text-sm font-medium">
        <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent/12 text-accent-strong"><Icon size={14} /></span>{title}
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  )
}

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
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Настройки" subtitle={me.email} />
      <Section icon={User} title="Профиль" i={0}>
        <div>
          <span className="label">Имя</span>
          <div className="flex gap-2">
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn btn-ghost" disabled={name === me.name} onClick={() => save.mutate({ name })}>Сохранить</button>
          </div>
        </div>
      </Section>

      <Section icon={Monitor} title="Оформление" i={1}>
        <div className="grid grid-cols-2 gap-3">
          {(["dark", "light"] as const).map((t) => {
            const on = me.prefs.theme === t;
            return (
              <button key={t} onClick={() => save.mutate({ theme: t })}
                      className={clsx("relative overflow-hidden rounded-xl border p-3 text-left transition",
                        on ? "border-accent/70 shadow-[0_0_24px_-10px_rgba(139,92,246,.9)]" : "border-line hover:border-line-strong")}>
                <div className={clsx("mb-3 h-16 rounded-lg border p-2", t === "dark" ? "border-zinc-800 bg-[#0f0f12]" : "border-zinc-200 bg-white")}>
                  <div className={clsx("mb-1.5 h-2 w-1/2 rounded", t === "dark" ? "bg-zinc-700" : "bg-zinc-200")} />
                  <div className="h-2 w-1/3 rounded bg-accent" />
                </div>
                <div className="flex items-center gap-2 text-sm">
                  {t === "dark" ? <Moon size={14} /> : <Sun size={14} />} {t === "dark" ? "Тёмная" : "Светлая"}
                  {on && <motion.span layoutId="theme-on" className="ml-auto dot bg-accent" />}
                </div>
              </button>
            );
          })}
        </div>
      </Section>

      <Section icon={Tag} title="Метка ИИ" i={2}>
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
          <p className="mt-2 text-xs leading-relaxed text-muted">
            Можно поменять для каждого ролика. TikTok, YouTube и Instagram требуют помечать реалистичный ИИ-контент
            и могут поставить метку сами по данным файла.
          </p>
        </div>
      </Section>

      <Section icon={KeyRound} title="Пароль" i={3}>
        <input className="input" type="password" placeholder="Текущий пароль" value={current} onChange={(e) => setCurrent(e.target.value)} />
        <input className="input" type="password" placeholder="Новый пароль, от 8 символов" value={next} onChange={(e) => setNext(e.target.value)} />
        <button className="btn btn-primary" disabled={!current || next.length < 8 || password.isPending} onClick={() => password.mutate()}>Сменить пароль</button>
      </Section>
    </div>
  );
}
