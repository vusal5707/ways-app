/* Мини-приложение «Монитор ss.lv»: открывается из Telegram-бота и по адресу /ss на сайте. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useParams, Route, Routes, Navigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Car, Heart, List, Package, Plus, Search as SearchIcon, SlidersHorizontal, Smartphone, type LucideIcon } from "lucide-react";
import { ApiError } from "../lib/api";
import {
  EMPTY, ago, inTelegram, loadTelegram, money, plural, ss, type Conf, type Draft, type Filters, type Hit, type HitFull,
  type Kind, type Mode, type Search, type State,
} from "./lib";
import "./ss.css";

const ICON: Record<Kind, LucideIcon> = { phones: Smartphone, cars: Car, other: Package };
const TABS: [string, string, LucideIcon][] = [["/ss", "Поиски", SearchIcon], ["/ss/finds", "Находки", List],
  ["/ss/fav", "Избранное", Heart], ["/ss/settings", "Настройки", SlidersHorizontal]];

let showToast: (text: string) => void = () => {};
const fail = (e: unknown) => showToast((e as Error).message);
const useAppState = () => useQuery({ queryKey: ["ss", "state"], queryFn: () => ss<State>("/state"), refetchInterval: 30_000 });

// ------------------------------------------------------------------ каркас

export default function SsApp() {
  const [dark, setDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const [toast, setToast] = useState("");
  const timer = useRef(0);
  showToast = useCallback((text: string) => {
    setToast(text);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(""), 3500);
  }, []);
  useEffect(() => {
    let off = () => {};
    if (inTelegram) {
      loadTelegram().then((tg) => {
        if (!tg) return;
        const apply = () => setDark(tg.colorScheme === "dark");
        apply();
        tg.ready();
        tg.expand();
        tg.onEvent("themeChanged", apply);
        off = () => tg.offEvent("themeChanged", apply);
      });
    } else {
      const mq = matchMedia("(prefers-color-scheme: dark)");
      const apply = () => setDark(mq.matches);
      mq.addEventListener("change", apply);
      off = () => mq.removeEventListener("change", apply);
    }
    return () => off();
  }, []);
  useEffect(() => {
    document.title = "Монитор ss.lv";
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#1a212b" : "#ffffff");
  }, [dark]);
  const state = useAppState();

  return (
    <div className={dark ? "ssm dark" : "ssm"}>
      {state.data ? (
        <Routes>
          <Route index element={<Searches st={state.data} />} />
          <Route path="new" element={<SearchForm key="new" st={state.data} />} />
          <Route path="edit/:id" element={<EditForm st={state.data} />} />
          <Route path="finds" element={<Finds st={state.data} />} />
          <Route path="fav" element={<Finds st={state.data} fav />} />
          <Route path="compare/:ids" element={<Compare />} />
          <Route path="ad/:id" element={<Ad st={state.data} />} />
          <Route path="settings" element={<SettingsPage st={state.data} />} />
          <Route path="*" element={<Navigate to="/ss" replace />} />
        </Routes>
      ) : (
        <Screen>
          {state.error ? <NoAccess error={state.error} retry={() => state.refetch()} /> : <div className="empty mut" role="status">Загружаю…</div>}
        </Screen>
      )}
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}

function NoAccess({ error, retry }: { error: Error; retry: () => void }) {
  const auth = error instanceof ApiError && error.status === 401;
  return (
    <div className="c empty">
      <div className="t">{auth ? "Нужен вход" : "Не получилось загрузить"}</div>
      <div className="mut">{error.message}</div>
      {auth && !inTelegram ? <a className="btn" href="/">Войти на сайте</a> : <button className="btn" onClick={retry}>Повторить</button>}
    </div>
  );
}

function Screen({ title = "Монитор ss.lv", back, tabs = true, bar, right, children }: {
  title?: string; back?: boolean; tabs?: boolean; bar?: ReactNode; right?: ReactNode; children: ReactNode;
}) {
  const navigate = useNavigate();
  const { pathname, key } = useLocation();
  const goBack = useCallback(() => (key === "default" ? navigate("/ss", { replace: true }) : navigate(-1)), [key, navigate]);
  useEffect(() => {
    const b = window.Telegram?.WebApp?.BackButton;
    if (!b || !back) return;
    b.show();
    b.onClick(goBack);
    return () => { b.offClick(goBack); b.hide(); };
  }, [back, goBack]);
  const close = () => (window.Telegram?.WebApp ? window.Telegram.WebApp.close() : location.assign("/"));
  return (
    <>
      <header className="top"><div className="wrap">
        <button onClick={back ? goBack : close}>{back ? "Назад" : "Закрыть"}</button>
        <b>{title}</b><span className="r">{right}</span>
      </div></header>
      <main className="scroll"><div className="wrap body">{children}</div></main>
      {bar && <div className="bar"><div className="wrap">{bar}</div></div>}
      {tabs && !back && (
        <nav className="nav"><div className="wrap">
          {TABS.map(([to, label, Icon]) => (
            <button key={to} className={pathname.replace(/\/$/, "") === to ? "on" : ""} aria-current={pathname === to ? "page" : undefined}
                    onClick={() => navigate(to, { replace: true })}><Icon size={24} />{label}</button>
          ))}
        </div></nav>
      )}
    </>
  );
}

function Switch({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} className="sw"
                 onClick={(e) => { e.stopPropagation(); onChange(!on); }} />;
}

function Chips<T extends string | number>({ options, value, onChange }: { options: [T, string][]; value: T[]; onChange: (v: T[]) => void }) {
  return (
    <div className="chips">
      {options.map(([v, label]) => {
        const on = value.includes(v);
        return <button type="button" key={v} className={on ? "chip on" : "chip"} aria-pressed={on}
                       onClick={() => onChange(on ? value.filter((x) => x !== v) : [...value, v])}>{label}</button>;
      })}
    </div>
  );
}

function Seg<T extends string>({ options, value, onChange }: { options: [T, string][]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map(([v, label]) => <button type="button" key={v} className={v === value ? "on" : ""} aria-pressed={v === value}
                                           onClick={() => onChange(v)}>{label}</button>)}
    </div>
  );
}

function Words({ value, onChange, add = "+ слово" }: { value: string[]; onChange: (v: string[]) => void; add?: string }) {
  const [text, setText] = useState<string | null>(null);
  const save = () => {
    const fresh = (text ?? "").split(",").map((x) => x.trim()).filter((x) => x && !value.includes(x));
    if (fresh.length) onChange([...value, ...fresh]);
    setText(null);
  };
  return (
    <div className="chips">
      {value.map((w) => <button type="button" className="chip" key={w} aria-label={`Убрать «${w}»`}
                                onClick={() => onChange(value.filter((x) => x !== w))}>{w} ×</button>)}
      {text === null
        ? <button type="button" className="chip plus" onClick={() => setText("")}>{add}</button>
        : <input autoFocus className="chip" value={text} maxLength={60} aria-label="Новое слово" onChange={(e) => setText(e.target.value)}
                 onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } }} />}
    </div>
  );
}

function Num({ value, onChange, label, placeholder }: { value: number | null; onChange: (v: number | null) => void; label: string; placeholder?: string }) {
  return <input className="in" inputMode="numeric" aria-label={label} placeholder={placeholder ?? label} value={value ?? ""}
                onChange={(e) => { const d = e.target.value.replace(/\D/g, "").slice(0, 8); onChange(d ? Number(d) : null); }} />;
}

function Photo({ src, kind, big }: { src: string; kind: Kind; big?: boolean }) {
  const [broken, setBroken] = useState(false);
  const Icon = ICON[kind];
  return src && !broken
    ? <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
    : <Icon size={big ? 110 : 48} strokeWidth={1.4} />;
}

// ------------------------------------------------------------------ мои поиски

function Searches({ st }: { st: State }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const pause = useMutation({
    mutationFn: ({ s, paused }: { s: Search; paused: boolean }) => ss(`/searches/${s.id}`, { method: "PATCH", json: { paused } }),
    onMutate: ({ s, paused }) => qc.setQueryData<State>(["ss", "state"], (old) => old && {
      ...old, searches: old.searches.map((x) => (x.id === s.id ? { ...x, paused } : x)) }),
    onError: fail, onSettled: () => qc.invalidateQueries({ queryKey: ["ss"] }),
  });
  return (
    <Screen>
      <div className="hd"><h1>Мои поиски</h1>
        <button className="add" aria-label="Новый поиск" onClick={() => navigate("/ss/new")}><Plus size={22} strokeWidth={2.6} /></button></div>
      {!st.telegram && <div className="c"><div className="t">Уведомления не подключены</div>
        <div className="mut">Привяжите Telegram на сайте: Настройки → «Привязать Telegram». Поиски работают и без этого.</div></div>}
      {st.searches.map((s) => {
        const Icon = ICON[s.kind];
        return (
          <div className="c" key={s.id}>
            <div className="sr">
              <div className="ic"><Icon size={26} /></div>
              <button className="grow" onClick={() => navigate(`/ss/edit/${s.id}`)}>
                <div className="t">{s.name}</div><div className="mut">{s.summary || "без ограничений"}</div></button>
              <Switch on={!s.paused} label={`Следить: ${s.name}`} onChange={(v) => pause.mutate({ s, paused: !v })} />
            </div>
            <button className="ft" onClick={() => navigate(`/ss/finds?search=${s.id}`)}>
              <span className="tags">
                {s.new > 0 && <span className="tag n">{plural(s.new, "новое", "новых")}</span>}
                {s.drop > 0 && <span className="tag g">{plural(s.drop, "подешевело", "подешевело")}</span>}
                {!s.new && !s.drop && <span className="mut">{s.total ? `Подходит: ${s.total}` : "Новых нет"}</span>}
              </span>
              <span className="mut">{s.paused ? "на паузе" : s.error ? "сайт не отвечает" : s.checked_at ? `${s.new && s.drop ? "" : "проверено "}${ago(s.checked_at)}` : "проверяю…"}</span>
            </button>
          </div>
        );
      })}
      {!st.searches.length && (
        <div className="c empty"><div className="t">Пока ни одного поиска</div>
          <div className="mut">Например, «айфон 14 про до 400» или «гольф дизель до 1000». Подходящее придёт в Telegram.</div>
          <button className="btn" onClick={() => navigate("/ss/new")}>Создать поиск</button></div>
      )}
    </Screen>
  );
}

// ------------------------------------------------------------------ новый поиск и изменение

function EditForm({ st }: { st: State }) {
  const { id } = useParams();
  const s = st.searches.find((x) => x.id === Number(id));
  return s ? <SearchForm key={s.id} st={st} search={s} /> : <Navigate to="/ss" replace />;
}

const MEMORY = [64, 128, 256, 512, 1024];

function SearchForm({ st, search }: { st: State; search?: Search }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [kind, setKind] = useState<Kind>(search?.kind ?? "phones");
  const [text, setText] = useState(search?.name ?? "");
  const [sections, setSections] = useState(search?.sections ?? []);
  const [f, setF] = useState<Filters>({ ...EMPTY, words_not: st.stop_words.phones, ...search?.filters });
  const [mode, setMode] = useState<Mode>(search?.mode ?? "instant");
  const [drop, setDrop] = useState(search?.notify_drop ?? true);
  const [urgent, setUrgent] = useState<number | null>(search?.urgent_below ?? null);
  const [confirm, setConfirm] = useState(false);
  const [more, setMore] = useState(!!search?.filters.city?.length);  // условие по городу не должно быть спрятано
  const patch = (p: Partial<Filters>) => setF((old) => ({ ...old, ...p }));

  // «Что ищем» → раздел ss.lv. Цена и прочее из фразы тоже попадают в форму
  const asked = useRef("");  // ответ на текст, который уже поменяли, не нужен
  const find = useMutation({
    mutationFn: (value: string) => ss<Draft>("/draft", { method: "POST", json: { text: value } }),
    onSuccess: (d, value) => {
      if (asked.current !== value) return;
      setSections(d.sections);
      setKind(d.kind);
      if (!search) setText(d.name);
      if (d.filters.city.length) setMore(true);
      setF((old) => {
        const next = { ...old, model: d.filters.model };
        for (const k of ["price_min", "price_max", "year_min", "year_max", "mileage_max"] as const) if (d.filters[k] !== null) next[k] = d.filters[k];
        for (const k of ["memory", "fuel", "gearbox", "city"] as const) if (d.filters[k].length) (next[k] as unknown[]) = d.filters[k];
        if (d.filters.condition) next.condition = d.filters.condition;
        const others = Object.values(st.stop_words).flat();
        next.words_not = [...new Set([...old.words_not.filter((w) => !others.includes(w)), ...d.filters.words_not])];
        return next;
      });
    },
  });
  const paths = sections.map((x) => x.path).join();
  const [settled, setSettled] = useState(f);
  useEffect(() => { const t = setTimeout(() => setSettled(f), 400); return () => clearTimeout(t); }, [f]);
  const fit = useQuery({
    queryKey: ["ss", "fit", paths, settled], enabled: !!sections.length, retry: false, placeholderData: (x) => x,
    queryFn: () => ss<{ known: number; fits: number; hint: string }>("/preview", { method: "POST", json: { sections, filters: settled } }),
  });
  const save = useMutation({
    mutationFn: () => {
      const json = { name: text, sections, filters: f, mode, notify_drop: drop, urgent_below: urgent || null };
      return search ? ss(`/searches/${search.id}`, { method: "PATCH", json }) : ss("/searches", { method: "POST", json });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["ss"] }); showToast(search ? "Сохранено" : "Поиск создан"); navigate("/ss", { replace: true }); },
    onError: fail,
  });
  const act = useMutation({
    mutationFn: (what: "copy" | "delete") => ss(`/searches/${search!.id}${what === "copy" ? "/copy" : ""}`, { method: what === "copy" ? "POST" : "DELETE" }),
    onSuccess: (_d, what) => { qc.invalidateQueries({ queryKey: ["ss"] }); showToast(what === "copy" ? "Копия создана и стоит на паузе" : "Поиск удалён"); navigate("/ss", { replace: true }); },
    onError: fail,
  });

  const cap = kind === "cars" ? 10_000 : 1_000;
  const max = Math.max(cap, f.price_max ?? 0);
  const price = f.price_max ?? max;
  const submitText = () => { if (text.trim().length > 1 && !find.isPending) { asked.current = text.trim(); find.mutate(asked.current); } };
  const forget = () => { asked.current = ""; find.reset(); setSections([]); };
  const note = find.isPending ? "Ищу раздел на ss.lv…" : !sections.length ? "Сначала напишите, что ищем"
    : fit.error ? "ss.lv сейчас не отвечает, поиск всё равно можно сохранить"
    : fit.data ? (fit.data.fits ? `Сейчас подходит: ${fit.data.fits}` : fit.data.hint || "Сейчас ничего не подходит") : "Считаю…";

  return (
    <Screen title={search ? "Поиск" : "Новый поиск"} back tabs={false} bar={
      <><div className="mut" style={{ textAlign: "center", marginBottom: 10 }} role="status">{note}</div>
        <button className="btn" disabled={(!sections.length && text.trim().length < 2) || save.isPending || find.isPending}
                onClick={() => (sections.length ? save.mutate() : submitText())}>{sections.length ? "Сохранить поиск" : "Найти раздел"}</button></>}>
      <div className="c">
        {!search && <Seg options={[["phones", "Телефоны"], ["cars", "Авто"]]} value={kind === "other" ? "phones" : kind}
                         onChange={(k) => { setKind(k); forget(); setF({ ...EMPTY, price_max: f.price_max, words_not: st.stop_words[k] }); }} />}
        <label className="lb" htmlFor="ssm-what" style={{ marginTop: search ? 0 : 15 }}>{search ? "Название" : "Что ищем"}</label>
        <input id="ssm-what" className="in" value={text} placeholder={kind === "cars" ? "VW Golf дизель до 1000" : "iPhone 14 Pro до 400"} maxLength={200}
               enterKeyHint="search" onChange={(e) => { setText(e.target.value); if (!search) forget(); }}
               onBlur={() => !search && !sections.length && submitText()}
               onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
        {find.error && !sections.length && <div className="mut" role="alert" style={{ marginTop: 8, color: "var(--red)" }}>{(find.error as Error).message}</div>}
        {!!sections.length && <div className="mut" style={{ marginTop: 8 }}>Раздел: {sections.map((x) => x.name).join(", ")}</div>}
      </div>
      <div className="c">
        <div className="between"><span className="lb" style={{ margin: 0 }}>Цена до</span>
          <span className="pr">{f.price_max === null ? "любая" : money(f.price_max)}</span></div>
        <input type="range" aria-label="Цена до" min={0} max={max} step={max > 1000 ? 50 : 10} value={price}
               style={{ ["--p" as string]: `${(price / max) * 100}%` }}
               onChange={(e) => patch({ price_max: Number(e.target.value) || null })} />
        <div className="between mut"><span>0 €</span><span>{money(max)}</span></div>
        <div className="two" style={{ marginTop: 12 }}>
          <Num label="Цена от" placeholder="от, €" value={f.price_min} onChange={(v) => patch({ price_min: v })} />
          <Num label="Точная цена до" placeholder="до, €" value={f.price_max} onChange={(v) => patch({ price_max: v })} />
        </div>
      </div>
      {kind === "phones" && (
        <div className="c"><span className="lb">Память</span>
          <Chips options={MEMORY.map((m) => [m, m === 1024 ? "1 TB" : `${m} GB`])} value={f.memory} onChange={(v) => patch({ memory: v.sort((a, b) => a - b) })} />
          {f.memory.length > 1 && (
            <details style={{ marginTop: 13 }} open={!!Object.keys(f.price_by_memory).length}>
              <summary>Своя цена для каждой памяти</summary>
              <div className="two" style={{ marginTop: 10 }}>
                {f.memory.map((m) => <Num key={m} label={`Цена до для ${m} GB`} placeholder={`${m} GB до, €`} value={f.price_by_memory[m] ?? null}
                                          onChange={(v) => { const next = { ...f.price_by_memory }; if (v === null) delete next[m]; else next[m] = v; patch({ price_by_memory: next }); }} />)}
              </div>
            </details>
          )}
        </div>
      )}
      {kind === "cars" && (
        <>
          <div className="c"><span className="lb">Год и пробег</span>
            <div className="two"><Num label="Год от" value={f.year_min} onChange={(v) => patch({ year_min: v })} />
              <Num label="Год до" value={f.year_max} onChange={(v) => patch({ year_max: v })} /></div>
            <div style={{ marginTop: 10 }}><Num label="Пробег до, км" value={f.mileage_max} onChange={(v) => patch({ mileage_max: v })} /></div></div>
          <div className="c"><span className="lb">Топливо</span>
            <Chips options={Object.entries(st.fuel)} value={f.fuel} onChange={(v) => patch({ fuel: v })} />
            <span className="lb" style={{ marginTop: 14 }}>Коробка</span>
            <Chips options={Object.entries(st.gearbox)} value={f.gearbox} onChange={(v) => patch({ gearbox: v })} /></div>
        </>
      )}
      <div className="c"><span className="lb">Не показывать, если есть слова</span>
        <Words value={f.words_not} onChange={(v) => patch({ words_not: v })} /></div>
      <details className="c" open={more} onToggle={(e) => { if (e.target === e.currentTarget) setMore(e.currentTarget.open); }}><summary>Ещё условия</summary>
        <span className="lb" style={{ marginTop: 14 }}>Состояние</span>
        <Seg options={[["", "Любое"], ["new", "Новое"], ["used", "Б/у"]]} value={f.condition} onChange={(v) => patch({ condition: v })} />
        <span className="lb" style={{ marginTop: 14 }}>Должны быть все слова</span>
        <Words value={f.words_all} onChange={(v) => patch({ words_all: v })} />
        <span className="lb" style={{ marginTop: 14 }}>Хотя бы одно из слов</span>
        <Words value={f.words_any} onChange={(v) => patch({ words_any: v })} />
        <span className="lb" style={{ marginTop: 14 }}>Только в этих городах</span>
        {!!f.city.length && <Chips options={f.city.map((c) => [c, `${c} ×`])} value={f.city} onChange={(v) => patch({ city: v })} />}
        <select className="in" aria-label="Добавить город" style={{ marginTop: f.city.length ? 10 : 0 }} value="" onChange={(e) => patch({ city: [...f.city, e.target.value] })}>
          <option value="">{f.city.length ? "Добавить город" : "Любой город"}</option>{st.cities.filter((c) => !f.city.includes(c)).map((c) => <option key={c}>{c}</option>)}</select>
        <span className="lb" style={{ marginTop: 14 }}>Расстояние по прямой</span>
        <div className="two">
          <select className="in" aria-label="Город" value={f.near_city} onChange={(e) => patch({ near_city: e.target.value, near_km: e.target.value ? f.near_km ?? 50 : null })}>
            <option value="">Вся Латвия</option>{st.cities.map((c) => <option key={c}>{c}</option>)}</select>
          <Num label="До, км" value={f.near_km} onChange={(v) => patch({ near_km: v })} />
        </div>
      </details>
      <div className="c between"><span style={{ fontWeight: 500 }}>Сообщать о снижении цены</span><Switch on={drop} label="Сообщать о снижении цены" onChange={setDrop} /></div>
      <div className="c"><span className="lb">Когда присылать</span>
        <Seg options={[["instant", "Сразу"], ["hourly", "Раз в час"], ["daily", "Раз в день"]]} value={mode} onChange={setMode} />
        <span className="lb" style={{ marginTop: 14 }}>Писать сразу и даже ночью, если дешевле</span>
        <Num label="Срочно, если дешевле, €" placeholder="не задано" value={urgent} onChange={setUrgent} /></div>
      {search && (confirm
        ? <div className="c"><div className="t">Удалить поиск вместе с находками и заметками?</div>
            <div className="two" style={{ marginTop: 12 }}><button className="btn sec sm" onClick={() => setConfirm(false)}>Нет</button>
              <button className="btn sec sm red" disabled={act.isPending} onClick={() => act.mutate("delete")}>Да, удалить</button></div></div>
        : <div className="two"><button className="btn sec sm" disabled={act.isPending} onClick={() => act.mutate("copy")}>Сделать копию</button>
            <button className="btn sec sm red" onClick={() => setConfirm(true)}>Удалить</button></div>)}
    </Screen>
  );
}

// ------------------------------------------------------------------ находки и избранное

function HitTags({ h, stages }: { h: Hit; stages?: Record<string, string> }) {
  return (
    <div className="tags">
      {!h.active && <span className="tag m">Снято</span>}
      {h.new && <span className="tag n">Новое</span>}
      {h.old_price !== null && h.price !== null && <span className="tag g">Подешевело на {money(h.old_price - h.price)}</span>}
      {h.cheap && <span className="tag o">Подозрительно дёшево</span>}
      {h.stage && stages && <span className="tag m">{stages[h.stage]}</span>}
    </div>
  );
}

function Finds({ st, fav }: { st: State; fav?: boolean }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { search } = useLocation();
  const picked = Number(new URLSearchParams(search).get("search")) || 0;
  const [sort, setSort] = useState<"new" | "price">("new");
  const [pages, setPages] = useState(1);
  const [cmp, setCmp] = useState<number[] | null>(null);
  const list = useQuery({
    queryKey: ["ss", "hits", fav ? "fav" : "all", picked, sort, pages], placeholderData: (x) => x, refetchInterval: 60_000,
    queryFn: () => ss<{ items: Hit[]; more: boolean }>(`/hits?view=${fav ? "fav" : "all"}&sort=${sort}&limit=${Math.min(200, pages * 40)}${picked ? `&search_id=${picked}` : ""}`),
  });
  const items = list.data?.items ?? [];
  // метка «Новое» остаётся на экране, пока его не закроют; на сервере просмотр отмечаем при выходе
  const shown = useRef<number[]>([]);
  shown.current = items.filter((h) => h.new || h.old_price !== null).map((h) => h.id);
  useEffect(() => () => {
    if (!fav && shown.current.length)
      ss("/seen", { method: "POST", json: { ids: shown.current } }).then(() => qc.invalidateQueries({ queryKey: ["ss", "state"] }), () => {});
  }, [fav, qc]);
  const toggle = (id: number) => setCmp((old) => old && (old.includes(id) ? old.filter((x) => x !== id)
    : old.length < 4 ? [...old, id] : (showToast("Сравнить можно до 4 объявлений"), old)));
  return (
    <Screen right={items.length > 1 && <button onClick={() => setCmp(cmp ? null : [])}>{cmp ? "Отмена" : "Сравнить"}</button>}
            bar={cmp && <button className="btn" disabled={cmp.length < 2} onClick={() => navigate(`/ss/compare/${cmp.join(",")}`)}>
              {cmp.length < 2 ? "Выберите от 2 до 4 объявлений" : `Сравнить: ${cmp.length}`}</button>}>
      <div className="hd"><h1>{fav ? "Избранное" : "Находки"}</h1>
        <button className="link" onClick={() => setSort(sort === "new" ? "price" : "new")}>{sort === "new" ? "Сначала новые" : "Сначала дешёвые"}</button></div>
      {st.searches.length > 1 && (
        <div className="chips row-scroll">
          {[{ id: 0, name: "Все" }, ...st.searches].map((s) => (
            <button key={s.id} className={s.id === picked ? "chip on" : "chip"} aria-pressed={s.id === picked}
                    onClick={() => { setPages(1); navigate(`/ss/${fav ? "fav" : "finds"}${s.id ? `?search=${s.id}` : ""}`, { replace: true }); }}>{s.name}</button>))}
        </div>
      )}
      {items.map((h) => (
        <button key={h.id} className={cmp?.includes(h.id) ? "c it sel" : "c it"} aria-pressed={cmp ? cmp.includes(h.id) : undefined}
                onClick={() => (cmp ? toggle(h.id) : navigate(`/ss/ad/${h.id}`))}>
          <div className="im"><Photo src={h.image} kind={h.kind} /></div>
          <div className="grow">
            <div className="pr">{money(h.price)}{h.old_price !== null && <span className="old">{money(h.old_price)}</span>}</div>
            <div className="nm">{h.name}</div>
            <div className="mut" style={{ marginBottom: 8 }}>{[h.city, ago(h.at)].filter(Boolean).join(" · ")}</div>
            <HitTags h={h} stages={st.stages} />
          </div>
        </button>
      ))}
      {list.data?.more && pages < 5 && <button className="btn sec" onClick={() => setPages(pages + 1)}>Показать ещё</button>}
      {list.isLoading && <div className="empty mut" role="status">Загружаю…</div>}
      {list.error && !list.data && <NoAccess error={list.error} retry={() => list.refetch()} />}
      {list.data && !items.length && (
        <div className="c empty"><div className="t">{fav ? "Пока пусто" : "Подходящего пока нет"}</div>
          <div className="mut">{fav ? "Нажмите на сердечко в объявлении или поставьте ему статус." : "Как только появится, пришлю в Telegram и покажу здесь."}</div></div>
      )}
    </Screen>
  );
}

// ------------------------------------------------------------------ объявление

const day = (iso: string) => {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString() ? "сегодня" : d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" }).replace(".", "");
};

/** Ступенчатый график, как в макете: шаг — каждая смена цены */
function PriceChart({ history }: { history: { price: number; at: string }[] }) {
  const pts = history.slice(-6);
  const lo = Math.min(...pts.map((p) => p.price)), hi = Math.max(...pts.map((p) => p.price));
  const w = 313, y = (p: number) => 30 + ((hi - p) / (hi - lo || 1)) * 52;
  const x = (i: number) => 8 + (i * (w - 16)) / pts.length;
  const path = pts.map((p, i) => `${i ? `V${y(p.price)}` : `M8 ${y(p.price)}`}H${i === pts.length - 1 ? w - 8 : x(i + 1)}`).join("");
  const last = pts[pts.length - 1];
  const color = last.price <= pts[0].price ? "var(--gr)" : "var(--or)";
  const dense = pts.length > 4;
  return (
    <svg className="chart" viewBox={`0 0 ${w} 112`} role="img" aria-label={"История цены: " + pts.map((p) => `${day(p.at)} ${money(p.price)}`).join(", ")}>
      <path d={path} fill="none" stroke={color} strokeWidth="2.5" strokeLinejoin="round" />
      <circle cx={w - 8} cy={y(last.price)} r="5" fill={color} />
      {pts.map((p, i) => {
        const end = i === pts.length - 1;
        if (dense && !end && i) return null;
        return (
          <g key={p.at + i}>
            <text x={end ? w - 8 : x(i) + (i ? 5 : 0)} y={y(p.price) - 10} textAnchor={end ? "end" : "start"} fill="var(--ink)">{money(p.price)}</text>
            {(!end || pts.length < 4) && <text x={end ? x(i) + 5 : x(i)} y="108" fill="var(--mut)">{day(p.at)}</text>}
          </g>
        );
      })}
      {pts.length >= 4 && <text x={w - 8} y="108" textAnchor="end" fill="var(--mut)">{day(last.at)}</text>}
    </svg>
  );
}

