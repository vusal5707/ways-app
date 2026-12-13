import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, type Me } from "../lib/api";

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
    <div className="grid min-h-full place-items-center p-6">
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4 p-8">
        <div className="mb-2 flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-accent text-lg font-bold text-white">W</div>
          <div>
            <div className="text-lg font-semibold">Ways App</div>
            <div className="text-sm text-muted">Видео-фабрика</div>
          </div>
        </div>
        <div>
          <label className="label">Почта</label>
          <input className="input" type="email" autoComplete="username" value={email}
                 onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <div>
          <label className="label">Пароль</label>
          <input className="input" type="password" autoComplete="current-password" value={password}
                 onChange={(e) => setPassword(e.target.value)} required />
        </div>
        <button className="btn btn-primary w-full" disabled={busy}>{busy ? "Входим…" : "Войти"}</button>
      </form>
    </div>
  );
}
