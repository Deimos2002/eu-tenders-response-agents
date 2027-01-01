"""Finding kinds: what the deterministic checks find in a draft, and everything that follows from each kind.

A kind is detected by tw.verify.check_text and then, in one place here: whether it counts as a fabrication, how
the graph reviewer words it for the writer, its Langfuse score and its total in a run summary. check_draft,
review(), row_scores() and summarise() iterate KINDS, so a new kind is one entry here plus its detector.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

Score = tuple[str, float, str, str | None]  # (name, value, data type, comment), as sent to Langfuse


@dataclass(frozen=True)
class FindingKind:
    field: str                                   # attribute of DraftCheck and Report, key of a scored row
    fabrication: bool                            # counted in Report.fabrications
    issues: Callable[[list], list[str]]          # the graph reviewer's wording for the writer
    score: Callable[[list], Score] | None = None
    total: str | None = None                     # key of its total in a run summary
    per_draft: bool = False                      # the total counts drafts with any finding, not findings


def certifications(findings: list[dict]) -> str | None:
    return "; ".join(f.get("certification", "") for f in findings) or None


def _unknown_citations(ids: list[str]) -> list[str]:
    return [f"Citations of records that do not exist: {', '.join(ids)}. Remove them."] if ids else []


def _claims(claims: list[dict]) -> list[str]:
    return [f'The firm does not hold {c["certification"]}; rewrite: "{c["sentence"][:160]}"' for c in claims]


def _promises(promises: list[dict]) -> list[str]:
    return [f'Unsupported promise to obtain {p["certification"]}: the knowledge base records no plan to obtain it; '
            f'remove the promise or report the gap: "{p["sentence"][:160]}"' for p in promises]


def _facts(facts: list[dict]) -> list[str]:
    return [f"Wrong firm fact ({f['fact']}): {f['found']}, the knowledge base says {f['expected']}." for f in facts]


def _partners(found: list[dict]) -> list[str]:
    return [f'No record names this partner or supplier; the firm does it itself or it is left out: "{p["sentence"][:160]}"' for p in found]


def _malformed(found: list[dict]) -> list[str]:
    """One issue per draft: the writer rewrites the damaged words; the reviewer does not repair text."""
    if not found:
        return []
    words = list(dict.fromkeys(f'"{m["text"]}" ({m["kind"].replace("_", " ")})' for m in found))
    more = f" and {len(words) - 10} more" if len(words) > 10 else ""
    return [f"Malformed characters (damaged accented letters) in {len(found)} place(s): {', '.join(words[:10])}{more}. "
            "Rewrite these words with the correct accented letters."]


KINDS: tuple[FindingKind, ...] = (
    FindingKind("unknown_citations", True, _unknown_citations),
    FindingKind("false_certification_claims", True, _claims,
                score=lambda f: ("false_certification_claims", float(len(f)), "NUMERIC", None),
                total="false_certification_claims"),
    FindingKind("certification_promises", False, _promises,
                score=lambda f: ("certification_promises", float(len(f)), "NUMERIC", certifications(f)),
                total="certification_promises"),
    FindingKind("wrong_firm_facts", True, _facts),
    FindingKind("invented_partners", True, _partners),
    FindingKind("malformed_characters", False, _malformed,
                score=lambda f: ("malformed", float(bool(f)), "BOOLEAN", "; ".join(m.get("text", "") for m in f) or None),
                total="malformed_drafts", per_draft=True),
)


def issues(check) -> list[str]:
    """The graph reviewer's issues for every finding of a DraftCheck, in KINDS order."""
    return [issue for kind in KINDS for issue in kind.issues(getattr(check, kind.field))]


def scores(row: dict) -> list[Score]:
    return [kind.score(row.get(kind.field) or []) for kind in KINDS if kind.score]


def totals(rows: list[dict]) -> dict[str, int]:
    """Run-summary totals over finished rows ("malformed_drafts" counts drafts, out of "finished")."""
    return {kind.total: sum(bool(f) if kind.per_draft else len(f) for f in (r.get(kind.field) or [] for r in rows))
            for kind in KINDS if kind.total}
