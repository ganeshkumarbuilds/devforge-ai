import { useEffect, useRef, useCallback } from 'react';

export function usePolling(fn, intervalMs, { immediate = true, enabled = true } = {}) {
  const latest = useRef(fn);
  latest.current = fn;
  const pending = useRef(false);
  const run = useCallback(async () => {
    if (!enabled || pending.current || document.hidden) return;
    pending.current = true;
    try {
      await latest.current();
    } finally {
      pending.current = false;
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    if (immediate) run();
    const id = setInterval(run, intervalMs);
    document.addEventListener('visibilitychange', run);
    return () => {
      clearInterval(id);
      document.removeEventListener('visibilitychange', run);
    };
  }, [immediate, intervalMs, enabled, run]);

  return { refresh: run };
}
