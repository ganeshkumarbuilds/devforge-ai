import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Network,
  RefreshCw,
  FileCode2,
  Database,
  Globe,
  Layers,
  ArrowUpRight,
  GitBranch,
  FlaskConical,
} from 'lucide-react';
import { projectsApi } from '../../api/projects';
import { useToast } from '../../context/ToastContext';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import Card from '../ui/Card';
import { FullPageLoader } from '../ui/Spinner';

const LAYER_META = {
  frontend: { label: 'Frontend UI', color: '#2563eb', bg: 'bg-sky-500/10 text-sky-800 border-sky-500/25' },
  backend: { label: 'Backend API', color: '#16a34a', bg: 'bg-emerald-500/10 text-emerald-800 border-emerald-500/25' },
  database: { label: 'Database', color: '#d97706', bg: 'bg-amber-500/10 text-amber-800 border-amber-500/25' },
  tests: { label: 'Tests', color: '#9333ea', bg: 'bg-purple-500/10 text-purple-800 border-purple-500/25' },
  devops: { label: 'DevOps', color: '#dc2626', bg: 'bg-rose-500/10 text-rose-800 border-rose-500/25' },
  docs: { label: 'Docs', color: '#475569', bg: 'bg-slate-500/10 text-slate-800 border-slate-500/25' },
  config: { label: 'Config', color: '#0d9488', bg: 'bg-teal-500/10 text-teal-800 border-teal-500/25' },
};

const METHOD_TONE = {
  GET: 'green',
  POST: 'blue',
  PUT: 'amber',
  PATCH: 'amber',
  DELETE: 'red',
};

