import { Link } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AlertTriangle, ArrowRight, CalendarDays, CheckCircle2, CircleDollarSign, Film, KeyRound, Sparkles } from "lucide-react";
import clsx from "clsx";
import { usd, type Generation, type KeyInfo, type Me } from "../lib/api";
import { useDashboard } from "../components/Layout";
import GenCard from "../components/GenCard";
import { EmptyState, Skeleton, SkeletonCards, StatTile, stagger } from "../components/ui";

function Meter({ used, limit }: { used: number; limit: number | null }) {
  if (!limit) return null;
  const pct = Math.min(100, (used / limit) * 100);
  return (
    <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-surface-3">
      <div className={clsx("h-full rounded-full transition-[width] duration-1000 ease-out", pct > 90 ? "bg-danger" : "bg-gradient-to-r from-accent to-accent-2")}
           style={{ width: `${pct}%` }} />
    </div>
  );
}

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Доброй ночи" : h < 12 ? "Доброе утро" : h < 18 ? "Добрый день" : "Добрый вечер";
}

function HomeSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-8 w-64" />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28 !rounded-2xl" />)}</div>
      <Skeleton className="h-64 !rounded-2xl" />
      <SkeletonCards count={4} masonry />
    </div>
  );
}

export default function Home({ me }: { me: Me }) {
  const dash = useDashboard();
  const d = dash.data as undefined | {
    budget: { today: number; month: number; daily_limit: number | null; monthly_limit: number | null };
    counts: Record<string, number>;
    spend_by_day: { date: string; amount: number }[];
    recent: Generation[];
    keys?: KeyInfo[];
  };
  if (!d) return <HomeSkeleton />;
  const done = d.counts.completed ?? 0;
  const active = (d.counts.queued ?? 0) + (d.counts.submitted ?? 0);
  const failed = (d.counts.failed ?? 0) + (d.counts.nsfw ?? 0);
  // напоминаем только о том, без чего не работает главное: Higgsfield и хотя бы один ИИ.
  // Cookies, прокси, Upload-Post и Telegram — по желанию, о них подсказывают их разделы.
  const keys = d.keys ?? [];
  const isSet = (s: string) => keys.some((k) => k.service === s && k.set);
  const keyProblems = [
    ...(keys.length && !isSet("higgsfield") ? ["Higgsfield — без него ролики не создаются"] : []),
    ...(keys.length && !["anthropic", "openai", "gemini"].some(isSet) ? ["любой ИИ (Claude, GPT или Gemini) — для промптов и подписей"] : []),
    ...keys.filter((k) => k.set && k.check_ok === false).map((k) => `${k.name} — ключ не прошёл проверку`),
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-4">
        <div className="min-w-0 flex-1">
          <p className="text-sm text-muted first-letter:uppercase">{new Date().toLocaleDateString("ru", { weekday: "long", day: "numeric", month: "long" })}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight md:text-3xl">
            {greeting()}{me.name ? <>, <span className="text-gradient">{me.name}</span></> : null}
          </h1>
        </div>
        <Link to="/create" className="btn btn-primary hidden md:inline-flex"><Sparkles size={16} /> Новый ролик</Link>
      </div>

      {me.role === "owner" && keyProblems.length > 0 && (
        <Link to="/admin/keys"
              className="card reveal group flex items-center gap-3 border-warn/40 bg-warn/5 p-4 text-sm hover:border-warn/70">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-warn/15 text-warn"><KeyRound size={16} /></span>
          <span className="min-w-0 flex-1">
            <span className="block font-medium">Осталось добавить ключи в админке</span>
            {keyProblems.map((p) => <span key={p} className="block text-muted">{p}</span>)}
          </span>
          <ArrowRight size={16} className="text-muted transition-transform group-hover:translate-x-1" />
        </Link>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile i={0} icon={CircleDollarSign} title="Расход сегодня" value={usd(d.budget.today)} sub={`из ${usd(d.budget.daily_limit)}`}>
          <Meter used={d.budget.today} limit={d.budget.daily_limit} />
        </StatTile>
        <StatTile i={1} icon={CalendarDays} title="За месяц" value={usd(d.budget.month)} sub={`из ${usd(d.budget.monthly_limit)}`}>
          <Meter used={d.budget.month} limit={d.budget.monthly_limit} />
        </StatTile>
        <StatTile i={2} icon={CheckCircle2} tone="ok" title="Готовых роликов" value={done}
                  sub={active ? <span className="inline-flex items-center gap-1.5"><span className="dot dot-live bg-warn" /> в работе: {active}</span> : "всё готово"} />
        <StatTile i={3} icon={AlertTriangle} tone={failed ? "danger" : "accent"} title="Ошибок" value={failed}
                  sub={failed ? <Link to="/library" className="hover:text-main">посмотреть →</Link> : "без ошибок"} />
      </div>

      <div className="card reveal p-5" style={stagger(4)}>
        <div className="mb-4 flex items-baseline justify-between">
          <div className="text-sm font-medium">Расход за 30 дней</div>
          <div className="text-xs text-muted tabular-nums">всего {usd(d.spend_by_day.reduce((a, x) => a + x.amount, 0))}</div>
        </div>
        <div className="relative h-52">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={d.spend_by_day} margin={{ left: -12, right: 4, top: 4 }}>
              <defs>
                <linearGradient id="spend" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#8b5cf6" stopOpacity={0.45} />
                  <stop offset="100%" stopColor="#8b5cf6" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 4" />
              <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(5)} tick={{ fontSize: 11, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "var(--muted)" }} axisLine={false} tickLine={false} width={44} />
              <Tooltip cursor={{ stroke: "var(--border-strong)" }}
                       contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 12, color: "var(--text)" }}
                       formatter={(v) => [usd(Number(v)), "Расход"]} />
              <Area type="monotone" dataKey="amount" stroke="#a78bfa" strokeWidth={2} fill="url(#spend)"
                    animationDuration={900} dot={false} activeDot={{ r: 4, fill: "#a78bfa", stroke: "var(--surface)" }} />
            </AreaChart>
          </ResponsiveContainer>
          {!d.spend_by_day.length && <div className="absolute inset-0 grid place-items-center text-sm text-muted">Расходов пока нет</div>}
        </div>
      </div>

      <div>
        <div className="mb-3 flex items-center justify-between">
          <div className="text-sm font-medium">Последние ролики</div>
          <Link to="/library" className="group inline-flex items-center gap-1 text-xs text-muted hover:text-main">
            Все <ArrowRight size={12} className="transition-transform group-hover:translate-x-0.5" />
          </Link>
        </div>
        {d.recent.length ? (
          <div className="masonry">{d.recent.map((g, i) => <GenCard key={g.id} gen={g} i={i} />)}</div>
        ) : (
          <EmptyState icon={Film} title="Роликов пока нет" text="Опишите идею — ИИ поможет с промптом, а Higgsfield сделает ролик.">
            <Link to="/create" className="btn btn-primary"><Sparkles size={16} /> Создать первый</Link>
          </EmptyState>
        )}
      </div>
    </div>
  );
}