const localInput = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
};

function Ad({ st }: { st: State }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const key = useMemo(() => ["ss", "ad", id], [id]);
  const q = useQuery({ queryKey: key, queryFn: () => ss<HitFull>(`/hits/${id}`) });
  const [full, setFull] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [remind, setRemind] = useState<string | null>(null);
  const upd = useMutation({
    mutationFn: (json: Record<string, unknown>) => ss<HitFull>(`/hits/${id}`, { method: "PATCH", json }),
    onSuccess: (d) => { qc.setQueryData(key, d); qc.invalidateQueries({ queryKey: ["ss", "hits"] }); qc.invalidateQueries({ queryKey: ["ss", "state"] }); },
    onError: fail,
  });
  const h = q.data;
  if (!h) return <Screen title="Объявление" back tabs={false}>{q.error ? <NoAccess error={q.error} retry={() => q.refetch()} /> : <div className="empty mut" role="status">Загружаю…</div>}</Screen>;

  const facts: [string, string][] = ([["Состояние", h.condition], ["Память", h.memory ? `${h.memory} GB` : ""], ["Год", h.year ? String(h.year) : ""],
    ["Пробег", h.mileage ? `${Math.round(h.mileage / 1000)} тыс. км` : ""], ["Двигатель", [h.engine, h.fuel].filter(Boolean).join(", ")], ["Коробка", h.gearbox]] as [string, string][])
    .filter(([, v]) => v);
  const known = /^(сост|памят|объ|год|пробег|двиг|кпп|короб|место|город|цена)/i;
  const extra = Object.entries(h.options).filter(([k]) => !known.test(k));
  const first = h.history[0]?.price, change = first !== undefined && h.price !== null ? h.price - first : 0;
  const list = st.checklists[h.kind];
  return (
    <Screen title="Объявление" back tabs={false} bar={
      <div className="row">
        <button className="btn sec" style={{ flex: 1 }} disabled={upd.isPending}
                onClick={() => upd.mutate({ hidden: true }, { onSuccess: () => { showToast("Больше не покажу"); navigate(-1); } })}>Скрыть</button>
        <a className="btn" style={{ flex: 2 }} href={h.url} target="_blank" rel="noreferrer"
           onClick={(e) => { const tg = window.Telegram?.WebApp; if (tg) { e.preventDefault(); tg.openLink(h.url); } }}>Открыть на ss.lv</a>
      </div>}>
      <div className="photo-wrap" style={{ marginTop: -18 }}>
        <div className="photos">{(h.images.length ? h.images : [""]).map((src) => <Photo key={src} src={src} kind={h.kind} big />)}</div>
        {h.images.length > 1 && <span className="count">{h.images.length} фото</span>}
      </div>
      <div>
        <div className="between">
          <div className="pr" style={{ fontSize: 31 }}>{money(h.price)}{change < 0 && <span className="old" style={{ fontSize: 17 }}>{money(first)}</span>}</div>
          <button aria-label={h.favorite ? "Убрать из избранного" : "В избранное"} aria-pressed={h.favorite} style={{ color: "var(--acc)" }}
                  onClick={() => upd.mutate({ favorite: !h.favorite })}><Heart size={30} fill={h.favorite ? "currentColor" : "none"} /></button>
        </div>
        <div style={{ fontSize: 18, fontWeight: 600 }}>{h.name}</div>
        <div className="mut" style={{ marginBottom: 8 }}>{[h.city, `замечено ${ago(h.first_seen_at)}`].filter(Boolean).join(" · ")}</div>
        <HitTags h={{ ...h, new: false, old_price: null, stage: "" }} />
      </div>
      {(!!facts.length || !!h.unknown.length) && (
        <div className="c sp">{facts.map(([k, v]) => <div key={k}><span className="mut">{k}</span><b>{v}</b></div>)}
          {!!h.unknown.length && <div style={{ gridColumn: "1 / -1" }} className="mut">Не указано: {h.unknown.join(", ")}</div>}</div>
      )}
      {!!h.history.length && (
        <div className="c"><div className="between"><span className="lb" style={{ margin: 0 }}>История цены</span>
          {change !== 0 && <span className={change < 0 ? "tag g" : "tag o"}>{change < 0 ? "−" : "+"}{money(Math.abs(change))}</span>}</div>
          {h.history.length > 1 ? <PriceChart history={h.history} /> : <div className="mut" style={{ marginTop: 6 }}>С {day(h.history[0].at)} цена не менялась</div>}</div>
      )}
      {(st.ai || h.ai) && <Analysis h={h} on={st.ai} done={(d) => qc.setQueryData(key, d)} />}
      {h.kind === "cars" && (
        <div className="c"><span className="lb">Проверка на CSDD</span>
          <div className="mut">Нужен номер машины: спросите его у продавца. Пробег с каждого техосмотра виден бесплатно после входа в e-CSDD, срок техосмотра виден и без входа.</div>
          <div className="two" style={{ marginTop: 12 }}><Out href="https://e.csdd.lv/">Пробег</Out><Out href="https://e.csdd.lv/chkta">Техосмотр</Out></div></div>
      )}
      <div className="c"><span className="lb">Статус покупки</span>
        <Chips options={Object.entries(st.stages)} value={h.stage ? [h.stage] : []} onChange={(v) => upd.mutate({ stage: v.find((x) => x !== h.stage) ?? "" })} />
        <label className="lb" style={{ marginTop: 14 }} htmlFor="ssm-note">Заметка</label>
        <textarea id="ssm-note" className="in" maxLength={4000} value={note ?? h.note} placeholder="О чём договорились, что проверить"
                  onChange={(e) => setNote(e.target.value)} onBlur={() => { if (note !== null && note !== h.note) upd.mutate({ note }, { onSuccess: () => setNote(null) }); }} />
        <label className="lb" style={{ marginTop: 14 }} htmlFor="ssm-remind">Напомнить в Telegram</label>
        <input id="ssm-remind" type="datetime-local" className="in" value={remind ?? localInput(h.remind_at)} onChange={(e) => setRemind(e.target.value)}
               onBlur={() => { if (remind !== null) upd.mutate({ remind_at: remind ? new Date(remind).toISOString() : null }, { onSettled: () => setRemind(null) }); }} />
      </div>
      {h.text && <div className="c"><span className="lb">Описание</span>
        <div className={full || h.text.length < 260 ? "txt" : "txt cut"}>{h.text}</div>
        {!full && h.text.length >= 260 && <button className="link" style={{ marginTop: 8 }} onClick={() => setFull(true)}>Показать полностью</button>}
        {!!extra.length && <div className="sp" style={{ marginTop: 12 }}>{extra.map(([k, v]) => <div key={k}><span className="mut">{k}</span><b>{v}</b></div>)}</div>}</div>}
      <details className="c"><summary>Чек-лист осмотра · {h.checklist.length} из {list.length}</summary>
        <div style={{ marginTop: 8 }}>{list.map((x) => (
          <label className="check" key={x}><input type="checkbox" checked={h.checklist.includes(x)} disabled={upd.isPending}
            onChange={(e) => upd.mutate({ checklist: e.target.checked ? [...h.checklist, x] : h.checklist.filter((y) => y !== x) })} /><span>{x}</span></label>))}</div>
      </details>
      <Resale h={h} save={(costs) => upd.mutate({ costs })} />
    </Screen>
  );
}

