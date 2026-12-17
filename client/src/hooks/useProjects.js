import { useCallback, useEffect, useRef, useState } from 'react';
import { projectsApi } from '../api/projects';

export function useProjects({ autoRefresh = false, intervalMs = 5000 } = {}) {
  const [projects, setProjects] = useState([]);
  const [counts, setCounts] = useState({
    running: 0,
    validating: 0,
    recovering: 0,
    completed: 0,
    failed: 0,
    validation_failed: 0,
  });
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [filters, setFilters] = useState({ search: '', status: '', stack: '' });
  const timerRef = useRef(null);

  const sequence = useRef(0);
  const load = useCallback(async (filter) => {
    const id = ++sequence.current;
    try {
      setError(null);
      const data = await projectsApi.list(filter || filters);
      if (id !== sequence.current) return;
      if (!Array.isArray(data?.projects) || !data.counts) throw new Error('Invalid project list. Please retry.');
      setProjects(data.projects);
      setCounts(data.counts);
      setTotal(data.total);
    } catch (err) {
      if (id === sequence.current) setError(err.message);
    } finally {
      if (id === sequence.current) setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    timerRef.current = setInterval(() => load(), intervalMs);
    return () => clearInterval(timerRef.current);
  }, [autoRefresh, intervalMs, load]);

  const refresh = useCallback(() => load(), [load]);

  return { projects, counts, total, loading, error, filters, setFilters, refresh };
}
