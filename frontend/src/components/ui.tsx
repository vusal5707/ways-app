/* Общие элементы интерфейса: скелетоны, плитки, прогресс, модальное окно, заголовки страниц. */
import { useEffect, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import type { LucideIcon } from "lucide-react";

export const stagger = (i: number) => ({ "--i": i }) as CSSProperties;

export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div className={clsx("skeleton", className)} style={style} />;
}

/** Набор плашек-заглушек вместо «Загрузка…» */
export function SkeletonCards({ count = 6, masonry = false }: { count?: number; masonry?: boolean }) {
  const heights = [180, 260, 210, 300, 190, 240, 280, 200];
  return (
    <div className={masonry ? "masonry" : "grid gap-3 sm:grid-cols-2 lg:grid-cols-3"}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="card overflow-hidden">
          <Skeleton className="!rounded-none" style={{ height: masonry ? heights[i % heights.length] : 96 }} />
          <div className="space-y-2 p-3">
            <Skeleton className="h-3 w-4/5" />
            <Skeleton className="h-3 w-2/5" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function SkeletonRows({ count = 4 }: { count?: number }) {
  return (
    <div className="space-y-3">
      {Array.from({ length: count }, (_, i) => <Skeleton key={i} className="h-16 w-full !rounded-2xl" />)}
    </div>
  );
}

export function PageHeader({ title, subtitle, children }: { title: ReactNode; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      <div className="min-w-0 flex-1">
        <h1 className="text-[22px] font-semibold tracking-tight md:text-2xl">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {children && <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">{children}</div>}
    </div>
  );
}

export function StatTile({ icon: Icon, title, value, sub, tone = "accent", children, i = 0 }: {
  icon?: LucideIcon; title: string; value: ReactNode; sub?: ReactNode; tone?: "accent" | "ok" | "warn" | "danger";
  children?: ReactNode; i?: number;
}) {
  const toneCls = {
    accent: "bg-accent/12 text-accent-strong", ok: "bg-ok/12 text-ok", warn: "bg-warn/12 text-warn", danger: "bg-danger/12 text-danger",
  }[tone];
  return (
    <div className="card reveal relative overflow-hidden p-4" style={stagger(i)}>
      <div className="flex items-center gap-2 text-xs text-muted">
        {Icon && <span className={clsx("grid h-6 w-6 place-items-center rounded-lg", toneCls)}><Icon size={13} /></span>}
        {title}
      </div>
      <div className={clsx("mt-3 text-2xl font-semibold tracking-tight tabular-nums", tone === "danger" && "text-danger")}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}
      {children}
    </div>
  );
}

/** Полоса прогресса; без value — бегущая (неизвестно, сколько осталось) */
export function Progress({ value, className, tone }: { value?: number | null; className?: string; tone?: "danger" }) {
  const indeterminate = value === undefined || value === null;
  return (
    <div className={clsx("progress", indeterminate && "progress-indeterminate", className)}>
      <span style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%`,
                     ...(tone === "danger" ? { background: "var(--color-danger)", boxShadow: "0 0 12px rgba(244,63,94,.7)" } : {}) }} />
    </div>
  );
}

export function Modal({ open, onClose, children, className }: {
  open: boolean; onClose: () => void; children: ReactNode; className?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [open, onClose]);
  // через портал: родительская анимация страницы иначе «запирает» fixed внутри себя
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 grid place-items-end bg-black/60 backdrop-blur-sm sm:place-items-center sm:p-4"
                    initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}
                    onClick={onClose}>
          <motion.div className={clsx("card max-h-[94vh] w-full overflow-y-auto !rounded-b-none sm:!rounded-2xl", className)}
                      initial={{ opacity: 0, y: 32, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: 24, scale: 0.98 }} transition={{ type: "spring", stiffness: 380, damping: 34 }}
                      onClick={(e) => e.stopPropagation()}>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

export function EmptyState({ icon: Icon, title, text, children }: { icon: LucideIcon; title: string; text?: string; children?: ReactNode }) {
  return (
    <div className="card reveal flex flex-col items-center px-6 py-12 text-center">
      <div className="mb-4 grid h-12 w-12 place-items-center rounded-2xl bg-accent/12 text-accent-strong shadow-[0_0_32px_-8px_rgba(139,92,246,.8)]">
        <Icon size={22} />
      </div>
      <div className="font-medium">{title}</div>
      {text && <p className="mt-1 max-w-sm text-sm text-muted">{text}</p>}
      {children && <div className="mt-5">{children}</div>}
    </div>
  );
}

/** Логотип: градиентная плашка с буквой W */
export function Logo({ size = 36 }: { size?: number }) {
  return (
    <div className="relative grid shrink-0 place-items-center rounded-xl text-white"
         style={{ width: size, height: size, background: "linear-gradient(135deg,#a78bfa,#7c3aed 55%,#d946ef)",
                  boxShadow: "0 0 0 1px rgba(255,255,255,.12) inset, 0 8px 24px -8px rgba(139,92,246,.8)" }}>
      <svg viewBox="0 0 32 32" width={size * 0.6} height={size * 0.6} fill="none">
        <path d="M6 9l4.5 14L16 12l5.5 11L26 9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </div>
  );
}

/** Блок настроек: иконка с названием слева, содержимое справа */
export function Section({ icon: Icon, title, i = 0, children, aside }: {
  icon: LucideIcon; title: string; i?: number; children: ReactNode; aside?: ReactNode;
}) {
  return (
    <section className="card reveal grid gap-4 p-5 md:grid-cols-[200px_1fr]" style={stagger(i)}>
      <div className="space-y-2 self-start">
        <div className="flex items-center gap-2 text-sm font-medium">
          <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent/12 text-accent-strong"><Icon size={14} /></span>{title}
        </div>
        {aside && <div className="text-xs leading-relaxed text-muted">{aside}</div>}
      </div>
      <div className="min-w-0 space-y-4">{children}</div>
    </section>
  );
}

/** Переключатель с подписью */
export function Toggle({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <button type="button" onClick={() => onChange(!on)}
              className={clsx("mt-0.5 h-5 w-9 shrink-0 rounded-full p-0.5 transition", on ? "bg-accent" : "bg-surface-2 ring-1 ring-line")}>
        <span className={clsx("block h-4 w-4 rounded-full bg-white transition", on && "translate-x-4")} />
      </button>
      <span>
        <span className="block text-sm">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}
