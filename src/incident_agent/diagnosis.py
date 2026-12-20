"""Build and challenge a cited diagnosis, then apply the confidence rubric."""

from datetime import datetime, timedelta
import re

from pydantic import Field

from .engine import Investigation
from .evidence import InvalidEvidence
from .mock import failed, healthy, message_of, monitor_explanation, record_of, state_of
from .models import Claim, Confidence, Diagnosis, MissingEvidence, Model, Outcome
from .playbooks import match_playbooks


class SkepticVerdict(Model):
    accepted: bool
    rationale: str = Field(max_length=1000)
    gaps: list[MissingEvidence] = Field(default_factory=list, max_length=8)


_CAUSAL_EVENTS = {
    "exception", "validation", "policy", "outage", "dependency", "scheduler",
    "network", "configuration", "audit", "source", "query", "security",
}
_GENERIC = re.compile(r"^(?:\w+\s+)?(?:job|task|pipeline|run|check|request) (?:failed|stalled|timed out)[.!]?$", re.I)
_WORD = re.compile(r"[a-z0-9]{3,}", re.I)
_STOP_WORDS = frozenset("""
the and for was are with has had from after when where that this only into
reported because before failed failure caused incident root cause its
""".split())


def _timestamp(item: dict) -> datetime | None:
    return datetime.fromisoformat(item["timestamp"]) if item.get("timestamp") else None


def _related(items: list[dict], context: dict) -> list[dict]:
    scope = set(context["signal"]["entities"])
    if scope:
        for _ in context["dependencies"]:
            size = len(scope)
            for edge in context["dependencies"]:
                if edge["upstream"] in scope or edge["downstream"] in scope:
                    scope.update((edge["upstream"], edge["downstream"]))
            if size == len(scope):
                break
    return [item for item in items if not scope or not record_of(item).get("entity")
            or str(record_of(item)["entity"]) in scope]


def _claim(item: dict, text: str | None = None) -> dict:
    return {"text": text or message_of(item) or "Recorded observation", "evidence_ids": [item["id"]]}


def _mechanism(item: dict) -> int:
    record = record_of(item)
    text = message_of(item)
    if len(text) < 20 or _GENERIC.fullmatch(text):
        return 0
    event = str(record.get("event_kind") or "").casefold()
    has_detail = isinstance(record.get("reason"), str) or ":" in text or re.search(
        r"\b(?:because|caused by|due to|invalid|denied|exception|unreachable|"
        r"unavailable|expired|missing|exceeded|exposed|blocked)\b", text, re.I,
    )
    return 3 * (event in _CAUSAL_EVENTS) + 2 * bool(has_detail)


def _correlated(cause: dict, symptom: dict) -> bool:
    one, two = record_of(cause), record_of(symptom)
    start, end = _timestamp(cause), _timestamp(symptom)
    one_entity, two_entity = one.get("entity"), two.get("entity")
    return (
        (not start or not end or timedelta(0) <= end - start <= timedelta(hours=2))
        and (not one_entity or not two_entity or one_entity == two_entity
             or one_entity in (two.get("upstream"), two.get("dependency")))
    )


def _link_ids(cause: dict, other: dict, context: dict) -> list[str]:
    if _correlated(cause, other):
        return []
    start, end = _timestamp(cause), _timestamp(other)
    if start and end and not timedelta(0) <= end - start <= timedelta(hours=2):
        return []
    upstream, downstream = record_of(cause).get("entity"), record_of(other).get("entity")
    # Traverse directed observed edges, retaining each proof along the path.
    frontier = [(upstream, [])] if upstream else []
    visited = {upstream}
    while frontier:
        entity, references = frontier.pop(0)
        for edge in context["dependencies"]:
            dependent = edge["downstream"]
            if edge["upstream"] != entity or dependent in visited:
                continue
            trail = references + edge["evidence_ids"]
            if dependent == downstream:
                return trail[:10]
            visited.add(dependent)
            frontier.append((dependent, trail))
    return []


