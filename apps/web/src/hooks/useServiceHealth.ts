import { useEffect, useState } from 'react';
import { getServiceHealth } from '../services/health';
import type { ServiceHealth } from '../types/health';

export function useServiceHealth(refreshInterval = 15_000) {
  const [services, setServices] = useState<ServiceHealth[]>([]);
  const [updatedAt, setUpdatedAt] = useState<string>();

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      const result = await getServiceHealth();
      if (active) {
        setServices(result);
        setUpdatedAt(new Date().toLocaleTimeString());
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), refreshInterval);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [refreshInterval]);

  const refresh = async () => {
    const result = await getServiceHealth();
    setServices(result);
    setUpdatedAt(new Date().toLocaleTimeString());
  };

  return { services, updatedAt, refresh };
}
