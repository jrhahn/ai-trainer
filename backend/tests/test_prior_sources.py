"""The planning priors' sources, machine-readable (ai-trainer-ops#384).

``knowledge/prior_sources.json`` says, for every prior ``plan_priors`` reports,
which works it rests on (by DOI) and how Europe PMC is searched for newer
evidence on it. A scheduled check reads the file, so it has to agree with the
code and with ``sources.md``: a prior the file does not know is never checked,
and a DOI that ``sources.md`` does not list is a source nobody can look up on
the method page.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from services import plan_priors

BACKEND = Path(__file__).resolve().parent.parent
PRIOR_SOURCES = BACKEND / "knowledge" / "prior_sources.json"
SOURCES_MD = BACKEND / "knowledge" / "sources.md"

# One sources.md entry: "- Authors (year). Title ... doi:10.x/y"
_ENTRY = re.compile(r"^- .+?\((\d{4})\).*?doi: ?(10\.\S+?)\.?$", re.M | re.S)


def _priors() -> dict[str, dict]:
    return json.loads(PRIOR_SOURCES.read_text(encoding="utf-8"))["priors"]


def _bibliography_years() -> dict[str, int]:
    """Publication year by lower-cased DOI, for every entry in sources.md."""
    text = SOURCES_MD.read_text(encoding="utf-8")
    entries = re.split(r"\n(?=- )", text)
    years = {}
    for entry in entries:
        match = _ENTRY.search(entry.strip())
        if match:
            years[match.group(2).lower()] = int(match.group(1))
    return years


def _evidence_in_code() -> dict[str, str]:
    """The evidence label each prior carries where plan_priors reports it."""
    source = Path(plan_priors.__file__).read_text(encoding="utf-8")
    found: dict[str, set[str]] = {}
    for prior, evidence in re.findall(
        r"PriorDeparture\(\s*(PRIOR_\w+),\s*(EVIDENCE_\w+)", source
    ):
        found.setdefault(getattr(plan_priors, prior), set()).add(
            getattr(plan_priors, evidence)
        )
    assert all(len(labels) == 1 for labels in found.values()), found
    return {prior: labels.pop() for prior, labels in found.items()}


def test_every_prior_in_the_code_has_an_entry_and_no_other():
    in_code = {
        value
        for name, value in vars(plan_priors).items()
        if name.startswith("PRIOR_") and isinstance(value, str)
    }

    assert set(_priors()) == in_code


def test_each_entry_carries_the_evidence_label_the_code_reports():
    evidence = _evidence_in_code()

    assert set(evidence) == set(_priors())
    assert {name: entry["evidence"] for name, entry in _priors().items()} == evidence


def test_every_source_is_listed_in_sources_md():
    years = _bibliography_years()
    missing = [
        f"{name}: {doi}"
        for name, entry in _priors().items()
        for doi in entry["sources"]
        if doi.lower() not in years
    ]

    assert not missing, f"not in sources.md: {missing}"


@pytest.mark.parametrize("name", sorted(_priors()))
def test_newest_is_the_year_of_the_newest_source(name):
    """The search starts after it, so a stale year would re-find a known paper."""
    entry = _priors()[name]
    years = _bibliography_years()
    if entry["sources"]:
        assert entry["newest"] == max(years[doi.lower()] for doi in entry["sources"])
    elif entry["query"]:
        assert isinstance(entry["newest"], int) and 2000 <= entry["newest"] <= 2100
    else:
        assert entry["newest"] is None


@pytest.mark.parametrize("name", sorted(_priors()))
def test_only_what_the_athlete_states_goes_unsearched(name):
    """A stated limit is no science question; everything else is searched."""
    entry = _priors()[name]
    stated = entry["evidence"] == plan_priors.EVIDENCE_ATHLETE

    assert (entry["query"] is None) == stated
    if stated:
        assert entry["sources"] == []


@pytest.mark.parametrize("name", sorted(_priors()))
def test_a_query_is_balanced_and_names_its_fields(name):
    query = _priors()[name]["query"]
    if query is None:
        return
    assert query.count("(") == query.count(")")
    assert query.count('"') % 2 == 0
    assert re.search(r"\b(?:TITLE|TITLE_ABS|ABSTRACT):", query)
    # The publication type and date are the checker's to add, once for all.
    assert "PUB_TYPE" not in query and "FIRST_PDATE" not in query


def test_each_entry_states_its_rule():
    assert all(entry["rule"].strip() for entry in _priors().values())


def test_the_dois_are_written_as_bare_dois():
    """No ``doi:`` prefix or URL: the checker compares them with Europe PMC's."""
    for entry in _priors().values():
        for doi in entry["sources"]:
            assert re.fullmatch(r"10\.\d{4,9}/\S+", doi), doi


def test_the_clearance_cites_its_sources_in_the_code():
    """The ESC 2020 guideline and the ACSM screening consensus (ai-trainer-ops#384,
    the owner's "such für beides quellen" of 2026-12-15)."""
    code = Path(plan_priors.__file__).read_text(encoding="utf-8")
    sources = _priors()[plan_priors.PRIOR_CLEARANCE]["sources"]

    assert sources == ["10.1093/eurheartj/ehaa605", "10.1249/MSS.0000000000000664"]
    assert all(f"doi:{doi}" in code for doi in sources)


def test_joint_pain_is_practice_and_cites_nothing():
    """The search of 2026-12-15 found no consensus, guideline or review behind
    the cadence rule, so it is labelled practice rather than given a source
    that does not say it (ai-trainer-ops#384)."""
    entry = _priors()[plan_priors.PRIOR_INJURY]

    assert entry["evidence"] == plan_priors.EVIDENCE_PRACTICE == "practice"
    assert entry["sources"] == []
    assert entry["query"]


def test_the_illness_search_leaves_out_surgical_return_to_sport():
    """The words "infection" and "return to sport" also match orthopaedic papers (ACL
    graft, open fracture, Achilles repair): 4 of the 22 hits of a dry run on the
    review's window (ai-trainer-ops#387). The search names illness, viral infections and the
    heart after them, not a bare infection, and leaves surgical titles out."""
    for name in (plan_priors.PRIOR_ILLNESS, plan_priors.PRIOR_FEVER):
        query = _priors()[name]["query"]
        topic = re.match(r"TITLE_ABS:\(([^)]*)\)", query)
        assert topic and set(topic.group(1).split(" OR ")) == {
            "illness",
            "respiratory",
            "viral",
            "fever",
            '"COVID-19"',
            '"SARS-CoV-2"',
            "myocarditis",
        }
        excluded = re.search(r"AND NOT TITLE:\(([^)]*)\)", query)
        assert excluded and set(excluded.group(1).split(" OR ")) == {
            "fracture",
            "ligament",
            "tendon",
            "reconstruction",
            "surgery",
            "surgical",
            "arthroplasty",
            "graft",
            "concussion",
            "transmission",
        }


def test_the_back_to_back_search_ties_consecutive_days_to_training():
    """A bare "consecutive days" found beetroot-juice and heat-acclimatisation
    papers (ai-trainer-ops#387)."""
    query = _priors()[plan_priors.PRIOR_BACK_TO_BACK]["query"]

    assert '"consecutive days"' not in query
    assert '"consecutive days of training"' in query
    assert '"consecutive training days"' in query
