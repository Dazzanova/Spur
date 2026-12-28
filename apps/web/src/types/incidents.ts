export interface Incident {
  id: string;
  title: string;
  description: string | null;
  environment: string;
  service_name: string | null;
  starts_at: string;
  ends_at: string;
  created_at: string;
}

export interface IncidentList {
  items: Incident[];
  limit: number;
  offset: number;
}

export interface CorrelationRun {
  id: string;
  incident_id: string;
  status: 'queued' | 'running' | 'completed' | 'partial' | 'failed' | string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  connector_errors: Record<string, string[]>;
  graph_metadata: GraphMetadata;
  evidence_count: number;
  relationship_count: number;
  anomaly_count: number;
}

export interface Evidence {
  id: string;
  event_id: string;
  event_type: string;
  source: string;
  timestamp: string;
  ingested_at: string;
  service_name: string | null;
  environment: string | null;
  severity: string | null;
  trace_id: string | null;
  span_id: string | null;
  parent_span_id: string | null;
  classification: 'observed' | 'calculated' | string;
  message: string | null;
  resource_attributes: Record<string, unknown>;
  attributes: Record<string, unknown>;
  source_reference: Record<string, unknown>;
}

export interface Correlation {
  id: string;
  relationship_key: string;
  source_evidence_id: string;
  target_evidence_id: string;
  relationship_type: string;
  method: string;
  strength: number;
  score_interpretation: string;
  component_scores: Record<string, number>;
  explanation: string;
  window_start: string | null;
  window_end: string | null;
}

export interface EvidenceNodeReference {
  id: string;
  event_id: string;
  event_type: string;
  source: string;
  service_name: string | null;
  timestamp: string;
  classification: string;
  severity: string | null;
  message: string | null;
  trace_id: string | null;
  span_id: string | null;
  attributes: Record<string, unknown>;
  source_reference: Record<string, unknown>;
}

export interface GraphRelationship extends Correlation {
  source_evidence: EvidenceNodeReference;
  target_evidence: EvidenceNodeReference;
}

export interface RelationshipTypeStats {
  candidates: number;
  unique_candidates: number;
  retained: number;
}

export interface MetricDiagnostic {
  metric_name: string;
  service_name: string | null;
  status: string;
  baseline_sample_count: number;
  current_sample_count: number;
  labels: Record<string, string>;
  severity: string | null;
  source_reference: Record<string, unknown>;
}

export interface GraphMetadata {
  total_candidates: number;
  unique_candidates: number;
  deduplicated_candidates: number;
  threshold_removed: number;
  capacity_removed: number;
  retained_relationships: number;
  max_relationships: number;
  max_relationships_per_source: number;
  max_relationships_per_type: number;
  minimum_score: number;
  selection_strategy: string;
  candidate_generation_truncated: boolean;
  truncated: boolean;
  ranking_latency_ms?: number;
  relationships_by_type?: Record<string, RelationshipTypeStats>;
  metric_diagnostics?: {
    connector_status: string;
    items: MetricDiagnostic[];
    interpretation: string;
  };
  scoring?: {
    formula: string;
    weights: Record<string, number>;
    interpretation: string;
    minimum_score: number;
  };
}

export interface EvidenceGraph {
  incident_id: string;
  run_id: string | null;
  items: GraphRelationship[];
  metadata: GraphMetadata;
  total: number;
  limit: number;
  offset: number;
}

export interface TimelineEntry {
  occurred_at: string;
  classification: 'observed' | 'calculated' | string;
  evidence_type: string;
  summary: string;
  evidence: Evidence;
}

export interface InvestigationFinding {
  claim: string;
  support_level: 'low' | 'moderate' | 'high';
  evidence_ids: string[];
}

export interface InvestigationCitation {
  id: string;
  occurred_at: string;
  event_type: string;
  source: string;
  service_name: string | null;
  message: string | null;
  summary: string;
}

export interface InvestigationSummary {
  run_id: string;
  model: string;
  summary: string;
  evidence_ids: string[];
  findings: InvestigationFinding[];
  unknowns: string[];
  citations: InvestigationCitation[];
}

export interface DependencyEdge {
  source_service: string;
  target_service: string;
  request_count: number;
  failed_request_count: number;
  mean_duration_ms: number | null;
  last_seen_at: string;
  evidence_ids: string[];
}

export interface DependencyList {
  start: string;
  end: string;
  edges: DependencyEdge[];
  warnings: string[];
  cached: boolean;
}
