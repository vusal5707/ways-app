import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";
import { motion } from "motion/react";
import { api, type Me } from "../lib/api";
import { Logo } from "../components/ui";

export default function Login() {
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const me = await api<Me>("/api/auth/login", { method: "POST", json: { email, password } });
      qc.setQueryData(["me"], me);
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative grid min-h-full place-items-center overflow-hidden p-6">
      <div className="app-backdrop" />
      <div className="pointer-events-none absolute left-1/2 top-1/2 h-[520px] w-[520px] -translate-x-1/2 -translate-y-1/2 rounded-full opacity-40 blur-3xl"
           style={{ background: "conic-gradient(from 0deg, #7c3aed, #d946ef, #6366f1, #7c3aed)", animation: "spin-slow 18s linear infinite" }} />
      <motion.form onSubmit={submit} initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                   transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
                   className="card glass relative w-full max-w-sm space-y-5 p-8">
        <div className="flex flex-col items-center gap-3 pb-2 text-center">
          <Logo size={48} />
          <div>
            <div className="text-xl font-semibold tracking-tight">Ways</div>
            <div className="text-sm text-muted">Видео-фабрика на ИИ</div>
          </div>
        </div>
        <div>
          <label className="label">Почта</label>
          <input className="input" type="email" autoComplete="username" value={email} autoFocus
                 onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <div>
          <label className="label">Пароль</label>
          <input className="input" type="password" autoComplete="current-password" value={password}
                 onChange={(e) => setPassword(e.target.value)} required />
        </div>
        <button className="btn btn-primary w-full !py-2.5" disabled={busy}>
          {busy && <Loader2 size={16} className="animate-spin" />} {busy ? "Входим…" : "Войти"}
        </button>
      </motion.form>
    </div>
  );
}