function Out({ href, children }: { href: string; children: string }) {
  return <a className="btn sec sm" href={href} target="_blank" rel="noreferrer"
            onClick={(e) => { const tg = window.Telegram?.WebApp; if (tg) { e.preventDefault(); tg.openLink(href); } }}>{children}</a>;
}

function Analysis({ h, on, done }: { h: HitFull; on: boolean; done: (d: HitFull) => void }) {
  const run = useMutation({
    mutationFn: (refresh: boolean) => ss<HitFull>(`/hits/${h.id}/ai`, { method: "POST", json: { refresh } }), onSuccess: done, onError: fail,
  });
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => showToast("Скопировано"), () => showToast("Не скопировалось: выделите текст вручную"));
  const a = h.ai;
  const wait = <div className="mut" role="status" style={{ marginTop: 10 }}>Читаю описание и фото. Это займёт до минуты.</div>;
  if (!a) return (
    <div className="c"><span className="lb">Разбор ИИ</span>
      <div className="mut" style={{ marginBottom: 12 }}>Перевод, плюсы и минусы, что видно на фото, вопросы продавцу и текст для торга.</div>
      <button className="btn sec sm" style={{ width: "100%" }} disabled={run.isPending} onClick={() => run.mutate(false)}>{run.isPending ? "Разбираю…" : "Разобрать объявление"}</button>
      {run.isPending && wait}</div>
  );
  const list = (title: string, items: string[], tone = "") => !!items.length && (
    <div className="ai-b"><b className={tone}>{title}</b><ul>{items.map((x) => <li key={x}>{x}</li>)}</ul></div>);
  return (
    <div className="c ai"><div className="between"><span className="lb" style={{ margin: 0 }}>Разбор ИИ</span>
      {on && <button className="link" disabled={run.isPending} onClick={() => run.mutate(true)}>{run.isPending ? "Обновляю…" : "Обновить"}</button>}</div>
      {run.isPending && wait}
      {a.price !== h.price && <div className="mut" style={{ marginTop: 8 }}>Цена с тех пор изменилась: разбор сделан при {money(a.price)}.</div>}
      <div className="txt" style={{ marginTop: 8 }}>{a.summary}</div>
      {list("Плюсы", a.pros, "good")}{list("Минусы", a.cons, "warn")}{list("Проверить", a.risks)}
      {a.photos && <div className="ai-b"><b>На фото</b><div>{a.photos}</div></div>}
      {list("Спросить у продавца", a.questions)}
      {a.translation && <details style={{ marginTop: 14 }}><summary>Перевод описания</summary><div className="txt" style={{ marginTop: 8 }}>{a.translation}</div></details>}
      {(a.message_lv || a.message_ru) && (
        <details style={{ marginTop: 14 }}><summary>Написать продавцу{a.offer ? `: предложить ${money(a.offer)}` : ""}</summary>
          {([["По-латышски", a.message_lv], ["По-русски", a.message_ru]] as const).filter(([, t]) => t).map(([label, t]) => (
            <div key={label} className="ai-b"><div className="between"><b>{label}</b><button className="link" onClick={() => copy(t)}>Скопировать</button></div>
              <div className="txt">{t}</div></div>))}</details>)}
      <div className="mut" style={{ marginTop: 12 }}>ИИ может ошибаться. Перед покупкой проверьте всё сами.</div>
    </div>
  );
}

