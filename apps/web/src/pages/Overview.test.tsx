import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as incidentApi from '../services/incidents';
import type {
  Correlation,
  CorrelationRun,
  DependencyList,
  Evidence,
  Incident,
  InvestigationSummary,
  TimelineEntry,
} from '../types/incidents';
import { Overview } from './Overview';

vi.mock('../services/health', () => ({ getServiceHealth: vi.fn().mockResolvedValue([]) }));
vi.mock('../services/incidents', () => ({
  createIncident: vi.fn(),
  getCorrelations: vi.fn(),
  getCorrelationRun: vi.fn(),
  getEvidenceGraph: vi.fn(),
  getDependencies: vi.fn(),
  getEvidence: vi.fn(),
  getTimeline: vi.fn(),
  generateInvestigationSummary: vi.fn(),
  listIncidents: vi.fn(),
  startCorrelation: vi.fn(),
}));

const now = new Date().toISOString();
const incident: Incident = {
  id: 'incident-1',
  title: 'Checkout latency investigation',
  description: null,
  environment: 'development',
  service_name: null,
  starts_at: new Date(Date.now() - 60_000).toISOString(),
  ends_at: now,
  created_at: now,
};
const evidence: Evidence = {
  id: 'evidence-1',
  event_id: 'event-1',
  event_type: 'metric_anomaly',
  source: 'prometheus',
  timestamp: now,
  ingested_at: now,
  service_name: 'simulator-payment',
  environment: 'development',
  severity: 'WARNING',
  trace_id: null,
  span_id: null,
  parent_span_id: null,
  classification: 'calculated',
  message: 'Payment latency rose above its baseline.',
  resource_attributes: {},
  attributes: { 'metric.name': 'latency_p95' },
  source_reference: { backend: 'prometheus' },
};
const run: CorrelationRun = {
  id: 'run-1',
  incident_id: incident.id,
  status: 'completed',
  created_at: now,
  started_at: now,
  finished_at: now,
  connector_errors: {},
  graph_metadata: {
    total_candidates: 1,
    unique_candidates: 1,
    deduplicated_candidates: 0,
    threshold_removed: 0,
    capacity_removed: 0,
    retained_relationships: 1,
    max_relationships: 1500,
    max_relationships_per_source: 20,
    max_relationships_per_type: 500,
    minimum_score: 0.35,
    selection_strategy: 'diverse_weighted_top_k',
    candidate_generation_truncated: false,
    truncated: false,
  },
  evidence_count: 1,
  relationship_count: 1,
  anomaly_count: 1,
};
const timelineEntry: TimelineEntry = {
  occurred_at: now,
  classification: 'calculated',
  evidence_type: 'metric_anomaly',
  summary: 'Payment latency anomaly detected',
  evidence,
};
const correlation: Correlation = {
  id: 'relationship-1',
  relationship_key: 'stable-relationship-key',
  source_evidence_id: evidence.id,
  target_evidence_id: evidence.id,
  relationship_type: 'temporal_relation',
  method: 'event_time_window',
  strength: 0.8,
  score_interpretation: 'evidence relevance, not probability of causation',
  component_scores: { temporal: 0.8 },
  explanation: 'The observations occurred within the configured time window.',
  window_start: now,
  window_end: now,
};
const graph = {
  incident_id: incident.id,
  run_id: run.id,
  items: [{
    ...correlation,
    source_evidence: {
      id: evidence.id,
      event_id: evidence.event_id,
      event_type: evidence.event_type,
      source: evidence.source,
      service_name: evidence.service_name,
      timestamp: evidence.timestamp,
      classification: evidence.classification,
      severity: evidence.severity,
      message: evidence.message,
      trace_id: evidence.trace_id,
      span_id: evidence.span_id,
      attributes: evidence.attributes,
      source_reference: evidence.source_reference,
    },
    target_evidence: {
      id: 'span-1',
      event_id: 'span-event-1',
      event_type: 'trace_span',
      source: 'tempo',
      service_name: 'simulator-payment',
      timestamp: now,
      classification: 'observed',
      severity: null,
      message: 'Slow payment operation',
      trace_id: 'trace-1',
      span_id: 'span-1',
      attributes: { duration_ms: 1600 },
      source_reference: { backend: 'tempo', trace_id: 'trace-1' },
    },
  }],
  metadata: run.graph_metadata,
  total: 1,
  limit: 50,
  offset: 0,
};
const dependencies: DependencyList = {
  start: incident.starts_at,
  end: incident.ends_at,
  edges: [{
    source_service: 'simulator-checkout',
    target_service: 'simulator-payment',
    request_count: 1,
    failed_request_count: 0,
    mean_duration_ms: 1_600,
    last_seen_at: now,
    evidence_ids: ['span-1'],
  }],
  warnings: [],
  cached: false,
};
const investigationSummary: InvestigationSummary = {
  run_id: run.id,
  model: 'gpt-4o-mini',
  summary: 'Payment latency rose above its measured baseline.',
  evidence_ids: [evidence.id],
  findings: [{
    claim: 'Payment latency exceeded its baseline.',
    support_level: 'high',
    evidence_ids: [evidence.id],
  }],
  unknowns: ['Was there a deployment before the latency increase?'],
  citations: [{
    id: evidence.id,
    occurred_at: now,
    event_type: evidence.event_type,
    source: evidence.source,
    service_name: evidence.service_name,
    message: evidence.message,
    summary: timelineEntry.summary,
  }],
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe('Overview', () => {
  it('renders Spur branding and future navigation', () => {
    vi.mocked(incidentApi.listIncidents).mockResolvedValue({ items: [], limit: 25, offset: 0 });
    render(<Overview />);
    expect(screen.getByRole('link', { name: 'Spur home' })).toBeInTheDocument();
    expect(screen.getByText('Investigations')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Service health' })).toBeInTheDocument();
  });

  it('shows timeline, anomaly, dependency, and relationship data from the API', async () => {
    vi.mocked(incidentApi.listIncidents).mockResolvedValue({ items: [incident], limit: 25, offset: 0 });
    vi.mocked(incidentApi.startCorrelation).mockResolvedValue(run);
    vi.mocked(incidentApi.getEvidence).mockResolvedValue([evidence]);
    vi.mocked(incidentApi.getTimeline).mockResolvedValue([timelineEntry]);
    vi.mocked(incidentApi.getEvidenceGraph).mockResolvedValue(graph);
    vi.mocked(incidentApi.getDependencies).mockResolvedValue(dependencies);

    render(<Overview />);
    await screen.findByText(incident.title);
    fireEvent.click(screen.getByRole('button', { name: 'Run correlation' }));

    expect(await screen.findByText('Payment latency anomaly detected')).toBeInTheDocument();
    expect(screen.getAllByText('Payment latency rose above its baseline.')).toHaveLength(2);
    expect(screen.getByText('simulator-checkout')).toBeInTheDocument();
    expect(screen.getByText(/observations occurred within the configured time window/)).toBeInTheDocument();
    expect(screen.getByText('Evidence graph')).toBeInTheDocument();
    expect(screen.getByText('Inspect evidence references')).toBeInTheDocument();
    expect(screen.getAllByText('calculated').length).toBeGreaterThan(0);
    expect(incidentApi.startCorrelation).toHaveBeenCalledWith(incident.id);

    vi.mocked(incidentApi.generateInvestigationSummary).mockResolvedValue(investigationSummary);
    fireEvent.click(screen.getByRole('button', { name: 'Generate AI summary' }));
    expect(await screen.findByText(investigationSummary.summary)).toBeInTheDocument();
    expect(screen.getByText(investigationSummary.findings[0].claim)).toBeInTheDocument();
    expect(incidentApi.generateInvestigationSummary).toHaveBeenCalledWith(incident.id, run.id);
  });
});
