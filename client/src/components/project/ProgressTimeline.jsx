import { motion, useReducedMotion } from 'framer-motion';
import { CheckCircle2, XCircle, Loader2, Bot } from 'lucide-react';
import { AGENTS, agentMeta } from '../../lib/agents';
import { cn } from '../../lib/utils';

export default function ProgressTimeline({ agents, roles = [] }) {
  const reducedMotion = useReducedMotion();
  const byRole = new Map((agents || []).map(agent => [agent.role, agent]));
  const stages = AGENTS.filter(meta => byRole.has(meta.role) || roles.includes(meta.role)).map(meta => byRole.get(meta.role) || {
    ...meta, id: meta.role, status: 'pending', progress: 0,
  });
  const progress = stages.reduce((sum, stage) => sum + (stage.progress || 0), 0) / Math.max(stages.length, 1);
  const done = stages.filter((a) => a.status === 'completed').length;
  const failed = stages.filter((a) => a.status === 'failed').length;

  return (
    <div className="card-surface p-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-sm font-bold text-ink">Pipeline progress</h3>
        <span className="text-xs text-muted">
          {done} completed{failed > 0 ? ` · ${failed} failed` : ''} · {stages.length} total
        </span>
      </div>

      <div className="mb-6 h-2 w-full overflow-hidden rounded-full bg-track">
        <motion.div
          className="h-full rounded-full bg-emerald-400"
          animate={{ width: `${Math.round(progress)}%` }}
          transition={{ duration: reducedMotion ? 0 : 0.5 }}
        />
      </div>

      <ol className="relative space-y-4 before:absolute before:bottom-2 before:left-[15px] before:top-2 before:w-px before:bg-track">
        {stages.map((agent) => {
          const meta = agentMeta(agent.role);
          const Icon = Bot;
          return (
            <li key={agent.id} className="relative flex gap-4">
              <div
                className={cn(
                  'z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2',
                  agent.status === 'completed' && 'border-emerald-400/40 bg-emerald-500/15 text-emerald-800',
                  agent.status === 'failed' && 'border-rose-400/40 bg-rose-500/15 text-rose-800',
                  agent.status === 'running' && 'border-accent/50 bg-accent/15 text-accent-soft',
                  agent.status === 'queued' && 'border-amber-400/40 bg-amber-500/15 text-amber-800',
                  agent.status === 'pending' && 'border-line bg-inset text-muted'
                )}
              >
                {agent.status === 'completed' ? (
                  <CheckCircle2 className="h-4 w-4" />
                ) : agent.status === 'failed' ? (
                  <XCircle className="h-4 w-4" />
                ) : agent.status === 'running' || agent.status === 'queued' ? (
                  <Loader2 className="h-4 w-4 motion-safe:animate-spin" />
                ) : (
                  <Icon className="h-4 w-4" style={{ color: meta.color }} />
                )}
              </div>
              <div className="min-w-0 flex-1 pb-1">
                <div className="flex items-center justify-between gap-2">
                  <p className="truncate text-sm font-semibold text-ink">{agent.displayName}</p>
                  <span
                    className={cn(
                      'shrink-0 text-[11px] font-semibold capitalize',
                      agent.status === 'completed' && 'text-emerald-800',
                      agent.status === 'failed' && 'text-rose-800',
                      agent.status === 'running' && 'text-accent-soft',
                      agent.status === 'queued' && 'text-amber-800',
                      agent.status === 'pending' && 'text-muted'
                    )}
                  >
                    {agent.status === 'pending' ? 'Waiting' : agent.status === 'queued' ? 'Waiting for OpenRouter' : agent.status}
                  </span>
                </div>
                <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-track">
                  <motion.div
                    className="h-full rounded-full"
                    style={{
                      backgroundColor:
                        agent.status === 'failed' ? '#fb7185' : agent.status === 'queued' ? '#fbbf24' : agent.status === 'completed' ? '#34d399' : meta.color,
                    }}
                    animate={{ width: `${agent.progress ?? 0}%` }}
                    transition={{ duration: reducedMotion ? 0 : 0.4 }}
                  />
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
