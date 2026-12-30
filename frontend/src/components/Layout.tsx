import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { motion } from "motion/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Film, Flame, Home, LayoutGrid, Palette, Link2, LogOut, Moon, OctagonX, Play, Plus, Scissors, SearchCheck, Send, Settings, Shield, Sparkles, Sun, UserRound, Workflow, type LucideIcon } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import { api, usd, type BudgetSummary, type Me, type StopState } from "../lib/api";
import { Logo } from "./ui";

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
      className={clsx("btn max-sm:!px-2.5", on ? "btn-ghost !border-danger text-danger"
        : "btn-danger max-sm:!bg-none max-sm:!bg-danger/12 max-sm:!text-danger max-sm:!shadow-none")}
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

type NavItem = { to: string; label: string; icon: LucideIcon; end?: boolean };

// меню слева разбито на группы, чтобы десять пунктов не сливались в один столбик
const GROUPS: { title: string; items: NavItem[] }[] = [
  { title: "", items: [{ to: "/", label: "Главная", icon: Home, end: true }] },
  { title: "Создание", items: [
    { to: "/create", label: "Создать", icon: Sparkles },
    { to: "/link-video", label: "Из ссылки", icon: Link2 },
    { to: "/ugc", label: "UGC-реклама", icon: UserRound },
    { to: "/clips", label: "Нарезка", icon: Scissors },
    { to: "/scenarios", label: "Сценарии", icon: Workflow },
    { to: "/trends", label: "Тренды", icon: Flame },
  ] },
  { title: "Контент", items: [
    { to: "/library", label: "Библиотека", icon: Film },
    { to: "/publications", label: "Публикации", icon: Send },
    { to: "/style", label: "Мой стиль", icon: Palette },
  ] },
  { title: "Покупки", items: [{ to: "/ss", label: "Монитор ss.lv", icon: SearchCheck }] },
];
const SETTINGS: NavItem = { to: "/settings", label: "Настройки", icon: Settings };
const ADMIN: NavItem = { to: "/admin", label: "Админка", icon: Shield };

/** Переключение темы — общее для бокового меню и страницы «Меню» на телефоне */
export function useThemeToggle(me: Me) {
  const qc = useQueryClient();
  const theme = useMutation({
    mutationFn: (value: "dark" | "light") => api<Me>("/api/auth/me", { method: "PATCH", json: { theme: value } }),
    onMutate: (value) => qc.setQueryData<Me>(["me"], (old) => old && { ...old, prefs: { ...old.prefs, theme: value } }),
    onSuccess: (data) => qc.setQueryData(["me"], data),
  });
  return () => theme.mutate(me.prefs.theme === "dark" ? "light" : "dark");
}

export function useLogout() {
  const qc = useQueryClient();
  return async () => {
    await api("/api/auth/logout", { method: "POST" });
    qc.setQueryData(["me"], null);
  };
}

/** Сколько роликов ждут решения — кружок на пункте «Публикации»; на «Админке» — точка, если вышла новая версия */
function Badge({ to }: { to: string }) {
  const dash = useDashboard();
  const adminDot = to === "/admin" || to === "/menu-owner";
  const upd = useQuery({ queryKey: ["update"], enabled: adminDot, refetchInterval: 60_000,
                         queryFn: () => api<{ update_available: boolean }>("/api/admin/update") });
  const n = to === "/publications" ? dash.data?.publications?.awaiting ?? 0 : 0;
  if (adminDot && upd.data?.update_available) {
    return (
      <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }} title="Доступна новая версия"
                   className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full bg-accent ring-2 ring-[var(--bg)]"
                   style={{ boxShadow: "0 0 10px rgba(139,92,246,.9)" }} />
    );
  }
  if (!n) return null;
  return (
    <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }}
                 className="absolute -right-2 -top-1.5 min-w-4 rounded-full bg-accent px-1 text-center text-[10px] font-medium leading-4 text-white"
                 style={{ boxShadow: "0 0 10px rgba(139,92,246,.8)" }}>{n}</motion.span>
  );
}

