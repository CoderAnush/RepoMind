import { useEffect, useState } from 'react';
import { checkBackendHealth, resolveApiBase, getActiveApiBase } from '../services/api';

export type BackendHealth = 'checking' | 'ready' | 'unavailable';

export function useBackendHealth() {
  const [health, setHealth] = useState<BackendHealth>('checking');
  const [apiBase, setApiBase] = useState<string>('');

  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        const base = await resolveApiBase();
        if (cancelled) return;
        setApiBase(base);
        const ok = await checkBackendHealth();
        if (!cancelled) setHealth(ok ? 'ready' : 'unavailable');
      } catch {
        if (!cancelled) {
          setApiBase(getActiveApiBase());
          setHealth('unavailable');
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, []);

  return { health, apiBase };
}