def mock_draft(context: dict, *, permit_root: bool = True) -> dict:
    """Derive an offline candidate from retrieved evidence and generic event semantics."""
    observations = _related(context["observations"], context)
    failures = [item for item in observations if failed(item)]
    checks = [item for item in observations if healthy(item)]
    monitor = next((item for item in observations if monitor_explanation(item)), None)
    check = next((item for item in checks if monitor and item["source"] != monitor["source"]
                  and _correlated(monitor, item)), None)
    draft = {
        "outcome": "inconclusive", "domains": ["other:unclassified"], "severity": "unknown",
        "severity_rationale": "Impact could not be verified from the available observations.",
        "triage": None, "root_cause": None, "causal_chain": [], "blast_radius": [],
        "alternatives": context["hypotheses"][:8], "missing_evidence": [],
    }
    if not failures:
        if monitor and check:
            draft.update(
                outcome="false_alarm", domains=["other:monitoring"], severity="low",
                severity_rationale="The monitoring explanation and a separate health check show no observed impact.",
                triage={"text": f"{message_of(monitor)}. Independent check reports {message_of(check)}.",
                        "evidence_ids": [monitor["id"], check["id"]]},
            )
        else:
            draft["missing_evidence"] = [
                {"needed": "A timestamped failure or recovery observation for the affected component",
                 "tool_or_access": "Application logs or orchestrator run history covering the signal window"},
                {"needed": "Measurements and alert baseline showing whether the signal corresponded to impact",
                 "tool_or_access": "Metrics and alert policy reader access"},
            ]
        return draft
    ranked = sorted(failures, key=lambda item: (
        -_mechanism(item),
        -sum(other["source"] != item["source"] and bool(
            _correlated(item, other) or _link_ids(item, other, context)
        ) for other in failures),
        _timestamp(item).timestamp() if _timestamp(item) else float("inf"),
    ))
    first = ranked[0]
    related = [
        (item, _link_ids(first, item, context))
        for item in failures
        if item["id"] != first["id"] and item["source"] != first["source"]
    ]
    related = [(item, edges) for item, edges in related if edges or _correlated(first, item)]
    related.sort(key=lambda pair: _timestamp(pair[0]).timestamp() if _timestamp(pair[0]) else float("inf"))
    domain_text = message_of(first) + " " + str(record_of(first).get("event_kind", ""))
    books = match_playbooks(domain_text, context["playbooks"])
    if not books:
        books = match_playbooks(context["signal"]["title"], context["playbooks"])
    domains = [item["domain"] for item in books[:3]] or ["other:operational failure"]
    impact = []
    for item in failures:
        record = record_of(item)
        if isinstance(record.get("impact"), str):
            impact.append(_claim(item, record["impact"][:600]))
        elif record.get("entity") and item["source"] in {"pipeline", "metrics", "warehouse"} and message_of(item):
            impact.append(_claim(item))
    draft.update(outcome="incident", domains=domains, severity="medium" if impact else "unknown",
                 severity_rationale=("A failure or degraded operation is recorded for an affected component."
                                     if impact else "Scope and customer impact could not be established."),
                 triage=_claim(related[0][0] if related else first), blast_radius=impact[:5])
    if permit_root and _mechanism(first) >= 2:
        mechanism = message_of(first)
        if entity := record_of(first).get("entity"):
            mechanism = f"{mechanism} (component {entity})"
        draft["root_cause"] = _claim(first, mechanism)
        draft["causal_chain"] = [_claim(first)]
        for item, edge_ids in related[:3]:
            link = _claim(item)
            link["evidence_ids"].extend(edge_ids)
            draft["causal_chain"].append(link)
    else:
        draft["missing_evidence"].append(
            {"needed": "A source event identifying the mechanism behind the observed failure",
             "tool_or_access": "Read component logs, dependency status, change history, or failed task details"},
        )
    if not related:
        draft["missing_evidence"].append(
            {"needed": "An independent observation linking the upstream event to the downstream symptom",
             "tool_or_access": "Read run history, dependency lineage, or time-aligned metrics"},
        )
    if not impact:
        draft["missing_evidence"].append(
            {"needed": "Which consumers, tasks, or service objectives were affected",
             "tool_or_access": "Read downstream lineage, run history, and service impact telemetry"},
        )
    return draft


