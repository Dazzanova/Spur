import type { ServiceHealth } from '../types/health';

const configuredServices = [
  { name: 'Spur API', description: 'Incident investigation backend', url: import.meta.env.VITE_API_URL ?? 'http://localhost:8000' },
  { name: 'API Gateway', description: 'Simulator entry point', url: 'http://localhost:8080' },
  { name: 'Checkout', description: 'Order orchestration', url: 'http://localhost:8081' },
  { name: 'Payment', description: 'Payment authorization', url: 'http://localhost:8082' },
  { name: 'Inventory', description: 'Stock reservation', url: 'http://localhost:8083' },
];

export async function getServiceHealth(): Promise<ServiceHealth[]> {
  return Promise.all(configuredServices.map(async (service) => {
    try {
      const response = await fetch(`${service.url}/health/live`, { signal: AbortSignal.timeout(2500) });
      return { ...service, state: response.ok ? 'healthy' : 'unavailable' };
    } catch {
      return { ...service, state: 'unavailable' };
    }
  }));
}
