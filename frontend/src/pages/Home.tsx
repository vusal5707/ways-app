import { Link } from "react-router-dom";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import clsx from "clsx";
import { usd, type Generation, type KeyInfo, type Me } from "../lib/api";
import { useDashboard } from "../components/Layout";
import GenCard from "../components/GenCard";

function Tile({ title, value, sub, warn }: { title: string; value: string; sub?: string; warn?: boolean }) {
  return (
    <div className="card p-4">
      <div className="text-xs text-muted">{title}</div>
      <div className={clsx("mt-1 text-2xl font-semibold", warn && "text-danger")}>{value}</div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
    </div>
  );
}

function Meter({ used, limit }: { used: number; limit: number | null }) {
  if (!limit) return null;
  const pct = Math.min(100, (used / limit) * 100);
  return (
    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-2">
      <div className={clsx("h-full rounded-full", pct > 90 ? "bg-danger" : "bg-accent")} style={{ width: `${pct}%` }} />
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
  if (!d) return <div className="text-muted">Загрузка…</div>;
  const done = d.counts.completed ?? 0;
  const active = (d.counts.queued ?? 0) + (d.counts.submitted ?? 0);
  const failed = (d.counts.failed ?? 0) + (d.counts.nsfw ?? 0);
  const missingKeys = d.keys?.filter((k) => !k.set || k.check_ok === false) ?? [];

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Привет{me.name ? `, ${me.name}` : ""}</h1>
        <p className="text-sm text-muted">Сводка по роликам и расходам</p>
      </div>

      {me.role === "owner" && missingKeys.length > 0 && (
        <Link to="/admin/keys" className="card block border-amber-500/40 p-4 text-sm">
          Нужно настроить ключи: {missingKeys.map((k) => k.name).join(", ")} →
        </Link>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="card p-4">
          <div className="text-xs text-muted">Расход сегодня</div>
          <div className="mt-1 text-2xl font-semibold">{usd(d.budget.today)}</div>
          <div className="text-xs text-muted">из {usd(d.budget.daily_limit)}</div>
          <Meter used={d.budget.today} limit={d.budget.daily_limit} />
        </div>
        <div className="card p-4">
          <div className="text-xs text-muted">Расход за месяц</div>
          <div className="mt-1 text-2xl font-semibold">{usd(d.budget.month)}</div>
          <div className="text-xs text-muted">из {usd(d.budget.monthly_limit)}</div>
          <Meter used={d.budget.month} limit={d.budget.monthly_limit} />
        </div>
        <Tile title="Готовых роликов" value={String(done)} sub={active ? `в работе: ${active}` : undefined} />
        <Tile title="Ошибок" value={String(failed)} warn={failed > 0} />
      </div>

      <div className="card p-4">
        <div className="mb-3 text-sm font-medium">Расход за 30 дней, $</div>
        <div className="h-48">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={d.spend_by_day}>
              <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(5)} tick={{ fontSize: 11, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "var(--muted)" }} axisLine={false} tickLine={false} width={40} />
              <Tooltip cursor={{ fill: "var(--surface-2)" }}
                       contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 10 }}
                       formatter={(v) => usd(Number(v))} />
              <Bar dataKey="amount" fill="#8b5cf6" maxBarSize={28} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
        {!d.spend_by_day.length && <div className="-mt-28 mb-20 text-center text-sm text-muted">Расходов пока нет</div>}
      </div>

      <div>
        <div className="mb-3 flex items-center justify-between">
          <div className="text-sm font-medium">Последние ролики</div>
          <Link to="/library" className="text-xs text-muted hover:text-main">Все →</Link>
        </div>
        <div className="masonry">{d.recent.map((g) => <GenCard key={g.id} gen={g} />)}</div>
        {!d.recent.length && (
          <div className="card p-10 text-center">
            <div className="mb-3 text-muted">Роликов пока нет</div>
            <Link to="/create" className="btn btn-primary">Создать первый</Link>
          </div>
        )}
      </div>
    </div>
  );
}
