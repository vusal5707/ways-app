/* Студия: ролики-задачи из нескольких шагов. На телефоне это один пункт нижнего меню. */
import { Link } from "react-router-dom";
import { ChevronRight, Link2, Scissors, UserRound, Workflow } from "lucide-react";
import { PageHeader, stagger } from "../components/ui";

export const TOOLS = [
  { to: "/scenarios", icon: Workflow, title: "Сценарии и автопилот", text: "Расписание, новость, товар или праздник → ролик → одобрение в Telegram" },
  { to: "/link-video", icon: Link2, title: "Видео из ссылки или фото", text: "Ссылка на товар или статью → готовый ролик-обзор с озвучкой" },
  { to: "/ugc", icon: UserRound, title: "UGC-реклама", text: "Герой говорит на камеру телефона и держит ваш товар" },
  { to: "/clips", icon: Scissors, title: "Нарезка длинного видео", text: "YouTube или запись эфира → лучшие моменты в 9:16 с субтитрами" },
];

export default function Tools() {
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Студия" subtitle="Готовые ролики в несколько шагов и автопилот" />
      {TOOLS.map(({ to, icon: Icon, title, text }, i) => (
        <Link key={to} to={to} className="card card-hover reveal flex items-center gap-4 p-4" style={stagger(i)}>
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent-strong"><Icon size={20} /></span>
          <span className="min-w-0 flex-1">
            <span className="block font-medium">{title}</span>
            <span className="block text-sm text-muted">{text}</span>
          </span>
          <ChevronRight size={18} className="text-muted" />
        </Link>
      ))}
    </div>
  );
}
