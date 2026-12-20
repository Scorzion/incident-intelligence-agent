"""Optional playbooks loaded as Markdown data, with version hashes."""

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from .evidence import digest
from .safety import sanitize


@dataclass(frozen=True)
class Playbook:
    domain: str
    terms: tuple[str, ...]
    hypothesis: str
    check: str


def load_playbooks(folder: Path | None) -> tuple[list[Playbook], dict[str, str]]:
    """Load optional playbooks from the trusted operator directory or package."""
    paths = sorted((folder or files("incident_agent").joinpath("playbooks")).iterdir(),
                   key=lambda path: path.name)
    playbooks, hashes = [], {}
    for path in paths[:25]:
        if not path.name.endswith(".md") or not path.is_file():
            continue
        with path.open("rb") as source:
            content = source.read(24_001)
        if len(content) > 24_000:
            raise ValueError("Playbook exceeds the byte limit")
        hashes[path.name] = digest(content)
        for line in content.decode().splitlines():
            if not line.startswith("|") or line.startswith("| ---"):
                continue
            cells = [cell.strip() for cell in line[1:-1].split("|")]
            if len(cells) != 4 or cells[0].casefold() == "domain":
                continue
            domain, terms, hypothesis, check = cells
            values, flagged = sanitize([domain, terms, hypothesis, check])
            if flagged:
                continue
            domain, terms, hypothesis, check = values
            playbooks.append(Playbook(domain, tuple(term.strip().casefold() for term in terms.split(",")
                                                     if term.strip()), hypothesis, check))
    return playbooks, hashes


def match_playbooks(text: str, playbooks: list[dict]) -> list[dict]:
    """Return relevant categories and investigation hints in stable priority order."""
    value = text.casefold()
    ranking = [
        (sum(len(term.split()) for term in book["terms"] if term in value), index, book)
        for index, book in enumerate(playbooks)
    ]
    return [book for score, _, book in sorted(ranking, key=lambda rank: (-rank[0], rank[1])) if score][:5]