function Resale({ h, save }: { h: HitFull; save: (c: Record<string, number | null>) => void }) {
  const [c, setC] = useState<Record<string, number | null>>({ buy: h.price, repair: null, other: null, sell: null, ...h.costs });
  const spent = (c.buy ?? 0) + (c.repair ?? 0) + (c.other ?? 0);
  const profit = c.sell ? c.sell - spent : null;
  return (
    <details className="c" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) save(c); }}><summary>Калькулятор перепродажи</summary>
      <div className="two" style={{ marginTop: 12 }}>
        {([["buy", "Покупка, €"], ["repair", "Ремонт, €"], ["other", "Расходы, €"], ["sell", "Продажа, €"]] as const).map(([k, label]) => (
          <label key={k}><span className="mut">{label}</span><Num label={label} placeholder="0" value={c[k] ?? null} onChange={(v) => setC({ ...c, [k]: v })} /></label>))}
      </div>
      <div className="between" style={{ marginTop: 12 }}><span className="mut">Потратите {money(spent)}</span>
        {profit !== null && <span className={profit >= 0 ? "tag g" : "tag o"}>{profit >= 0 ? "Прибыль" : "Убыток"} {money(Math.abs(profit))}</span>}</div>
    </details>
  );
}

// ------------------------------------------------------------------ сравнение