function SideLink({ item }: { item: NavItem }) {
  const { to, label, icon: Icon, end } = item;
  return (
    <NavLink to={to} end={end} title={label}
             className={({ isActive }) => clsx("nav-item group relative flex h-10 items-center gap-3 rounded-xl px-[11px] text-sm transition-colors",
               isActive ? "text-main" : "text-muted hover:text-main")}>
      {({ isActive }) => (
        <>
          {isActive && (
            <motion.span layoutId="side-active" className="absolute inset-0 rounded-xl border border-accent/30 bg-accent/12"
                         style={{ boxShadow: "0 0 24px -10px rgba(139,92,246,.9)" }}
                         transition={{ type: "spring", stiffness: 500, damping: 38 }} />
          )}
          <span className="relative shrink-0">
            <Icon size={18} className={clsx("transition-transform group-hover:scale-110", isActive && "text-accent-strong")} />
            <Badge to={to} />
          </span>
          <span className="relative hidden xl:inline">{label}</span>
        </>
      )}
    </NavLink>
  );
}

function BudgetPill({ b }: { b: BudgetSummary }) {
  const pct = b.daily_limit ? Math.min(100, (b.today / b.daily_limit) * 100) : null;
  return (
    <div className="hidden items-center gap-3 rounded-full border border-line bg-surface-2/60 py-1.5 pl-3 pr-4 sm:flex"
         title="Расход сегодня / дневной лимит">
      <span className="text-xs text-muted">Сегодня</span>
      <span className="text-sm tabular-nums">{usd(b.today)}<span className="text-muted"> / {usd(b.daily_limit)}</span></span>
      {pct !== null && (
        <span className="h-1.5 w-14 overflow-hidden rounded-full bg-surface-3">
          <span className={clsx("block h-full rounded-full transition-[width] duration-700", pct > 90 ? "bg-danger" : "bg-accent")}
                style={{ width: `${pct}%` }} />
        </span>
      )}
    </div>
  );
}

// пункты, которые на телефоне живут на странице «Меню»
const MENU_PATHS = new Set(["/tools", "/link-video", "/ugc", "/clips", "/scenarios", "/trends", "/style", "/settings", "/admin"]);

