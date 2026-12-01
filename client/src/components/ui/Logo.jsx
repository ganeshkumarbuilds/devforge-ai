import { Layers3 } from 'lucide-react';
import { cn } from '../../lib/utils';

export default function Logo({ size = 'md', className }) {
  const sizes = { sm: 'text-lg', md: 'text-xl', lg: 'text-2xl' };
  return (
    <span className={cn('inline-flex items-center gap-2 font-bold tracking-tight text-ink', sizes[size], className)}>
      <Layers3 aria-hidden="true" size={size === 'lg' ? 28 : 24} />
      DevForge
    </span>
  );
}