function Compare() {
  const { ids = "" } = useParams();
  const navigate = useNavigate();
  const q = useQuery({ queryKey: ["ss", "compare", ids], queryFn: () => ss<HitFull[]>(`/compare?ids=${ids}`) });
  const d = q.data ?? [];
  const best = (vals: (number | null)[], high = false) => {
    const v = vals.filter((x): x is number => x !== null);
    return v.length > 1 && new Set(v).size > 1 ? (high ? Math.max(...v) : Math.min(...v)) : null;
  };
  const rows: [string, (h: HitFull) => string, ((h: HitFull) => number | null)?, boolean?][] = [
    ["Цена", (h) => money(h.price), (h) => h.price], ["Память", (h) => (h.memory ? `${h.memory} GB` : ""), (h) => h.memory, true],
    ["Год", (h) => String(h.year ?? ""), (h) => h.year, true], ["Пробег", (h) => (h.mileage ? `${Math.round(h.mileage / 1000)} тыс. км` : ""), (h) => h.mileage],
    ["Двигатель", (h) => h.engine], ["Топливо", (h) => h.fuel], ["Коробка", (h) => h.gearbox], ["Состояние", (h) => h.condition], ["Город", (h) => h.city],
    ["Замечено", (h) => ago(h.first_seen_at)], ["Снижение", (h) => { const a = h.history[0]?.price; return a && h.price !== null && h.price < a ? `−${money(a - h.price)}` : ""; }],
    ["Внимание", (h) => (h.cheap ? "Подозрительно дёшево" : "")], ["Заметка", (h) => h.note]];
  return (
    <Screen title="Сравнение" back tabs={false}>
      {q.error ? <NoAccess error={q.error} retry={() => q.refetch()} /> : !q.data ? <div className="empty mut" role="status">Загружаю…</div> : (
        <div className="c cmp"><table>
          <thead><tr><th scope="col"><span className="mut">Объявление</span></th>{d.map((h) => (
            <th scope="col" key={h.id}><button onClick={() => navigate(`/ss/ad/${h.id}`)}><div className="im"><Photo src={h.image} kind={h.kind} /></div>
              <div className="nm link" style={{ marginTop: 6 }}>{h.name}</div></button></th>))}</tr></thead>
          <tbody>{rows.filter(([, text]) => d.some((h) => text(h))).map(([label, text, num, high]) => {
            const top = num ? best(d.map(num), high) : null;
            return <tr key={label}><th scope="row">{label}</th>{d.map((h) => <td key={h.id} className={top !== null && num!(h) === top ? "best" : ""}>{text(h) || "—"}</td>)}</tr>;
          })}</tbody>
        </table></div>
      )}
      {!!d.length && <div className="mut">Зелёным отмечено лучшее значение в строке.</div>}
    </Screen>
  );
}

