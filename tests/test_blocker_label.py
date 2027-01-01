"""Bid/no-go blockers in the words of the tender list."""
import pytest

from tw.qualify import blocker_label


@pytest.mark.parametrize(("kind", "detail", "label"), [
    ("certification", "The firm does not hold HDS (Hébergeur de Données de Santé).", "HDS"),
    ("requirement", "KB explicitly states the firm does not operate a 24/7 SOC.", "24/7 security operations centre"),
    ("turnover", "A minimum turnover of 40,000,000 EUR is above the firm's revenue.", "Higher turnover"),
    ("references", "5 references asked, the firm has 3.", "More references"),
    ("requirement", "No record in the knowledge base meets it.", "Other requirement"),
])
def test_blocker_label(kind, detail, label):
    assert blocker_label({"req_id": "R-09", "kind": kind, "detail": detail}) == label