def mock_skeptic(context: dict) -> dict:
    """Challenge root-cause and false-alarm claims using the underlying observations."""
    candidate = context["candidate"]
    observations = _related(context["observations"], context)
    by_id = {item["id"]: item for item in observations}
    root = candidate["root_cause"]
    if candidate["outcome"] == "false_alarm":
        citations = [by_id[identifier] for identifier in candidate["triage"]["evidence_ids"] if identifier in by_id]
        accepted = not any(map(failed, observations)) and any(
            monitor_explanation(explanation) and healthy(check)
            and explanation["source"] != check["source"] and _correlated(explanation, check)
            for explanation in citations for check in citations
        )
    elif root:
        roots = [by_id[identifier] for identifier in root["evidence_ids"] if identifier in by_id]
        accepted = any(failed(item) and _mechanism(item) >= 2 for item in roots)
        for link in candidate["causal_chain"]:
            accepted &= any(
                identifier in by_id and failed(by_id[identifier])
                and any(_correlated(cause, by_id[identifier])
                        or _link_ids(cause, by_id[identifier], context) for cause in roots)
                for identifier in link["evidence_ids"]
            )
        traced = {identifier for claim in candidate["causal_chain"] for identifier in claim["evidence_ids"]}
        for competing in observations:
            if (competing["id"] in traced or not failed(competing) or _mechanism(competing) < 3
                or not record_of(competing).get("entity")):
                continue
            if any(record_of(competing).get("entity") != record_of(cause).get("entity")
                   and not _correlated(cause, competing) and not _link_ids(cause, competing, context)
                   for cause in roots):
                accepted = False
    else:
        accepted = False
    return {
        "accepted": accepted,
        "rationale": ("The cited events support the stated sequence and no independent conflicting mechanism was found."
                      if accepted else "The available observations leave a competing explanation or unsupported link."),
        "gaps": [] if accepted else [{
            "needed": "A discriminating observation linking the candidate mechanism to the observed impact",
            "tool_or_access": "Read direct failure records and dependency or deployment history for the implicated components",
        }],
    }


def _terms(text: str) -> set[str]:
    return {word.casefold() for word in _WORD.findall(text)} - _STOP_WORDS


