/* Студия: ролики-задачи из нескольких шагов. На телефоне это ещё и «Меню»: здесь же настройки, админка, тема и выход. */
import { Link } from "react-router-dom";
import { ChevronRight, Flame, Link2, LogOut, Moon, Palette, Scissors, SearchCheck, Settings, Shield, Sun, UserRound, Workflow, type LucideIcon } from "lucide-react";
import type { Me } from "../lib/api";
import { useLogout, useThemeToggle } from "../components/Layout";
import { PageHeader, stagger } from "../components/ui";

export const TOOLS = [
  { to: "/scenarios", icon: Workflow, title: "Сценарии и автопилот", text: "Расписание, новость, товар или праздник → ролик → одобрение в Telegram" },
  { to: "/trends", icon: Flame, title: "Тренды", text: "Что сейчас популярно в Google, YouTube и TikTok → идеи и автопилот" },
  { to: "/link-video", icon: Link2, title: "Видео из ссылки или фото", text: "Ссылка на товар или статью → готовый ролик-обзор с озвучкой" },
  { to: "/ugc", icon: UserRound, title: "UGC-реклама", text: "Герой говорит на камеру телефона и держит ваш товар" },
  { to: "/clips", icon: Scissors, title: "Нарезка длинного видео", text: "YouTube или запись эфира → лучшие моменты в 9:16 с субтитрами" },
];

function Row({ icon: Icon, title, text, to, onClick, i }: {
  icon: LucideIcon; title: string; text?: string; to?: string; onClick?: () => void; i: number;
}) {
  const body = (
    <>
      <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent-strong"><Icon size={20} /></span>
      <span className="min-w-0 flex-1">
        <span className="block font-medium">{title}</span>
        {text && <span className="block text-sm text-muted">{text}</span>}
      </span>
      {to && <ChevronRight size={18} className="shrink-0 text-muted" />}
    </>
  );
  const cls = "card card-hover reveal flex w-full items-center gap-4 p-4 text-left";
  return to
    ? <Link to={to} className={cls} style={stagger(i)}>{body}</Link>
    : <button type="button" onClick={onClick} className={cls} style={stagger(i)}>{body}</button>;
}

export default function Tools({ me }: { me: Me }) {
  const toggleTheme = useThemeToggle(me);
  const logout = useLogout();
  const dark = me.prefs.theme === "dark";
  return (
    <div className="max-w-3xl space-y-8">
      <div className="space-y-3">
        <PageHeader title="Студия" subtitle="Готовые ролики в несколько шагов и автопилот" />
        {TOOLS.map((t, i) => <Row key={t.to} i={i} {...t} />)}
      </div>
      {/* на компьютере это есть в боковом меню */}
      <div className="space-y-3 md:hidden">
        <h2 className="text-sm font-medium text-muted">Аккаунт</h2>
        <Row i={4} icon={SearchCheck} to="/ss" title="Монитор ss.lv" text="Поиски, находки и уведомления о ценах" />
        <Row i={4} icon={Palette} to="/style" title="Мой стиль" text="Логотип, цвета бренда, субтитры" />
        <Row i={4} icon={Settings} to="/settings" title="Настройки" text="Профиль, публикация, Telegram" />
        {me.role === "owner" && <Row i={5} icon={Shield} to="/admin" title="Админка" text="Ключи, бюджет, модели, обновление" />}
        <Row i={6} icon={dark ? Sun : Moon} onClick={toggleTheme} title={dark ? "Светлая тема" : "Тёмная тема"} />
        <Row i={7} icon={LogOut} onClick={logout} title="Выйти" text={me.email} />
      </div>
    </div>
  );
}
