import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Film, Home, LogOut, Moon, OctagonX, Play, Plus, Send, Settings, Shield, Sparkles, Sun } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type BudgetSummary, type Me, type StopState } from "../lib/api";

type Dash = { budget: BudgetSummary; stop: StopState; publications?: { awaiting: number } };

export function useDashboard() {
  return useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dash & Record<string, unknown>>("/api/dashboard"),
                    refetchInterval: 15_000 });
}

export function StopButton({ stop }: { stop?: StopState }) {
  const qc = useQueryClient();
  const toggle = useMutation({
    mutationFn: (value: boolean) => api("/api/admin/stop", { method: "POST", json: { stop: value } }),
    onSuccess: (_d, value) => {
      toast[value ? "warning" : "success"](value ? "Всё остановлено: новые генерации не запускаются"
                                                : "Работа возобновлена");
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["system"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const on = !!stop?.stop_all;
  return (
    <button
      className={clsx("btn", on ? "btn-ghost !border-danger text-danger" : "btn-danger")}
      onClick={() => {
        if (!on && !confirm("Остановить всё? Новые генерации не будут запускаться, пока вы не возобновите.")) return;
        toggle.mutate(!on);
      }}
      disabled={toggle.isPending}
      title={on ? "Возобновить работу" : "Остановить все генерации"}
    >
      {on ? <Play size={16} /> : <OctagonX size={16} />}
      <span className="hidden sm:inline">{on ? "Возобновить" : "Стоп всё"}</span>
    </button>
  );
}

function Badge({ show }: { show: number }) {
  if (!show) return null;
  return <span className="absolute -right-2 -top-1.5 min-w-4 rounded-full bg-accent px-1 text-center text-[10px] leading-4 text-white">{show}</span>;
}

const NAV = [
  { to: "/", label: "Главная", icon: Home, end: true },
  { to: "/create", label: "Создать", icon: Sparkles },
  { to: "/library", label: "Библиотека", icon: Film },
  { to: "/publications", label: "Публикации", icon: Send },
  { to: "/settings", label: "Настройки", icon: Settings },
];

export default function Layout({ me }: { me: Me }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const dash = useDashboard();
  const owner = me.role === "owner";
  const nav = owner ? [...NAV, { to: "/admin", label: "Админка", icon: Shield }] : NAV;

  const theme = useMutation({
    mutationFn: (value: "dark" | "light") => api<Me>("/api/auth/me", { method: "PATCH", json: { theme: value } }),
    onSuccess: (data) => qc.setQueryData(["me"], data),
  });

  async function logout() {
    await api("/api/auth/logout", { method: "POST" });
    qc.setQueryData(["me"], null);
  }

  const b = dash.data?.budget;
  const waiting = dash.data?.publications?.awaiting ?? 0;
  const stopped = dash.data?.stop?.stop_all;

  return (
    <div className="flex h-full">
      {/* узкое меню слева — на компьютере */}
      <aside className="hidden w-16 shrink-0 flex-col items-center gap-2 border-r border-line bg-surface py-4 md:flex">
        <div className="mb-4 grid h-9 w-9 place-items-center rounded-xl bg-accent font-bold text-white">W</div>
        {nav.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end} title={label}
                   className={({ isActive }) => clsx("grid h-10 w-10 place-items-center rounded-xl transition",
                     isActive ? "bg-accent/15 text-accent-strong" : "text-muted hover:bg-surface-2 hover:text-main")}>
            <span className="relative"><Icon size={20} /><Badge show={to === "/publications" ? waiting : 0} /></span>
          </NavLink>
        ))}
        <div className="flex-1" />
        <button className="grid h-10 w-10 place-items-center rounded-xl text-muted hover:text-main" title="Тема"
                onClick={() => theme.mutate(me.prefs.theme === "dark" ? "light" : "dark")}>
          {me.prefs.theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
        <button className="grid h-10 w-10 place-items-center rounded-xl text-muted hover:text-main" title="Выйти"
                onClick={logout}>
          <LogOut size={18} />
        </button>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-app/80 px-4 py-3 backdrop-blur">
          <div className="font-semibold md:hidden">Ways</div>
          {stopped && <span className="rounded-full bg-danger/15 px-3 py-1 text-xs text-danger">Всё остановлено</span>}
          <div className="flex-1" />
          {b && (
            <div className="hidden text-right text-xs text-muted sm:block" title="Расход сегодня / дневной лимит">
              <div className="text-sm text-main">{usd(b.today)} <span className="text-muted">/ {usd(b.daily_limit)}</span></div>
              сегодня
            </div>
          )}
          {owner && <StopButton stop={dash.data?.stop} />}
          <button className="btn btn-primary" onClick={() => navigate("/create")}>
            <Plus size={16} /> <span className="hidden sm:inline">Создать</span>
          </button>
        </header>
        <main className="flex-1 overflow-y-auto px-4 pb-24 pt-4 md:px-8 md:pb-8">
          <Outlet />
        </main>
      </div>

      {/* нижнее меню — на телефоне */}
      <nav className="fixed inset-x-0 bottom-0 z-30 flex justify-around border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] md:hidden">
        {nav.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end}
                   className={({ isActive }) => clsx("flex flex-1 flex-col items-center gap-1 py-2 text-[11px]",
                     isActive ? "text-accent-strong" : "text-muted")}>
            <span className="relative"><Icon size={20} /><Badge show={to === "/publications" ? waiting : 0} /></span>
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