export default function Layout({ me }: { me: Me }) {
  const navigate = useNavigate();
  const location = useLocation();
  const dash = useDashboard();
  const owner = me.role === "owner";
  const toggleTheme = useThemeToggle(me);
  const logout = useLogout();

  const b = dash.data?.budget;
  const stopped = dash.data?.stop?.stop_all;
  const section = "/" + (location.pathname.split("/")[1] ?? "");
  const groups = [...GROUPS, { title: "Система", items: owner ? [SETTINGS, ADMIN] : [SETTINGS] }];

  return (
    <div className="flex h-full">
      <div className="app-backdrop" />

      {/* меню слева — на компьютере: иконки, на широком экране с подписями */}
      <aside className="glass hidden w-[68px] shrink-0 flex-col border-r border-line px-3 py-4 md:flex xl:w-60">
        <NavLink to="/" className="mb-5 flex items-center gap-3 px-0.5">
          <Logo size={34} />
          <div className="hidden leading-tight xl:block">
            <div className="font-semibold tracking-tight">Ways</div>
            <div className="text-xs text-muted">видео-фабрика</div>
          </div>
        </NavLink>
        <nav className="no-scrollbar -mx-1 flex-1 space-y-4 overflow-y-auto px-1">
          {groups.map((g, gi) => (
            <div key={gi} className="space-y-0.5">
              {g.title && (
                <>
                  <div className="hidden px-3 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted/70 xl:block">{g.title}</div>
                  <div className="mx-2 mb-2 border-t border-line xl:hidden" />
                </>
              )}
              {g.items.map((item) => <SideLink key={item.to} item={item} />)}
            </div>
          ))}
        </nav>
        <div className="mt-3 space-y-0.5 border-t border-line pt-3">
          <div className="mb-1 hidden truncate px-3 text-xs text-muted xl:block" title={me.email}>{me.name || me.email}</div>
          <button className="nav-item flex h-10 w-full items-center gap-3 rounded-xl px-[11px] text-sm text-muted transition hover:bg-surface-2 hover:text-main"
                  title="Сменить тему" onClick={toggleTheme}>
            <motion.span key={me.prefs.theme} initial={{ rotate: -90, opacity: 0 }} animate={{ rotate: 0, opacity: 1 }}>
              {me.prefs.theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
            </motion.span>
            <span className="hidden xl:inline">{me.prefs.theme === "dark" ? "Светлая тема" : "Тёмная тема"}</span>
          </button>
          <button className="nav-item flex h-10 w-full items-center gap-3 rounded-xl px-[11px] text-sm text-muted transition hover:bg-surface-2 hover:text-main"
                  title="Выйти" onClick={logout}>
            <LogOut size={18} /> <span className="hidden xl:inline">Выйти</span>
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="glass sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line px-4 md:h-16 md:px-8">
          <NavLink to="/" className="flex items-center gap-2 md:hidden"><Logo size={28} /><span className="font-semibold tracking-tight">Ways</span></NavLink>
          {stopped && (
            <motion.span initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }}
                         className="inline-flex items-center gap-2 rounded-full border border-danger/30 bg-danger/10 px-3 py-1 text-xs text-danger">
              <span className="dot dot-live bg-danger" /> <span className="hidden sm:inline">Всё</span> остановлено
            </motion.span>
          )}
          <div className="flex-1" />
          {b && <BudgetPill b={b} />}
          {owner && <StopButton stop={dash.data?.stop} />}
          {section !== "/create" && (
            <button className="btn btn-primary hidden md:inline-flex" onClick={() => navigate("/create")}>
              <Plus size={16} /> Создать
            </button>
          )}
        </header>
        <main className="flex-1 overflow-y-auto px-4 pb-28 pt-5 md:px-8 md:pb-12 md:pt-8">
          <motion.div key={section} className="mx-auto w-full max-w-7xl"
                      initial={{ opacity: 0, y: 10, filter: "blur(4px)" }}
                      animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                      transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}>
            <Outlet />
          </motion.div>
        </main>
      </div>

      {/* нижнее меню — на телефоне: 4 пункта и круглая «Создать» по центру, остальное — в «Меню» */}
      <nav className="glass fixed inset-x-0 bottom-0 z-30 border-t border-line pb-[env(safe-area-inset-bottom)] md:hidden">
        <div className="mx-auto flex max-w-md items-end px-1">
          <BottomLink item={{ to: "/", label: "Главная", icon: Home, end: true }} />
          <BottomLink item={{ to: "/library", label: "Библиотека", icon: Film }} />
          <NavLink to="/create" className="-mt-5 mb-1 flex flex-1 flex-col items-center gap-1 text-[11px]">
            {({ isActive }) => (
              <>
                <span className="grid h-12 w-12 place-items-center rounded-2xl text-white transition active:scale-95"
                      style={{ background: "linear-gradient(135deg,#a78bfa,#7c3aed 55%,#d946ef)",
                               boxShadow: "0 8px 24px -6px rgba(139,92,246,.9), 0 0 0 4px var(--bg)" }}>
                  <Plus size={22} />
                </span>
                <span className={isActive ? "text-main" : "text-muted"}>Создать</span>
              </>
            )}
          </NavLink>
          <BottomLink item={{ to: "/publications", label: "Публикации", icon: Send }} />
          <BottomLink item={{ to: "/tools", label: "Меню", icon: LayoutGrid }} active={MENU_PATHS.has(section)}
                      badge={owner ? "/menu-owner" : undefined} />
        </div>
      </nav>
    </div>
  );
}

function BottomLink({ item, active, badge }: { item: NavItem; active?: boolean; badge?: string }) {
  const { to, label, icon: Icon, end } = item;
  return (
    <NavLink to={to} end={end} className="relative flex min-w-0 flex-1 flex-col items-center gap-1 py-2.5 text-[11px]">
      {({ isActive: routeActive }) => { const isActive = active ?? routeActive; return (
        <>
          {isActive && <motion.span layoutId="bottom-active" className="absolute top-0 h-0.5 w-8 rounded-full bg-accent"
                                    style={{ boxShadow: "0 0 12px rgba(139,92,246,.9)" }} />}
          <span className="relative">
            <Icon size={20} className={clsx("transition", isActive ? "text-accent-strong" : "text-muted")} />
            <Badge to={badge ?? to} />
          </span>
          <span className={clsx("max-w-full truncate", isActive ? "text-main" : "text-muted")}>{label}</span>
        </>
      ); }}
    </NavLink>
  );
}
