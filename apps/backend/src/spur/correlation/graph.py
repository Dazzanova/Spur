from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from typing import Any

from spur.correlation.scoring import ScoredRelationship

DIRECT_RELATIONSHIP_TYPES = {"parent_child_span", "service_dependency", "same_trace"}
RELATIONSHIP_RANK_PRIORITY = {
    "service_dependency": 0,
    "deployment_association": 1,
    "temporal_relation": 2,
    "anomaly_cooccurrence": 3,
    "parent_child_span": 4,
    "same_trace": 5,
}


@dataclass(frozen=True)
class GraphSelection:
    relationships: list[ScoredRelationship]
    metadata: dict[str, Any]


def _rank_key(item: ScoredRelationship) -> tuple[float, int, int, str, str, str, str]:
    directness = 0 if item.relationship_type in DIRECT_RELATIONSHIP_TYPES else 1
    return (
        -item.strength,
        RELATIONSHIP_RANK_PRIORITY.get(item.relationship_type, len(RELATIONSHIP_RANK_PRIORITY)),
        directness,
        item.relationship_type,
        item.source_event_id,
        item.target_event_id,
        item.relationship_key,
    )


def select_relationships(
    candidates: list[ScoredRelationship],
    *,
    min_score: float,
    max_relationships: int,
    max_per_source: int,
    max_per_type: int,
    max_candidates: int,
) -> GraphSelection:
    """Deduplicate and select a deterministic, diverse, score-ranked evidence graph."""
    if not 0 <= min_score <= 1:
        raise ValueError("minimum relationship score must be between 0 and 1")
    if min(max_relationships, max_per_source, max_per_type, max_candidates) < 1:
        raise ValueError("graph capacity limits must be positive")

    total_candidates = len(candidates)
    bounded_candidates = sorted(candidates, key=_rank_key)[:max_candidates]
    generation_truncated = total_candidates > len(bounded_candidates)

    unique: dict[str, ScoredRelationship] = {}
    duplicate_methods: dict[str, set[str]] = defaultdict(set)
    for candidate in bounded_candidates:
        key = candidate.relationship_key
        current = unique.get(key)
        duplicate_methods[key].add(candidate.method)
        if current is None or _rank_key(candidate) < _rank_key(current):
            unique[key] = candidate

    for key, methods in duplicate_methods.items():
        if len(methods) > 1:
            winner = unique[key]
            additional = ", ".join(sorted(method for method in methods if method != winner.method))
            unique[key] = replace(
                winner,
                explanation=(
                    f"{winner.explanation} Equivalent evidence was also detected by: {additional}."
                ),
            )
    unique_candidates = sorted(unique.values(), key=_rank_key)
    eligible = [item for item in unique_candidates if item.strength >= min_score]
    threshold_removed = len(unique_candidates) - len(eligible)

    by_type: dict[str, list[ScoredRelationship]] = defaultdict(list)
    for item in eligible:
        by_type[item.relationship_type].append(item)
    for group in by_type.values():
        group.sort(key=_rank_key)

    # Round-robin by relationship type. Within each type, the strongest evidence is first.
    retained: list[ScoredRelationship] = []
    source_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    indexes: Counter[str] = Counter()
    capacity_rejected = 0
    while len(retained) < max_relationships:
        available_types = [
            name
            for name, group in by_type.items()
            if indexes[name] < len(group) and type_counts[name] < max_per_type
        ]
        if not available_types:
            break
        available_types.sort(key=lambda name: (_rank_key(by_type[name][indexes[name]]), name))
        selected_this_round = False
        for relationship_type in available_types:
            if len(retained) >= max_relationships:
                break
            item = by_type[relationship_type][indexes[relationship_type]]
            indexes[relationship_type] += 1
            if source_counts[item.source_event_id] >= max_per_source:
                capacity_rejected += 1
                continue
            retained.append(item)
            source_counts[item.source_event_id] += 1
            type_counts[relationship_type] += 1
            selected_this_round = True
        if not selected_this_round and all(
            indexes[name] >= len(group) or type_counts[name] >= max_per_type
            for name, group in by_type.items()
        ):
            break

    retained.sort(key=_rank_key)
    retained = [
        replace(
            item,
            explanation=(
                f"{item.explanation} Score components (0-1): "
                + ", ".join(
                    f"{name}={value:.2f}" for name, value in sorted(item.component_scores.items())
                )
                + ". The relevance score is not a probability of causation."
            ),
        )
        for item in retained
    ]
    capacity_removed = len(eligible) - len(retained)
    type_stats: dict[str, dict[str, int]] = {}
    all_types = sorted({item.relationship_type for item in unique_candidates})
    for relationship_type in all_types:
        type_stats[relationship_type] = {
            "candidates": sum(
                item.relationship_type == relationship_type for item in bounded_candidates
            ),
            "unique_candidates": sum(
                item.relationship_type == relationship_type for item in unique_candidates
            ),
            "retained": type_counts[relationship_type],
        }

    metadata: dict[str, Any] = {
        "total_candidates": total_candidates,
        "unique_candidates": len(unique_candidates),
        "deduplicated_candidates": len(bounded_candidates) - len(unique_candidates),
        "threshold_removed": threshold_removed,
        "capacity_removed": capacity_removed,
        "capacity_rejected_by_source_limit": capacity_rejected,
        "retained_relationships": len(retained),
        "max_relationships": max_relationships,
        "max_candidates": max_candidates,
        "max_relationships_per_source": max_per_source,
        "max_relationships_per_type": max_per_type,
        "minimum_score": min_score,
        "selection_strategy": "diverse_weighted_top_k",
        "candidate_generation_truncated": generation_truncated,
        "truncated": generation_truncated or capacity_removed > 0,
        "relationships_by_type": type_stats,
    }
    return GraphSelection(relationships=retained, metadata=metadata)
