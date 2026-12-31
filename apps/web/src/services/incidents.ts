import type {
  Correlation,
  CorrelationRun,
  DependencyList,
  EvidenceGraph,
  Evidence,
  Incident,
  IncidentList,
  InvestigationSummary,
  TimelineEntry,
} from '../types/incidents';

const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${apiUrl}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
    signal: init?.signal ?? AbortSignal.timeout(10_000),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function listIncidents(): Promise<IncidentList> {
  return request('/api/v1/incidents?limit=25');
}

export function createIncident(payload: {
  title: string;
  environment: string;
  service_name: string | null;
  starts_at: string;
  ends_at: string;
}): Promise<Incident> {
  return request('/api/v1/incidents', { method: 'POST', body: JSON.stringify(payload) });
}

export function startCorrelation(incidentId: string): Promise<CorrelationRun> {
  return request(`/api/v1/incidents/${incidentId}/correlate`, { method: 'POST' });
}

export function generateInvestigationSummary(
  incidentId: string,
  runId: string,
): Promise<InvestigationSummary> {
  return request(`/api/v1/incidents/${incidentId}/investigation-summary`, {
    method: 'POST',
    body: JSON.stringify({ run_id: runId }),
    signal: AbortSignal.timeout(45_000),
  });
}

export function getCorrelationRun(incidentId: string, runId: string): Promise<CorrelationRun> {
  return request(`/api/v1/incidents/${incidentId}/runs/${runId}`);
}

export function getEvidence(incidentId: string): Promise<Evidence[]> {
  return request(`/api/v1/incidents/${incidentId}/evidence?limit=500`);
}

export function getTimeline(incidentId: string, runId: string): Promise<TimelineEntry[]> {
  return request(`/api/v1/incidents/${incidentId}/timeline?run_id=${encodeURIComponent(runId)}`);
}

export function getCorrelations(incidentId: string, runId: string): Promise<Correlation[]> {
  return request(`/api/v1/incidents/${incidentId}/correlations?run_id=${encodeURIComponent(runId)}&limit=500`);
}

export function getEvidenceGraph(
  incidentId: string,
  runId: string,
  options: {
    limit?: number;
    offset?: number;
    relationshipType?: string;
    serviceName?: string;
    minScore?: number;
  } = {},
): Promise<EvidenceGraph> {
  const params = new URLSearchParams({
    run_id: runId,
    limit: String(options.limit ?? 50),
    offset: String(options.offset ?? 0),
  });
  if (options.relationshipType) params.set('relationship_type', options.relationshipType);
  if (options.serviceName) params.set('service_name', options.serviceName);
  if (options.minScore !== undefined && options.minScore > 0) {
    params.set('min_score', String(options.minScore));
  }
  return request(`/api/v1/incidents/${incidentId}/graph?${params.toString()}`);
}

export function getDependencies(
  startsAt: string,
  endsAt: string,
  serviceName: string | null,
): Promise<DependencyList> {
  const params = new URLSearchParams({ start: startsAt, end: endsAt, refresh: 'true' });
  if (serviceName) params.append('service_names', serviceName);
  return request(`/api/v1/services/dependencies?${params.toString()}`);
}
