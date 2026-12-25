from spur.models.evidence import EvidenceItem, TimelineEntry


def timeline_entry(run_id: object, incident_id: object, evidence: EvidenceItem) -> TimelineEntry:
    summary = evidence.message
    if not summary:
        summary = f"{evidence.event_type} from {evidence.service_name or evidence.source}"
    return TimelineEntry(
        incident_id=incident_id,
        run_id=run_id,
        evidence_id=evidence.id,
        occurred_at=evidence.timestamp,
        classification=evidence.classification,
        evidence_type=evidence.event_type,
        summary=summary[:1_000],
    )
