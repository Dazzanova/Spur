import { useEffect, useState, type FormEvent } from 'react';
import {
  createIncident,
  getCorrelationRun,
  getEvidenceGraph,
  getDependencies,
  getEvidence,
  getTimeline,
  generateInvestigationSummary,
  listIncidents,
  startCorrelation,
} from '../services/incidents';
import type {
  CorrelationRun,
  EvidenceGraph,
  DependencyEdge,
  Evidence,
  Incident,
  InvestigationSummary,
  TimelineEntry,
} from '../types/incidents';
import './IncidentInvestigation.css';

const serviceOptions = [
  ['simulator-gateway', 'API Gateway'],
  ['simulator-checkout', 'Checkout Service'],
  ['simulator-payment', 'Payment Service'],
  ['simulator-inventory', 'Inventory Service'],
  ['spur-api', 'Spur API'],
] as const;

function toLocalInput(date: Date): string {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function formatTimestamp(timestamp: string): string {
  return new Date(timestamp).toLocaleString();
}

function citationLinks(evidenceIds: string[]) {
  return evidenceIds.map((id) => (
    <a key={id} href={`#ai-evidence-${id}`}>{id.slice(0, 8)}</a>
  ));
}

export function IncidentInvestigation() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [title, setTitle] = useState('Checkout service investigation');
  const [serviceName, setServiceName] = useState('');
  const [startsAt, setStartsAt] = useState(() => toLocalInput(new Date(Date.now() - 15 * 60_000)));
  const [endsAt, setEndsAt] = useState(() => toLocalInput(new Date()));
  const [run, setRun] = useState<CorrelationRun | null>(null);
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [evidence, setEvidence] = useState<Evidence[]>([]);
  const [graph, setGraph] = useState<EvidenceGraph | null>(null);
  const [relationshipType, setRelationshipType] = useState('');
  const [minimumScore, setMinimumScore] = useState('0');
  const [graphService, setGraphService] = useState('');
  const [graphOffset, setGraphOffset] = useState(0);
  const [dependencies, setDependencies] = useState<DependencyEdge[]>([]);
  const [summary, setSummary] = useState<InvestigationSummary | null>(null);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    void listIncidents()
      .then((result) => {
        if (!active) return;
        setIncidents(result.items);
        if (result.items.length > 0) setSelectedId(result.items[0].id);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : 'Could not load incidents');
      });
    return () => { active = false; };
  }, []);

  const selectedIncident = incidents.find((incident) => incident.id === selectedId);

  async function refreshResults(incident: Incident, correlationRun: CorrelationRun) {
    const [events, timelineResult, graphResult, dependencyResult] = await Promise.all([
      getEvidence(incident.id),
      getTimeline(incident.id, correlationRun.id),
      getEvidenceGraph(incident.id, correlationRun.id, {
        limit: 50,
        offset: 0,
        relationshipType: relationshipType || undefined,
        serviceName: graphService || undefined,
        minScore: Number(minimumScore),
      }),
      getDependencies(incident.starts_at, incident.ends_at, incident.service_name),
    ]);
    setEvidence(events);
    setTimeline(timelineResult);
    setGraph(graphResult);
    setGraphOffset(0);
    setDependencies(dependencyResult.edges);
  }

  async function loadGraphPage(offset: number) {
    if (!selectedIncident || !run) return;
    try {
      const result = await getEvidenceGraph(selectedIncident.id, run.id, {
        limit: 50,
        offset,
        relationshipType: relationshipType || undefined,
        serviceName: graphService || undefined,
        minScore: Number(minimumScore),
      });
      setGraph(result);
      setGraphOffset(offset);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load graph relationships');
    }
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const created = await createIncident({
        title: title.trim(),
        environment: 'development',
        service_name: serviceName || null,
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
      });
      setIncidents((current) => [created, ...current]);
      setSelectedId(created.id);
      setRun(null);
      setTimeline([]);
      setEvidence([]);
      setGraph(null);
      setDependencies([]);
      setSummary(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create incident');
    } finally {
      setBusy(false);
    }
  }

  async function handleCorrelate() {
    if (!selectedIncident) return;
    setBusy(true);
    setError('');
    setRun(null);
    setSummary(null);
    try {
      let current = await startCorrelation(selectedIncident.id);
      setRun(current);
      for (let attempt = 0; attempt < 60 && ['queued', 'running'].includes(current.status); attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1_500));
        current = await getCorrelationRun(selectedIncident.id, current.id);
        setRun(current);
      }
      if (['queued', 'running'].includes(current.status)) {
        throw new Error('Correlation is still running. Select this incident again to refresh its status.');
      }
      await refreshResults(selectedIncident, current);
      if (current.status === 'failed') setError('Correlation failed. Review the run status and connector errors.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Correlation request failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleGenerateSummary() {
    if (!selectedIncident || !run || !['completed', 'partial'].includes(run.status)) return;
    setSummaryBusy(true);
    setSummary(null);
    setError('');
    try {
      setSummary(await generateInvestigationSummary(selectedIncident.id, run.id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not generate an investigation summary');
    } finally {
      setSummaryBusy(false);
    }
  }

  function selectIncident(id: string) {
    setSelectedId(id);
    setRun(null);
    setTimeline([]);
    setEvidence([]);
    setGraph(null);
    setDependencies([]);
    setSummary(null);
  }

  const anomalies = evidence.filter((item) => item.event_type === 'metric_anomaly');
  const metricDiagnostics = run?.graph_metadata.metric_diagnostics;
  const incompleteMetricChecks = metricDiagnostics?.items.filter((item) =>
    ['connector_unavailable', 'missing_metric_series', 'insufficient_baseline_samples', 'insufficient_current_samples'].includes(item.status),
  ) ?? [];

  return (
    <section className="incident-workspace" id="incidents" aria-labelledby="incident-heading">
      <div className="incident-heading-row">
        <div>
          <p className="eyebrow">INVESTIGATION</p>
          <h2 id="incident-heading">Incident correlation</h2>
          <p className="incident-intro">Collect operational evidence and connect related signals. Relationships indicate relevance, not causation.</p>
        </div>
        {selectedIncident && (
          <button className="refresh-button" onClick={() => void handleCorrelate()} disabled={busy}>
            {busy ? 'Correlating…' : 'Run correlation'}
          </button>
        )}
      </div>

      <div className="incident-columns">
        <section className="incident-panel" aria-label="Incident selection and creation">
          <h3>Incidents</h3>
          {incidents.length === 0 ? (
            <p className="incident-muted">No incidents yet. Create one for a time range that includes simulator traffic.</p>
          ) : (
            <div className="incident-list">
              {incidents.map((incident) => (
                <button
                  className={`incident-list-item${selectedId === incident.id ? ' incident-list-item--selected' : ''}`}
                  key={incident.id}
                  onClick={() => selectIncident(incident.id)}
                >
                  <strong>{incident.title}</strong>
                  <span>{incident.service_name ?? incident.environment} · {formatTimestamp(incident.starts_at)}</span>
                </button>
              ))}
            </div>
          )}

          <form className="incident-form" onSubmit={(event) => void handleCreate(event)}>
            <h3>Create an incident window</h3>
            <label>Title<input value={title} onChange={(event) => setTitle(event.target.value)} required maxLength={200} /></label>
            <label>Service
              <select value={serviceName} onChange={(event) => setServiceName(event.target.value)}>
                <option value="">All services</option>
                {serviceOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label>Starts at<input type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} required /></label>
            <label>Ends at<input type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} required /></label>
            <button className="incident-submit" type="submit" disabled={busy || !title.trim()}>Create incident</button>
          </form>
        </section>

        <section className="incident-results" aria-label="Correlation results" aria-live="polite">
          {selectedIncident ? (
            <>
              <div className="incident-meta">
                <div><span>TIME WINDOW</span><strong>{formatTimestamp(selectedIncident.starts_at)} – {formatTimestamp(selectedIncident.ends_at)}</strong></div>
                <div><span>SERVICE FILTER</span><strong>{selectedIncident.service_name ?? 'All services'}</strong></div>
                <div><span>RUN STATUS</span><strong className={`run-status run-status--${run?.status ?? 'idle'}`}>{run?.status ?? 'Not run'}</strong></div>
              </div>
              {run && <p className="run-summary">{run.evidence_count} evidence items · {run.anomaly_count} anomalies · {run.relationship_count} relationships</p>}
              {run && ['completed', 'partial'].includes(run.status) && run.evidence_count > 0 && (
                <div className="investigation-section" aria-labelledby="ai-summary-heading">
                  <h3 id="ai-summary-heading">AI-assisted investigation</h3>
                  <p className="incident-muted">On request, incident metadata and up to 40 timeline entries plus 30 top-ranked relationships are sent to OpenAI. Secret-like values are redacted, but do not send sensitive or personal telemetry. Enable locally with OPENAI_API_KEY and AI_INVESTIGATION_ENABLED=true.</p>
                  <button type="button" className="graph-filter-button" onClick={() => void handleGenerateSummary()} disabled={summaryBusy || busy}>
                    {summaryBusy ? 'Generating…' : summary ? 'Regenerate AI summary' : 'Generate AI summary'}
                  </button>
                  {summary?.run_id === run.id && (
                    <div className="ai-summary">
                      <p>{summary.summary}</p>
                      <p className="incident-muted">Summary evidence: {citationLinks(summary.evidence_ids)}</p>
                      {summary.findings.length > 0 && <ul className="evidence-list">{summary.findings.map((finding, index) => (
                        <li key={`${index}-${finding.claim}`}><strong>{finding.claim}</strong><small>{finding.support_level} support · Evidence: {citationLinks(finding.evidence_ids)}</small></li>
                      ))}</ul>}
                      {summary.unknowns.length > 0 && <div className="incident-muted"><strong>Unknowns to investigate</strong><ul>{summary.unknowns.map((item) => <li key={item}>{item}</li>)}</ul></div>}
                      <p className="incident-muted">Generated by {summary.model}; support levels describe evidence strength, not probability of causation.</p>
                      <ul className="evidence-list">{summary.citations.map((citation) => (
                        <li id={`ai-evidence-${citation.id}`} key={citation.id}>
                          <strong>{citation.service_name ?? citation.source} · {citation.event_type}</strong>
                          <small>{formatTimestamp(citation.occurred_at)} · {citation.id}</small>
                          <p>{citation.summary}</p>
                          {citation.message && <small>{citation.message}</small>}
                        </li>
                      ))}</ul>
                    </div>
                  )}
                </div>
              )}
              {run?.connector_errors && Object.keys(run.connector_errors).length > 0 && (
                <div className="connector-warning"><strong>Some sources returned incomplete data</strong>{Object.entries(run.connector_errors).map(([source, messages]) => <p key={source}>{source}: {messages.join('; ')}</p>)}</div>
              )}

              <div className="investigation-section">
                <h3>Timeline <span>{timeline.length}</span></h3>
                {timeline.length === 0 ? <p className="incident-muted">Run correlation to build a time-ordered evidence timeline.</p> : (
                  <ol className="timeline-list">
                    {timeline.map((entry) => (
                      <li key={`${entry.evidence.id}-${entry.occurred_at}`}>
                        <time>{formatTimestamp(entry.occurred_at)}</time>
                        <div><span className={`evidence-kind evidence-kind--${entry.classification}`}>{entry.classification}</span><strong>{entry.summary}</strong><small>{entry.evidence.service_name ?? entry.evidence.source} · {entry.evidence_type}</small></div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="investigation-section">
                <h3>Metric anomalies <span>{anomalies.length}</span></h3>
                {anomalies.length === 0 ? (
                  <div className="incident-muted">
                    <p>{incompleteMetricChecks.length > 0 ? 'Metric assessment is incomplete; missing or insufficient telemetry is not treated as healthy.' : 'No anomalies were detected in the available metric observations.'}</p>
                    {metricDiagnostics?.connector_status === 'unavailable' && <p>Prometheus was unavailable for this correlation run.</p>}
                    {incompleteMetricChecks.length > 0 && <ul>{incompleteMetricChecks.map((item) => <li key={`${item.service_name}-${item.metric_name}-${item.status}`}>{item.service_name ?? 'Service'} · {item.metric_name}: {item.status.replaceAll('_', ' ')} ({item.baseline_sample_count} baseline / {item.current_sample_count} current samples)</li>)}</ul>}
                  </div>
                ) : (
                  <ul className="evidence-list">
                    {anomalies.map((item) => <li key={item.id}><span className="evidence-kind evidence-kind--calculated">calculated</span><strong>{item.message}</strong><small>{item.service_name} · {item.source}</small></li>)}
                  </ul>
                )}
              </div>

              <div className="investigation-section">
                <h3>Service dependencies <span>{dependencies.length}</span></h3>
                {dependencies.length === 0 ? <p className="incident-muted">No cross-service parent-child spans were found in Tempo for this window.</p> : (
                  <ul className="dependency-list">
                    {dependencies.map((edge) => <li key={`${edge.source_service}-${edge.target_service}`}><strong>{edge.source_service}</strong><span>→</span><strong>{edge.target_service}</strong><small>{edge.request_count} calls · {edge.failed_request_count} failed · {edge.mean_duration_ms?.toFixed(1) ?? '—'} ms mean</small></li>)}
                  </ul>
                )}
              </div>

              <div className="graph-capacity" role="status">
                <strong>{graph?.metadata.truncated ? 'Top-ranked graph (truncated)' : 'Evidence graph'}</strong>
                <span>{graph?.metadata.total_candidates ?? run?.relationship_count ?? 0} candidates · {graph?.metadata.unique_candidates ?? run?.relationship_count ?? 0} unique · {graph?.metadata.retained_relationships ?? run?.relationship_count ?? 0} retained</span>
                {graph?.metadata.truncated && <span>{graph.metadata.capacity_removed} removed by capacity limits; this is not the complete graph.</span>}
                {graph?.metadata.ranking_latency_ms !== undefined && <span>Ranking: {graph.metadata.ranking_latency_ms.toFixed(1)} ms</span>}
              </div>

              <div className="investigation-section">
                <div className="graph-controls">
                  <h3>Evidence relationships <span>{graph?.total ?? 0}</span></h3>
                  <label>Relationship type
                    <select value={relationshipType} onChange={(event) => setRelationshipType(event.target.value)}>
                      <option value="">All types</option>
                      <option value="service_dependency">Service dependency</option>
                      <option value="parent_child_span">Parent-child span</option>
                      <option value="same_trace">Same trace</option>
                      <option value="temporal_relation">Temporal relation</option>
                      <option value="anomaly_cooccurrence">Anomaly co-occurrence</option>
                      <option value="deployment_association">Deployment association</option>
                    </select>
                  </label>
                  <label>Service
                    <select value={graphService} onChange={(event) => setGraphService(event.target.value)}>
                      <option value="">All services</option>
                      {serviceOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  <label>Minimum score
                    <select value={minimumScore} onChange={(event) => setMinimumScore(event.target.value)}>
                      <option value="0">Any</option>
                      <option value="0.35">0.35</option>
                      <option value="0.5">0.50</option>
                      <option value="0.75">0.75</option>
                      <option value="0.9">0.90</option>
                    </select>
                  </label>
                  <button type="button" className="graph-filter-button" onClick={() => void loadGraphPage(0)} disabled={!run || busy}>Apply</button>
                </div>
                {!graph || graph.items.length === 0 ? <p className="incident-muted">No relationships match the current filters.</p> : (
                  <>
                    <ul className="relationship-list">
                      {graph.items.map((relationship) => {
                        const source = relationship.source_evidence;
                        const target = relationship.target_evidence;
                        return (
                          <li key={relationship.relationship_key}>
                            <div className="relationship-title"><span>{relationship.relationship_type.replaceAll('_', ' ')}</span><strong>{Math.round(relationship.strength * 100)} relevance</strong></div>
                            <p>{relationship.explanation}</p>
                            <small>{source.service_name ?? source.event_type} → {target.service_name ?? target.event_type} · {relationship.method}</small>
                            <div className="score-breakdown">{Object.entries(relationship.component_scores).map(([name, score]) => <span key={name}>{name.replaceAll('_', ' ')} {Math.round(score * 100)}%</span>)}</div>
                            <details className="evidence-inspector">
                              <summary>Inspect evidence references</summary>
                              {[{ label: 'Source', node: source }, { label: 'Target', node: target }].map(({ label, node }) => (
                                <div key={label}><strong>{label}: {node.classification} {node.event_type}</strong><p>{node.message ?? 'No event message'}</p><small>{node.source} · {formatTimestamp(node.timestamp)}</small><pre>{JSON.stringify({ attributes: node.attributes, source_reference: node.source_reference }, null, 2)}</pre></div>
                              ))}
                            </details>
                          </li>
                        );
                      })}
                    </ul>
                    <div className="graph-pagination">
                      <button type="button" onClick={() => void loadGraphPage(Math.max(0, graphOffset - graph.limit))} disabled={graphOffset === 0}>Previous</button>
                      <span>{graphOffset + 1}–{Math.min(graphOffset + graph.items.length, graph.total)} of {graph.total}</span>
                      <button type="button" onClick={() => void loadGraphPage(graphOffset + graph.limit)} disabled={graphOffset + graph.limit >= graph.total}>Next</button>
                    </div>
                  </>
                )}
              </div>
            </>
          ) : <p className="incident-muted">Create an incident to begin.</p>}
        </section>
      </div>
      {error && <p className="incident-error" role="alert">{error}</p>}
    </section>
  );
}
