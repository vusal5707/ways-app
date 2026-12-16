/* Визуальный конструктор сценария (как в n8n): триггер и шаги — блоки, связи — стрелки.
   У условия два выхода: «да» и «нет». Сценарий без связей показывается цепочкой по порядку шагов. */
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  Background, BackgroundVariant, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useNodesState,
  useReactFlow, type Connection, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Check, LayoutGrid, Loader2, Plus, Trash2, Workflow, X } from "lucide-react";
import clsx from "clsx";
import { toast } from "sonner";
import type { ScMeta, ScRun, ScStep, ScTrigger, Scenario } from "../lib/api";
import { Modal } from "./ui";
import { STEP_DEFAULTS, STEP_HINT, StepForm, TriggerForm, type Models } from "./ScenarioForms";
import { STEP_ICON, TRIGGER_ICON, triggerText } from "../pages/Scenarios";

const TRIGGER = "__trigger";
const COL = 300;
const ROW = 150;

type Graph = { trigger: ScTrigger; steps: ScStep[] };
type RunMark = "done" | "active" | "failed" | undefined;
type NodeData = {
  title: string; subtitle: string; kind: string; isTrigger?: boolean; isCondition?: boolean; mark?: RunMark;
  connected: boolean; selected?: boolean;
};

export const isGraph = (g: Graph) => "start" in g.trigger || g.steps.some((s) => "next" in s);

/** Связи и координаты: у старого «списочного» сценария шаги соединяются по порядку и раскладываются в ряд. */
export function toGraph(g: Graph): Graph {
  const graph = isGraph(g);
  const steps = g.steps.map((s, i) => (graph ? { ...s } : { ...s, next: g.steps[i + 1]?.id ?? null }));
  const trigger: ScTrigger = graph ? { ...g.trigger } : { ...g.trigger, start: g.steps[0]?.id ?? null };
  if (!trigger.pos || steps.some((s) => !s.pos)) layout(trigger, steps, false);
  return { trigger, steps };
}

/** Раскладка слева направо по уровням от триггера; ветка «нет» уходит вниз. force — переложить всё. */
export function layout(trigger: ScTrigger, steps: ScStep[], force: boolean) {
  const byId = new Map(steps.map((s) => [s.id, s]));
  if (force || !trigger.pos) trigger.pos = { x: 0, y: 0 };
  const seen = new Set<string>();
  const rows = new Map<number, number>();
  const place = (id: string | null | undefined, col: number, row: number) => {
    if (!id || seen.has(id) || !byId.has(id)) return;
    seen.add(id);
    const s = byId.get(id)!;
    const r = Math.max(row, rows.get(col) ?? row);
    rows.set(col, r + 1);
    if (force || !s.pos) s.pos = { x: trigger.pos.x + col * COL, y: trigger.pos.y + r * ROW };
    place(s.next, col + 1, r);
    place(s.else, col + 1, r + 1);
  };
  place(trigger.start, 1, 0);
  const extra = Math.max(1, ...Array.from(rows.values())) + 1;
  steps.filter((s) => !seen.has(s.id)).forEach((s, i) => {
    if (force || !s.pos) s.pos = { x: trigger.pos.x + COL * (1 + (i % 4)), y: trigger.pos.y + ROW * (extra + Math.floor(i / 4)) };
  });
}

function reachable(g: Graph): Set<string> {
  const byId = new Map(g.steps.map((s) => [s.id, s]));
  const out = new Set<string>();
  const walk = (id?: string | null) => {
    if (!id || out.has(id) || !byId.has(id)) return;
    out.add(id);
    walk(byId.get(id)!.next);
    walk(byId.get(id)!.else);
  };
  walk(g.trigger.start);
  return out;
}

function makesCycle(g: Graph, from: string, to: string): boolean {
  const byId = new Map(g.steps.map((s) => [s.id, s]));
  const stack = [to];
  const seen = new Set<string>();
  while (stack.length) {
    const id = stack.pop()!;
    if (id === from) return true;
    if (seen.has(id)) continue;
    seen.add(id);
    const s = byId.get(id);
    if (s?.next) stack.push(s.next);
    if (s?.else) stack.push(s.else);
  }
  return false;
}