export default function ArchitectureGraph({ projectId, onOpenFile }) {
  const toast = useToast();
  const [memory, setMemory] = useState('');
  const [saving, setSaving] = useState(false);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedNodeId, setSelectedNodeId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await projectsApi.architecture(projectId);
      setData(res);
      setMemory(res.memory || '');
    } catch (err) {
      toast.error('Failed to analyze architecture', err.message);
    } finally {
      setLoading(false);
    }
  }, [projectId, toast]);

  useEffect(() => {
    load();
  }, [load]);

  const layout = useMemo(() => {
    if (!data?.nodes?.length) return null;
    const layers = Object.keys(LAYER_META).filter((layer) =>
      data.nodes.some((n) => n.layer === layer)
    );
    const colWidth = 230;
    const nodeWidth = 186;
    const nodeHeight = 52;
    const padX = 28;
    const padY = 52;
    const rowGap = 16;

    const positions = {};
    let maxRows = 1;

    layers.forEach((layer, colIdx) => {
      const items = data.nodes.filter((n) => n.layer === layer).slice(0, 18);
      maxRows = Math.max(maxRows, items.length);
      items.forEach((node, rowIdx) => {
        positions[node.id] = {
          ...node,
          x: padX + colIdx * colWidth,
          y: padY + rowIdx * (nodeHeight + rowGap),
          w: nodeWidth,
          h: nodeHeight,
        };
      });
    });

    const width = Math.max(640, padX * 2 + layers.length * colWidth - (colWidth - nodeWidth));
    const height = Math.max(260, padY + maxRows * (nodeHeight + rowGap) + 24);
    const visibleEdges = (data.edges || []).filter(
      (e) => positions[e.source] && positions[e.target]
    );

    return { layers, positions, width, height, colWidth, nodeWidth, visibleEdges };
  }, [data]);

  const connectedSet = useMemo(() => {
    if (!selectedNodeId || !data?.edges) return null;
    const related = new Set([selectedNodeId]);
    for (const e of data.edges) {
      if (e.source === selectedNodeId) related.add(e.target);
      if (e.target === selectedNodeId) related.add(e.source);
    }
    return related;
  }, [selectedNodeId, data]);

  const selectedNode = useMemo(
    () => (data?.nodes || []).find((n) => n.id === selectedNodeId) || null,
    [data, selectedNodeId]
  );

  if (loading) return <FullPageLoader label="Analyzing codebase architecture…" />;

  if (!data || data.nodes.length === 0) {
    return (
      <Card className="flex flex-col items-center gap-3 p-12 text-center">
        <Network className="h-9 w-9 text-muted" />
        <p className="font-semibold text-ink">No architecture graph available yet</p>
        <p className="max-w-sm text-xs text-muted">
          Generate or add project files to visualize layers, imports, API routes, and data models.
        </p>
      </Card>
    );
  }

  const summary = data.summary || {};
  const impacted = new Set([selectedNodeId]);
  if (selectedNodeId) {
    for (const path of impacted) {
      for (const edge of data.edges) {
        if (edge.target === path) impacted.add(edge.source);
      }
    }
  }
  impacted.delete(selectedNodeId);

  async function saveDecisions() {
    setSaving(true);
    try {
      const saved = await projectsApi.saveMemory(projectId, memory, data.memory);
      setData(previous => ({ ...previous, memory: saved.memory }));
      toast.success('Project decisions saved');
    } catch (error) {
      toast.error('Save failed', error.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <section className="card-surface space-y-3 p-5">
        <label htmlFor="decisions" className="font-semibold text-ink">Project decisions</label>
        <textarea id="decisions" rows={3} maxLength={4000} className="w-full rounded-lg border border-line bg-canvas p-3 text-sm"
          placeholder="Record API conventions, design choices and constraints for future AI edits."
          value={memory} onChange={event => setMemory(event.target.value)} />
        <Button size="sm" loading={saving} disabled={memory === data.memory} onClick={saveDecisions}>Save decisions</Button>
      </section>
      {selectedNode && <section className="card-surface space-y-2 p-5">
        <h3 className="font-semibold">Change impact for {selectedNode.path}</h3>
        <p className="text-sm text-muted">{impacted.size} direct or indirect importers detected</p>
        {[...impacted].map(path => <button key={path} className="mr-3 text-sm underline" onClick={() => onOpenFile(path)}>{path}</button>)}
      </section>}
      {data.relationships?.length > 0 && <section className="card-surface space-y-3 p-5">
        <h3 className="font-semibold">Database relationships</h3>
        {data.relationships.map((edge, index) => <div key={index} className="flex items-center gap-3 text-sm">
          <Badge tone="accent">{edge.from}</Badge><span>references &rarr;</span><Badge tone="amber">{edge.to}</Badge>
        </div>)}
      </section>}
      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {[
          { label: 'Source files', value: summary.totalFiles ?? 0, icon: FileCode2 },
          { label: 'Total LOC', value: (summary.totalLines ?? 0).toLocaleString(), icon: Layers },
          { label: 'Module links', value: summary.edgeCount ?? 0, icon: GitBranch },
          { label: 'API endpoints', value: summary.endpointCount ?? 0, icon: Globe },
          { label: 'Data models', value: summary.modelCount ?? 0, icon: Database },
          { label: 'Test files', value: summary.testFiles ?? 0, icon: FlaskConical },
        ].map(({ label, value, icon: Icon }) => (
          <Card key={label} className="p-3.5">
            <div className="flex items-center justify-between text-muted">
              <span className="text-[11px] font-semibold uppercase tracking-wider">{label}</span>
              <Icon className="h-3.5 w-3.5 text-accent-soft" />
            </div>
            <p className="mt-1.5 text-xl font-extrabold text-ink">{value}</p>
          </Card>
        ))}
      </div>

      {/* Interactive SVG Graph */}
      <Card className="overflow-hidden p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/60 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <Network className="h-4 w-4 text-accent-soft" />
            <div>
              <h2 className="text-sm font-bold text-ink">Interactive Dependency &amp; Layer Map</h2>
              <p className="text-[11px] text-muted">
                Click any module to trace its imports and dependents, or jump straight to its source.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {selectedNode && (
              <>
                <Badge tone="accent">{selectedNode.path}</Badge>
                {onOpenFile && (
                  <Button size="sm" variant="secondary" onClick={() => onOpenFile(selectedNode.path)}>
                    Open file <ArrowUpRight className="h-3.5 w-3.5" />
                  </Button>
                )}
              </>
            )}
            <Button size="sm" variant="ghost" onClick={load} aria-label="Refresh architecture">
              <RefreshCw className="h-4 w-4" />
            </Button>
          </div>
        </div>

        {layout && (
          <div className="overflow-x-auto bg-canvas/70 p-4">
            <svg
              width={layout.width}
              height={layout.height}
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              className="select-none"
              role="img"
              aria-label="Project architecture dependency graph"
            >
              {/* Layer column headers */}
              {layout.layers.map((layer, idx) => {
                const x = 28 + idx * layout.colWidth;
                const meta = LAYER_META[layer] || LAYER_META.config;
                return (
                  <g key={layer}>
                    <rect
                      x={x}
                      y={12}
                      width={layout.nodeWidth}
                      height={26}
                      rx={8}
                      fill="#ffffff"
                      stroke="#ccd4cb"
                    />
                    <circle cx={x + 14} cy={25} r={4} fill={meta.color} />
                    <text
                      x={x + 25}
                      y={29}
                      fontSize="11"
                      fontWeight="700"
                      fill="#19251f"
                    >
                      {meta.label} ({summary.layerCounts?.[layer] ?? 0})
                    </text>
                  </g>
                );
              })}

              {/* Dependency edges */}
              {layout.visibleEdges.map((edge, idx) => {
                const a = layout.positions[edge.source];
                const b = layout.positions[edge.target];
                const x1 = a.x + a.w;
                const y1 = a.y + a.h / 2;
                const x2 = b.x;
                const y2 = b.y + b.h / 2;
                const sameCol = a.x === b.x;
                const d = sameCol
                  ? `M ${a.x + a.w} ${y1} C ${a.x + a.w + 36} ${y1}, ${b.x + b.w + 36} ${y2}, ${b.x + b.w} ${y2}`
                  : `M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`;
                const active =
                  !selectedNodeId ||
                  edge.source === selectedNodeId ||
                  edge.target === selectedNodeId;

                return (
                  <path
                    key={`${edge.source}-${edge.target}-${idx}`}
                    d={d}
                    fill="none"
                    stroke={active && selectedNodeId ? '#214e39' : '#94a3b8'}
                    strokeWidth={active && selectedNodeId ? 2 : 1.2}
                    strokeOpacity={active ? (selectedNodeId ? 0.9 : 0.45) : 0.12}
                  />
                );
              })}

              {/* File nodes */}
              {Object.values(layout.positions).map((node) => {
                const meta = LAYER_META[node.layer] || LAYER_META.config;
                const isSelected = node.id === selectedNodeId;
                const dimmed = connectedSet && !connectedSet.has(node.id);
                const shortPath =
                  node.path.length > 26 ? '…' + node.path.slice(-24) : node.path;

                return (
                  <g
                    key={node.id}
                    onClick={() => setSelectedNodeId((prev) => (prev === node.id ? null : node.id))}
                    style={{ cursor: 'pointer', opacity: dimmed ? 0.28 : 1 }}
                  >
                    <rect
                      x={node.x}
                      y={node.y}
                      width={node.w}
                      height={node.h}
                      rx={10}
                      fill={isSelected ? '#edf5ef' : '#ffffff'}
                      stroke={isSelected ? '#214e39' : '#ccd4cb'}
                      strokeWidth={isSelected ? 2 : 1}
                    />
                    <rect
                      x={node.x}
                      y={node.y}
                      width={5}
                      height={node.h}
                      rx={3}
                      fill={meta.color}
                    />
                    <text
                      x={node.x + 14}
                      y={node.y + 21}
                      fontSize="11.5"
                      fontWeight="700"
                      fill="#19251f"
                    >
                      {node.name.slice(0, 22)}
                    </text>
                    <text
                      x={node.x + 14}
                      y={node.y + 37}
                      fontSize="9.5"
                      fill="#506356"
                    >
                      {shortPath} · {node.lines}L
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        )}
      </Card>

      {/* Endpoints & Data Models */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
              <Globe className="h-4 w-4 text-accent-soft" />
              Detected API Endpoints
            </h3>
            <Badge tone="blue">{data.endpoints?.length ?? 0}</Badge>
          </div>
          {!data.endpoints?.length ? (
            <p className="text-xs text-muted">No REST route decorators detected statically.</p>
          ) : (
            <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {data.endpoints.map((ep, i) => (
                <div
                  key={`${ep.method}-${ep.path}-${i}`}
                  className="flex items-center justify-between gap-2 rounded-xl border border-line bg-inset/50 px-3 py-2"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <Badge tone={METHOD_TONE[ep.method] || 'slate'}>{ep.method}</Badge>
                    <code className="truncate font-mono text-xs text-ink">{ep.path}</code>
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenFile?.(ep.file)}
                    className="shrink-0 truncate font-mono text-[11px] text-muted hover:text-accent"
                  >
                    {ep.file}
                  </button>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
              <Database className="h-4 w-4 text-accent-soft" />
              Detected Data Models &amp; Tables
            </h3>
            <Badge tone="amber">{data.models?.length ?? 0}</Badge>
          </div>
          {!data.models?.length ? (
            <p className="text-xs text-muted">No SQL tables, Prisma models, or Python schema classes detected.</p>
          ) : (
            <div className="max-h-72 space-y-2.5 overflow-y-auto pr-1">
              {data.models.map((m, i) => (
                <div key={`${m.name}-${i}`} className="rounded-xl border border-line bg-inset/50 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-ink">{m.name}</span>
                      <Badge tone="violet">{m.kind}</Badge>
                    </div>
                    <button
                      type="button"
                      onClick={() => onOpenFile?.(m.file)}
                      className="truncate font-mono text-[11px] text-muted hover:text-accent"
                    >
                      {m.file}
                    </button>
                  </div>
                  {m.fields?.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {m.fields.map((field) => (
                        <span
                          key={field}
                          className="rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-[10px] text-muted"
                        >
                          {field}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
