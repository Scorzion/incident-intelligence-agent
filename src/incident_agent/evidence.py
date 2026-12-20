"""Persist sanitized source artifacts and verify that citations are genuine."""

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Iterable

from .models import ApprovalPackage, Claim, Diagnosis, Evidence, utc
from .safety import canonical, sanitize


class InvalidEvidence(ValueError):
    """A claim or ledger entry cannot be verified against this run."""


def digest(data: bytes) -> str:
    """Compute an artifact's SHA-256 hash."""
    return sha256(data).hexdigest()


def observed_time(data: Any) -> datetime | None:
    """Read a supported event timestamp from a connector record."""
    if isinstance(data, dict):
        for name in ("timestamp", "observed_at", "event_time", "time", "start_date", "date"):
            try:
                return utc(datetime.fromisoformat(str(data.get(name))))
            except ValueError:
                continue
    return None


class EvidenceLedger:
    """Own the artifact namespace and assign identifiers after retrieval."""

    def __init__(self, run_dir: Path):
        self.run_dir = run_dir.resolve()
        self.path = self.run_dir / "artifacts"
        self.path.mkdir(parents=True, exist_ok=True)
        self._items: dict[str, Evidence] = {}

    @property
    def items(self) -> list[Evidence]:
        return list(self._items.values())

    def capture(self, source: str, call_id: str, record: Any) -> tuple[Evidence, Any]:
        """Store the exact sanitized record and return its verified excerpt."""
        clean, flagged = sanitize(record)
        body = canonical(clean).encode()
        identifier = f"E{len(self._items) + 1:04d}"
        relative = f"artifacts/{identifier}.json"
        with (self.run_dir / relative).open("xb") as artifact:
            artifact.write(body)
        item = Evidence(
            id=identifier,
            source=source,
            tool_call_id=call_id,
            retrieved_at=datetime.now(UTC),
            content_hash=digest(body),
            excerpt=body.decode()[:1800],
            raw_artifact=relative,
            observed_at=observed_time(clean),
            injection_detected=flagged,
        )
        self._items[identifier] = item
        return item, clean

    def validate_ids(self, ids: Iterable[str]) -> None:
        """Reject citations that are unknown or do not match their artifacts."""
        for identifier in ids:
            item = self._items.get(identifier)
            if item is None:
                raise InvalidEvidence("Citation references unknown evidence")
            path = self.run_dir / item.raw_artifact
            if path.resolve() != self.path / f"{item.id}.json":
                raise InvalidEvidence("Evidence artifact escapes its run")
            try:
                raw = path.read_bytes()
                found = item.excerpt.encode() in raw
            except OSError:
                raise InvalidEvidence("Evidence artifact unavailable") from None
            if not found or digest(raw) != item.content_hash:
                raise InvalidEvidence("Evidence excerpt or hash does not match the artifact")

    def validate_claim(self, claim: Claim) -> None:
        """A claim must cite at least one artifact retrieved during the run."""
        if not claim.evidence_ids:
            raise InvalidEvidence("Claim has no citations")
        self.validate_ids(claim.evidence_ids)

    def validate_diagnosis(self, diagnosis: Diagnosis) -> None:
        """Verify every citation in a proposed diagnosis."""
        claims = [diagnosis.triage, diagnosis.root_cause, *diagnosis.causal_chain, *diagnosis.blast_radius]
        for claim in claims:
            if claim is not None:
                self.validate_claim(claim)
        for alternative in diagnosis.alternatives:
            self.validate_ids(alternative.supporting_ids + alternative.contradicting_ids)

    def validate_package(self, package: ApprovalPackage) -> None:
        """Validate all package citations and the exported evidence index."""
        if package.evidence != self.items:
            raise InvalidEvidence("Package index does not match the run ledger")
        self.validate_ids(self._items)
        self.validate_diagnosis(package.diagnosis)
        for claim in [*package.findings, *(event.event for event in package.timeline)]:
            self.validate_claim(claim)
        for dependency in package.dependencies:
            self.validate_ids(dependency.evidence_ids)

    @classmethod
    def reopen(cls, run_dir: Path, items: list[Evidence]) -> "EvidenceLedger":
        """Load an exported index for independent artifact verification."""
        ledger = cls.__new__(cls)
        ledger.run_dir = run_dir.resolve()
        ledger.path = ledger.run_dir / "artifacts"
        ledger._items = {item.id: item for item in items}
        if len(ledger._items) != len(items):
            raise InvalidEvidence("Duplicate evidence identifiers")
        return ledger