function summary(step: ScStep, meta: ScMeta, models: Models): string {
  const c = step.config ?? {};
  const model = (id?: string) => (id ? models.all?.find((m) => m.endpoint_id === id)?.title ?? id : "модель не выбрана");
  switch (step.type) {
    case "idea": return (c.use_trends ? "по трендам · " : "") + (c.topics?.length ? `рубрики: ${c.topics.join(", ")}` : c.brief || (c.use_trends ? "тренд выбирает ИИ" : "тему выбирает ИИ"));
    case "condition": return ({ contains: `есть слова: ${(c.words ?? []).join(", ") || "—"}`, not_contains: `нет слов: ${(c.words ?? []).join(", ") || "—"}`,
      ai: `ИИ: ${c.question || "подходит?"}`, weekday: "день недели", budget: `бюджет ≥ $${c.min_usd ?? 1}` } as Record<string, string>)[c.kind ?? "contains"] ?? "";
    case "generate": return c.preset_id ? `пресет: ${meta.presets.find((p) => p.id === c.preset_id)?.name ?? c.preset_id}` : model(c.endpoint_id);
    case "link_video": return `${meta.link_styles[c.style] ? ({ review: "обзор", ad: "реклама", news: "новость" } as Record<string, string>)[c.style] : "обзор"} · ${c.seconds ?? 30} с`;
    case "ugc": return `${c.seconds ?? 15} с · ${model(c.endpoint_id)}`;
    case "clips": return `${c.count ?? 3} ролика по ${c.min_seconds ?? 15}–${c.max_seconds ?? 60} с`;
    case "publish": return (c.approval ?? true) ? "с одобрением в Telegram" : "сразу, без одобрения";
    case "notify": return c.text || "сообщение в Telegram";
    case "delay": return `${c.minutes ?? 60} мин`;
    default: return "";
  }
}

// ------------------------------------------------------------------ блоки

function FlowNode({ data, selected }: NodeProps<Node<NodeData>>) {
  const Icon = (data.isTrigger ? TRIGGER_ICON[data.kind] : STEP_ICON[data.kind]) ?? Workflow;
  return (
    <div className={clsx("flow-node group w-[220px] rounded-2xl border bg-surface p-3 shadow-lg transition",
      selected ? "border-accent shadow-[0_0_0_3px_rgba(139,92,246,.25)]" : "border-line hover:border-line-strong",
      !data.connected && !data.isTrigger && "opacity-55",
      data.mark === "done" && "!border-ok/60", data.mark === "failed" && "!border-danger/70",
      data.mark === "active" && "!border-sky-400/80")}>
      {!data.isTrigger && <Handle type="target" position={Position.Left} className="flow-handle" />}
      <div className="flex items-start gap-2.5">
        <span className={clsx("grid h-8 w-8 shrink-0 place-items-center rounded-xl",
          data.isTrigger ? "bg-surface-2 text-main ring-1 ring-line" : "bg-accent/12 text-accent-strong")}>
          <Icon size={15} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium leading-tight">{data.title}</div>
          <div className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-muted">{data.subtitle}</div>
        </div>
        {data.mark && (
          <span className={clsx("grid h-5 w-5 shrink-0 place-items-center rounded-full text-white",
            data.mark === "done" && "bg-ok", data.mark === "failed" && "bg-danger", data.mark === "active" && "bg-sky-500")}>
            {data.mark === "done" ? <Check size={12} /> : data.mark === "failed" ? <X size={12} /> : <Loader2 size={12} className="animate-spin" />}
          </span>
        )}
      </div>
      {data.isCondition ? (
        <>
          <Handle id="next" type="source" position={Position.Right} style={{ top: "34%" }} className="flow-handle flow-yes" />
          <Handle id="else" type="source" position={Position.Right} style={{ top: "74%" }} className="flow-handle flow-no" />
          <span className="pointer-events-none absolute -right-7 top-[34%] -translate-y-1/2 text-[11px] font-medium text-ok">да</span>
          <span className="pointer-events-none absolute -right-8 top-[74%] -translate-y-1/2 text-[11px] font-medium text-danger">нет</span>
        </>
      ) : <Handle id="next" type="source" position={Position.Right} className="flow-handle" />}
    </div>
  );
}

