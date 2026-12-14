"""Which files in knowledge/ are corpus, and which only describe it (#630).

`sources.md` is a bibliography. It was ingested like everything else, retrieved
at 0.712 answering a question about VO₂max intervals, and — because a citation
list honestly repeats every term in the vocabulary — earned all three topic tags,
so #627's ranking promoted it for every limiter.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from services.knowledge_corpus import is_corpus_document, parse_front_matter

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"


# ---------------------------------------------------------------------------
# parse_front_matter
# ---------------------------------------------------------------------------


def test_the_marker_never_becomes_corpus_itself():
    """The body is what gets embedded, so the header must not ride along."""
    front, body = parse_front_matter("---\nrag: false\n---\n\n# Title\n\nProse.\n")

    assert front == {"rag": "false"}
    assert body == "# Title\n\nProse.\n"
    assert "rag" not in body


def test_a_file_without_front_matter_is_returned_untouched():
    text = "# Power Zones\n\nZone 2 is aerobic endurance.\n"

    assert parse_front_matter(text) == ({}, text)


def test_a_comment_explaining_the_exclusion_is_not_read_as_a_key():
    """Prose contains colons; the reason for excluding a file belongs next to it."""
    front, _ = parse_front_matter(
        "---\n# Bookkeeping, not corpus: it cannot answer anything.\nrag: false\n---\nBody\n"
    )

    assert front == {"rag": "false"}


def test_an_unclosed_fence_is_a_horizontal_rule_not_a_header():
    text = "---\nJust a document that opens with a rule.\n"

    assert parse_front_matter(text) == ({}, text)


def test_a_malformed_line_costs_the_metadata_not_the_document():
    front, body = parse_front_matter("---\nrag: false\nnonsense\n---\nBody\n")

    assert front == {"rag": "false"}
    assert body == "Body\n"


# ---------------------------------------------------------------------------
# is_corpus_document
# ---------------------------------------------------------------------------


def test_a_file_that_says_nothing_is_corpus():
    """Adding a knowledge file must need no ceremony; only excluding one does."""
    assert is_corpus_document({}) is True


@pytest.mark.parametrize(
    "value", ["false", "False", "FALSE", "no", "off", "0", " false "]
)
def test_the_marker_is_read_the_way_a_human_would_write_it(value):
    assert is_corpus_document({"rag": value}) is False


@pytest.mark.parametrize("value", ["true", "yes", ""])
def test_anything_else_leaves_the_file_searchable(value):
    """A file that fumbles the marker should be findable, not silently missing."""
    assert is_corpus_document({"rag": value}) is True


# ---------------------------------------------------------------------------
# The actual files
# ---------------------------------------------------------------------------


def test_the_bibliography_is_excluded():
    front, body = parse_front_matter(
        (KNOWLEDGE_DIR / "sources.md").read_text(encoding="utf-8")
    )

    assert is_corpus_document(front) is False
    # And the heading survives the split, so the file still reads as itself.
    assert body.startswith("# RAG Knowledge Source List")


def test_every_other_knowledge_file_is_still_corpus():
    """Guards the blast radius: one marker must not quietly empty the corpus."""
    included = [
        path.name
        for path in sorted(KNOWLEDGE_DIR.glob("*.md"))
        if is_corpus_document(parse_front_matter(path.read_text(encoding="utf-8"))[0])
    ]

    assert "sources.md" not in included
    assert len(included) >= 10, (
        f"only {len(included)} knowledge files would be ingested"
    )


# ---------------------------------------------------------------------------
# The corpus and its bibliography agree (ai-trainer-ops#373)
# ---------------------------------------------------------------------------

# "Skiba et al., 2012", "Coyle & González-Alonso, 2001", "Kiviniemi et al.
# (2007, 2010)", "Seiler (2010)": a capitalised surname, an optional second
# author or "et al.", then one or more years.
_NAME = r"[A-ZÀ-ÞØ][a-zà-ÿøæ'’-]+"
_IN_TEXT_CITATION = re.compile(
    rf"({_NAME})(?:\s+et\s+al\.|\s+(?:&|and)\s+{_NAME})?,?\s+\(?"
    r"((?:19|20)\d{2})((?:,\s+(?:19|20)\d{2})*)"
)
_SOURCE_ENTRY = re.compile(r"^- (.+?)\((\d{4})\)", re.MULTILINE | re.DOTALL)


_DOI = re.compile(r"doi: ?(10\.\S+?)\.?(?:\s|$)")


def _bibliography_entries() -> list[tuple[str, str, str | None]]:
    """(author list, year, lower-cased DOI or None) for every entry in sources.md."""
    text = (KNOWLEDGE_DIR / "sources.md").read_text(encoding="utf-8")
    entries = []
    for chunk in re.split(r"\n(?=- )", text):
        match = _SOURCE_ENTRY.match(chunk.strip())
        if match:
            doi = _DOI.search(chunk)
            entries.append(
                (
                    " ".join(match.group(1).split()),
                    match.group(2),
                    doi.group(1).lower() if doi else None,
                )
            )
    return entries


def _bibliography() -> list[tuple[str, str]]:
    """(author list, year) for every entry in sources.md."""
    return [(authors, year) for authors, year, _doi in _bibliography_entries()]


def _corpus_files() -> list[Path]:
    return [p for p in sorted(KNOWLEDGE_DIR.glob("*.md")) if p.name != "sources.md"]


def test_every_in_text_citation_is_in_the_bibliography():
    """A claim the coach repeats must point at a paper sources.md lists."""
    bibliography = _bibliography()
    missing = []
    for path in _corpus_files():
        for match in _IN_TEXT_CITATION.finditer(path.read_text(encoding="utf-8")):
            surname = match.group(1)
            for year in [match.group(2), *re.findall(r"\d{4}", match.group(3))]:
                if not any(
                    year == entry_year and re.search(rf"\b{surname}\b", authors)
                    for authors, entry_year in bibliography
                ):
                    missing.append(f"{path.name}: {surname} {year}")

    assert not missing, f"cited but not in sources.md: {missing}"


def _prior_dois() -> set[str]:
    """The DOIs a planning prior rests on (prior_sources.json, ai-trainer-ops#384)."""
    priors = json.loads(
        (KNOWLEDGE_DIR / "prior_sources.json").read_text(encoding="utf-8")
    )["priors"]
    return {doi.lower() for entry in priors.values() for doi in entry["sources"]}


def test_every_bibliography_entry_is_cited_somewhere():
    """sources.md lists what the corpus or a planning prior cites, not a reading list."""
    corpus = "\n".join(p.read_text(encoding="utf-8") for p in _corpus_files())
    prior_dois = _prior_dois()
    uncited = []
    for authors, year, doi in _bibliography_entries():
        if doi in prior_dois:
            continue
        surname = authors.split(",")[0].rsplit(" ", 1)[0].split()[-1]
        if not re.search(rf"\b{surname}\b[\s\S]{{0,60}}?\b{year}\b", corpus):
            uncited.append(f"{surname} {year}")

    assert not uncited, f"in sources.md but cited nowhere: {uncited}"


def test_the_bibliography_has_one_entry_per_work():
    entries = _bibliography()

    assert len(entries) == len(set(entries))
