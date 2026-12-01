import { cn } from '../../lib/utils';

const tones = {
  slate: 'bg-slate-500/10 text-muted border-slate-500/20',
  green: 'bg-emerald-500/10 text-emerald-800 border-emerald-500/25',
  red: 'bg-rose-500/10 text-rose-800 border-rose-500/25',
  amber: 'bg-amber-500/10 text-amber-800 border-amber-500/25',
  blue: 'bg-sky-500/10 text-sky-800 border-sky-500/25',
  violet: 'bg-accent/10 text-accent border-accent/25',
  accent: 'bg-accent/10 text-accent border-accent/25',
};

const dots = {
  slate: 'bg-slate-400',
  green: 'bg-emerald-400',
  red: 'bg-rose-400',
  amber: 'bg-amber-400',
  blue: 'bg-sky-400',
  violet: 'bg-accent',
  accent: 'bg-accent',
};

export default function Badge({ tone = 'slate', children, dot = false, pulse = false, className }) {
  return (
    <span className={cn('chip border', tones[tone], className)}>
      {dot && <span className={cn('h-1.5 w-1.5 rounded-full', dots[tone], pulse && 'animate-pulse')} />}
      {children}
    </span>
  );
}