const nodeTypes = { flow: FlowNode };

// ------------------------------------------------------------------ холст

type Props = {
  value: Graph; onChange: (g: Graph) => void; meta: ScMeta; models: Models; sc: Scenario; lastRun?: ScRun;
};

function Canvas({ value, onChange, meta, models, sc, lastRun }: Props) {
  const g = useMemo(() => toGraph(value), [value]);
  const flow = useReactFlow();
  const wrap = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [palette, setPalette] = useState(false);
  const dark = document.documentElement.classList.contains("dark");
  const wide = typeof window !== "undefined" && window.matchMedia("(min-width: 1024px)").matches;

  const marks = useMemo(() => {
    const m: Record<string, RunMark> = {};
    if (!lastRun) return m;
    for (const id of lastRun.path ?? []) m[id] = "done";
    if (lastRun.current) m[lastRun.current] = lastRun.status === "failed" ? "failed" : ["queued", "running", "waiting"].includes(lastRun.status) ? "active" : undefined;
    return m;
  }, [lastRun]);

  const connected = useMemo(() => reachable(g), [g]);
  const build = useCallback((): Node<NodeData>[] => [
    { id: TRIGGER, type: "flow", position: g.trigger.pos ?? { x: 0, y: 0 }, deletable: false,
      data: { title: meta.triggers[g.trigger.type] ?? "Триггер", subtitle: triggerText({ ...sc, trigger: g.trigger }), kind: g.trigger.type,
              isTrigger: true, connected: true } },
    ...g.steps.map((s) => ({
      id: s.id, type: "flow", position: s.pos ?? { x: 0, y: 0 },
      data: { title: meta.steps[s.type] ?? s.type, subtitle: summary(s, meta, models), kind: s.type, isCondition: s.type === "condition",
              mark: marks[s.id], connected: connected.has(s.id) },
    })),
  ], [g, meta, models, sc, marks, connected]);

  const [nodes, setNodes, onNodesChange] = useNodesState<Node<NodeData>>(build());
  useEffect(() => {
    setNodes((old) => build().map((n) => ({ ...n, selected: old.find((o) => o.id === n.id)?.selected ?? n.id === selected })));
  }, [build, setNodes, selected]);

  const edges: Edge[] = useMemo(() => {
    const out: Edge[] = [];
    const style = { strokeWidth: 2 };
    if (g.trigger.start) out.push({ id: `${TRIGGER}>${g.trigger.start}`, source: TRIGGER, sourceHandle: "next", target: g.trigger.start, animated: true, style });
    for (const s of g.steps) {
      const done = (id?: string | null) => !!id && marks[s.id] === "done" && !!marks[id];
      if (s.next) out.push({ id: `${s.id}>next>${s.next}`, source: s.id, sourceHandle: "next", target: s.next, style: { ...style, stroke: done(s.next) ? "var(--color-ok, #22c55e)" : undefined } });
      if (s.else) out.push({ id: `${s.id}>else>${s.else}`, source: s.id, sourceHandle: "else", target: s.else, style: { ...style, strokeDasharray: "6 4", stroke: done(s.else) ? "var(--color-ok, #22c55e)" : "#f43f5e99" } });
    }
    return out;
  }, [g, marks]);

  const commit = (trigger: ScTrigger, steps: ScStep[]) => onChange({ trigger, steps });

  const setLink = (source: string, handle: string | null | undefined, target: string | null) => {
    if (source === TRIGGER) return commit({ ...g.trigger, start: target }, g.steps);
    commit(g.trigger, g.steps.map((s) => (s.id === source ? { ...s, [handle === "else" ? "else" : "next"]: target } : s)));
  };

  const onConnect = (c: Connection) => {
    if (!c.target || c.target === TRIGGER || c.source === c.target) return;
    if (c.source !== TRIGGER && makesCycle(g, c.source, c.target)) {
      toast.error("Так получится петля — сценарий ходил бы по кругу");
      return;
    }
    setLink(c.source, c.sourceHandle, c.target);
  };

  const removeEdge = (e: Edge) => {
    const before = g;
    setLink(e.source, e.sourceHandle, null);
    toast("Связь удалена", { action: { label: "Вернуть", onClick: () => onChange(before) } });
  };

  const removeSteps = (ids: string[]) => {
    const gone = new Set(ids);
    const steps = g.steps.filter((s) => !gone.has(s.id))
      .map((s) => ({ ...s, next: s.next && gone.has(s.next) ? null : s.next, ...(s.else && gone.has(s.else) ? { else: null } : {}) }));
    commit({ ...g.trigger, start: g.trigger.start && gone.has(g.trigger.start) ? null : g.trigger.start }, steps);
    if (selected && gone.has(selected)) setSelected(null);
  };
  const removeStep = (id: string) => removeSteps([id]);

  const addStep = (type: string, at?: { x: number; y: number }) => {
    const id = Math.random().toString(36).slice(2, 10);
    const sel = g.steps.find((s) => s.id === selected);
    const fromTrigger = selected === TRIGGER && !g.trigger.start;
    let pos = at;
    if (!pos) {
      if (sel) pos = { x: (sel.pos?.x ?? 0) + COL, y: sel.pos?.y ?? 0 };
      else if (fromTrigger) pos = { x: (g.trigger.pos?.x ?? 0) + COL, y: g.trigger.pos?.y ?? 0 };
      else {
        const r = wrap.current?.getBoundingClientRect();
        pos = flow.screenToFlowPosition({ x: (r?.left ?? 0) + (r?.width ?? 600) / 2 - 110, y: (r?.top ?? 0) + (r?.height ?? 400) / 2 - 30 });
      }
    }
    const step: ScStep = { id, type, config: { ...STEP_DEFAULTS[type] }, pos, next: null };
    let steps = [...g.steps, step];
    let trigger = g.trigger;
    // новый блок сразу встаёт после выбранного, если у того свободен выход
    if (!at && sel && !sel.next) steps = steps.map((s) => (s.id === sel.id ? { ...s, next: id } : s));
    else if (!at && (fromTrigger || (!g.trigger.start && g.steps.length === 0))) trigger = { ...g.trigger, start: id };
    commit(trigger, steps);
    setSelected(id);
    setPalette(false);
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    const type = e.dataTransfer.getData("application/ways-step");
    if (!type) return;
    const p = flow.screenToFlowPosition({ x: e.clientX - 110, y: e.clientY - 30 });
    addStep(type, p);
  };

  const tidy = () => {
    const t = { ...g.trigger };
    const steps = g.steps.map((s) => ({ ...s }));
    layout(t, steps, true);
    commit(t, steps);
    setTimeout(() => flow.fitView({ padding: 0.2, duration: 400 }), 50);
  };

  const selStep = g.steps.find((s) => s.id === selected);
  const panel = selected && (selected === TRIGGER || selStep) ? (
    <div className="flex h-full flex-col">
      <div className="flex items-start gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <div className="font-medium">{selected === TRIGGER ? "Когда запускать" : meta.steps[selStep!.type]}</div>
          {selStep && <div className="text-xs text-muted">{STEP_HINT[selStep.type]}</div>}
        </div>
        {selStep && <button className="btn btn-quiet btn-icon text-danger" title="Удалить блок" onClick={() => removeStep(selStep.id)}><Trash2 size={15} /></button>}
        <button className="btn btn-quiet btn-icon" onClick={() => setSelected(null)}><X size={16} /></button>
      </div>
      <div className="flex-1 overflow-y-auto p-4">
        {selected === TRIGGER
          ? <TriggerForm t={g.trigger} sc={sc} meta={meta} set={(p) => commit({ ...g.trigger, ...p }, g.steps)} />
          : <StepForm key={selStep!.id} step={selStep!} meta={meta} models={models}
                      set={(config) => commit(g.trigger, g.steps.map((s) => (s.id === selStep!.id ? { ...s, config } : s)))} />}
        {selStep && !connected.has(selStep.id) && (
          <p className="mt-4 rounded-xl border border-warn/40 bg-warn/10 p-3 text-xs text-warn">
            Блок не соединён с триггером и не выполнится. Протяните стрелку к нему от предыдущего блока.
          </p>
        )}
      </div>
    </div>
  ) : null;

  return (
    <div className="card relative overflow-hidden !p-0">
      <div ref={wrap} className="relative h-[calc(100dvh-330px)] min-h-[420px]" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
        <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={nodeTypes} colorMode={dark ? "dark" : "light"}
          onNodesChange={onNodesChange} onConnect={onConnect}
          onNodeDragStop={(_e, _n, moved) => {
            const pos = new Map(moved.map((n) => [n.id, n.position]));
            commit(pos.has(TRIGGER) ? { ...g.trigger, pos: pos.get(TRIGGER)! } : g.trigger,
                   g.steps.map((s) => (pos.has(s.id) ? { ...s, pos: pos.get(s.id)! } : s)));
          }}
          onNodeClick={(_e, n) => setSelected(n.id)} onPaneClick={() => setSelected(null)}
          onEdgeClick={(_e, edge) => removeEdge(edge)}
          onNodesDelete={(ns) => removeSteps(ns.map((n) => n.id).filter((id) => id !== TRIGGER))}
          deleteKeyCode={["Delete", "Backspace"]} edgesReconnectable={false}
          onInit={(inst) => setTimeout(() => inst.fitView(wide ? { padding: 0.2, maxZoom: 1, minZoom: 0.4 }
            // на телефоне начинаем с триггера и первого шага, дальше — пальцем
            : { padding: 0.15, maxZoom: 0.85, nodes: [{ id: TRIGGER }, ...(g.trigger.start ? [{ id: g.trigger.start }] : [])] }), 80)}
          minZoom={0.3} maxZoom={1.6}
          proOptions={{ hideAttribution: true }} defaultEdgeOptions={{ type: "smoothstep" }}
        >
          <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} />
          <Controls showInteractive={false} position="bottom-left" />
          {wide && <MiniMap pannable zoomable position="bottom-right" className="!bg-surface-2" maskColor={dark ? "rgba(8,8,10,.6)" : "rgba(246,246,248,.6)"} />}
        </ReactFlow>

        {/* палитра блоков */}
        <div className="absolute left-3 top-3 z-10 flex gap-2">
          <button className="btn btn-primary" onClick={() => setPalette(!palette)}><Plus size={16} /> Блок</button>
          <button className="btn btn-ghost bg-surface" onClick={tidy} title="Разложить блоки ровно"><LayoutGrid size={15} /><span className="hidden sm:inline">Разложить</span></button>
        </div>
        {palette && (
          <div className="card absolute left-3 top-16 z-20 grid w-[260px] gap-1 p-2">
            <div className="px-2 pb-1 pt-0.5 text-xs text-muted">Нажмите или перетащите на холст</div>
            {Object.entries(meta.steps).map(([k, label]) => {
              const Icon = STEP_ICON[k] ?? Workflow;
              return (
                <button key={k} draggable onDragStart={(e) => e.dataTransfer.setData("application/ways-step", k)}
                        onClick={() => addStep(k)}
                        className="flex items-center gap-2.5 rounded-xl px-2 py-1.5 text-left text-sm transition hover:bg-surface-2">
                  <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent/12 text-accent-strong"><Icon size={14} /></span>{label}
                </button>
              );
            })}
          </div>
        )}
        {g.steps.length === 0 && (
          <div className="pointer-events-none absolute inset-0 grid place-items-center text-sm text-muted">
            Нажмите «Блок» и добавьте первый шаг
          </div>
        )}

        {/* настройки выбранного блока: справа на компьютере */}
        {wide && panel && (
          <div className="absolute inset-y-0 right-0 z-20 w-[380px] border-l border-line bg-surface/95 backdrop-blur">{panel}</div>
        )}
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-1 border-t border-line px-4 py-2.5 text-xs text-muted">
        <span>Тяните от кружка справа к блоку — связь. Нажмите на стрелку — удалить связь.</span>
        <span>У условия два выхода: <span className="text-ok">да</span> и <span className="text-danger">нет</span>.</span>
        {lastRun && <span>Отмечен путь последнего запуска.</span>}
      </div>
      {!wide && <Modal open={!!panel} onClose={() => setSelected(null)} className="max-w-lg">{panel}</Modal>}
    </div>
  );
}

export default function ScenarioCanvas(props: Props) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>;
}