def _grounded(claim: Claim, observations: dict[str, dict]) -> bool:
    cited = [observations[identifier] for identifier in claim.evidence_ids if identifier in observations]
    if not cited:
        return False
    terms = _terms(claim.text)
    evidence_terms = _terms(" ".join(item["excerpt"] + " " + message_of(item) for item in cited))
    return bool(terms) and len(terms & evidence_terms) >= min(len(terms), max(2, len(terms) // 4))


def _calibrate(run: Investigation, draft: Diagnosis) -> Confidence:
    identifiers = set()
    claims = draft.causal_chain if draft.root_cause else [draft.triage] if draft.triage else []
    for claim in claims:
        identifiers.update(claim.evidence_ids)
    items = [item for item in run.ledger.items if item.id in identifiers]
    sources = {item.source for item in items if item.source not in {"signal", "lineage"}}
    artifacts = {item.content_hash for item in items if item.source not in {"signal", "lineage"}}
    independence = len(sources) >= 2 and len(artifacts) >= 2
    timed = len({item.observed_at for item in items if item.observed_at}) >= 2
    direct = bool(draft.root_cause or draft.outcome == Outcome.FALSE_ALARM)
    challenged = any(
        alternative.status == "rejected" and any(
            item.id in alternative.contradicting_ids and item.source not in sources
            for item in run.ledger.items
        )
        for alternative in draft.alternatives
    )
    score = round(max(.05, min(.95, .24 + .30 * direct + .20 * independence + .12 * timed
                               + .08 * challenged - .10 * min(3, len(draft.missing_evidence)))), 2)
    if not direct:
        score = min(score, .49)
    level = "high" if score >= .8 else "medium" if score >= .55 else "low"
    rationale = (
        f"Direct explanation {'present' if direct else 'unverified'}. "
        f"{len(sources)} distinct cited diagnostic sources. "
        f"Chronology {'established' if timed else 'partially observed'}. "
        f"{len(draft.missing_evidence)} unresolved evidence gaps."
    )
    return Confidence(score=score, level=level, rationale=rationale)


def _checked(run: Investigation, draft: dict, observations: dict[str, dict]) -> Diagnosis:
    value = Diagnosis.model_validate({**draft, "confidence": {
        "score": 0, "level": "low", "rationale": "Pending evidence checks",
    }})
    run.ledger.validate_diagnosis(value)
    claims = [value.root_cause, *value.causal_chain, *value.blast_radius]
    if value.triage and not set(value.triage.evidence_ids).intersection(observations):
        raise InvalidEvidence("Triage requires retrieved platform observations")
    if any(claim and not _grounded(claim, observations) for claim in claims):
        raise InvalidEvidence("Claim lacks a verifiable text anchor in its cited evidence")
    if value.outcome == Outcome.FALSE_ALARM:
        supporting = [observations[item] for item in value.triage.evidence_ids if item in observations]
        if len({item["source"] for item in supporting}) < 2:
            raise InvalidEvidence("A false alarm needs independent evidence")
    proof = {item.id: item for item in run.ledger.items}
    for alternative in value.alternatives:
        if set(alternative.supporting_ids) & set(alternative.contradicting_ids):
            raise InvalidEvidence("A hypothesis cites the same observation on both sides")
    if value.root_cause:
        causal_times = [
            min((proof[identifier].observed_at for identifier in claim.evidence_ids
                 if proof[identifier].observed_at and proof[identifier].source != "lineage"), default=None)
            for claim in value.causal_chain
        ]
        known = [at for at in causal_times if at is not None]
        if known != sorted(known):
            raise InvalidEvidence("The ordered causal chain contradicts observed timestamps")
    return value


def diagnose(run: Investigation) -> Diagnosis:
    """Propose, verify, and if needed downgrade the diagnosis."""
    context = run.context()
    observations = {item["id"]: item for item in run.observations}
    candidate = run.check_with_model("diagnose", context)
    rejected = False
    gaps: list[dict] = []
    try:
        if candidate is None:
            raise InvalidEvidence("Diagnosis is unavailable")
        diagnosis = _checked(run, candidate, observations)
        if diagnosis.root_cause or diagnosis.outcome == Outcome.FALSE_ALARM:
            critique = run.check_with_model("skeptic", {**context, "candidate": candidate})
            if critique is None:
                raise InvalidEvidence("Independent assessment was unavailable")
            verdict = SkepticVerdict.model_validate(critique)
            run.trace.step("skeptic", verdict.rationale, accepted=verdict.accepted)
            if not verdict.accepted:
                gaps = [item.model_dump() for item in verdict.gaps]
                raise InvalidEvidence("The skeptic could not substantiate the proposed diagnosis")
    except (ValueError, TypeError):
        rejected = True
        fallback = mock_draft(context, permit_root=False)
        # An unverified false alarm becomes an open triage question.
        if fallback["outcome"] == "false_alarm":
            fallback.update(outcome="inconclusive", triage=None, severity="unknown",
                            severity_rationale="The proposed false alarm needs further verification.")
        fallback["missing_evidence"] += gaps or [{
            "needed": "Independent verification of the candidate diagnosis",
            "tool_or_access": "Read corroborating operational sources or retry the configured model within budget",
        }]
        diagnosis = _checked(run, fallback, observations)
    diagnosis.confidence = _calibrate(run, diagnosis)
    run.trace.step("diagnose", "Unsupported material was downgraded." if rejected
                   else "Validated citations and applied the confidence rubric.",
                   evidence_ids=[item.id for item in run.ledger.items],
                   confidence=diagnosis.confidence.model_dump())
    return diagnosis