// ------------------------------------------------------------------ настройки

function SettingsPage({ st }: { st: State }) {
  const qc = useQueryClient();
  const [c, setC] = useState<Conf>(st.settings);
  const save = useMutation({
    mutationFn: (json: Conf) => ss<Conf>("/settings", { method: "PUT", json }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["ss", "state"] }); showToast("Сохранено"); }, onError: fail,
  });
  const time = (k: "quiet_from" | "quiet_to" | "digest_at", label: string) => (
    <label><span className="mut">{label}</span><input type="time" className="in" value={c[k]} onChange={(e) => setC({ ...c, [k]: e.target.value })}
                                                      onBlur={() => c[k] && c[k] !== st.settings[k] && save.mutate(c)} /></label>);
  return (
    <Screen>
      <div className="hd"><h1>Настройки</h1></div>
      <div className="c"><div className="between"><span className="t">Тихие часы</span>
        <Switch on={c.quiet_on} label="Тихие часы" onChange={(v) => { const next = { ...c, quiet_on: v }; setC(next); save.mutate(next); }} /></div>
        <div className="mut">Ночные находки придут утром. Срочные приходят всегда.</div>
        {c.quiet_on && <div className="two" style={{ marginTop: 12 }}>{time("quiet_from", "С")}{time("quiet_to", "До")}</div>}</div>
      <div className="c"><div className="t">Сводка раз в день</div><div className="mut" style={{ marginBottom: 12 }}>Для поисков с отправкой «раз в день».</div>
        {time("digest_at", "Время")}</div>
      <div className="c"><div className="t">Telegram</div><div className="mut">{st.telegram ? "Подключён, уведомления приходят в чат с ботом." : "Не подключён. Привяжите его на сайте: Настройки → «Привязать Telegram»."}</div></div>
      <div className="mut">Тема, светлая или тёмная, берётся из {inTelegram ? "вашего Telegram" : "настроек устройства"}.</div>
    </Screen>
  );
}
