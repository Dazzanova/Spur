export type HealthState = 'checking' | 'healthy' | 'unavailable';

export interface ServiceHealth {
  name: string;
  description: string;
  url: string;
  state: HealthState;
}
