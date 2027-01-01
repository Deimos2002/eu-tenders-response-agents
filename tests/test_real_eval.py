"""The numbers quoted for real tenders come from the published runs, and the runner takes the graph's own decision."""
import asyncio
import hashlib
import json

from tests.test_m2 import TID, scripted_model
from tw.agents.multi import Usage
from tw.evals import real
from tw.evals.run import load_gold
from tw.mcp_servers import tenders


def published(version: str, *sets: str) -> dict:
    rows, gold = {}, {}
    for name in sets:
        rows |= json.loads((real.RUNS / version / f"{name}.json").read_text(encoding="utf-8"))
        gold |= real.labels(name)
    return real.score(rows, gold)


def test_the_published_numbers_are_those_of_the_readme():
    every = published("acdb164", "french", "eu", "blind-1", "blind-2")
    assert (every["tenders"], every["work_right"], every["alone_right"], every["alone_of"], every["always_no"]) == (40, 36, 34, 39, 26)
    assert every["wrong_bids"] == [] and len(every["wrong_refusals"]) == 5 and every["can_bid"] == 13
    first, second = published("4ebf164", "blind-1"), published("acdb164", "blind-2")
    assert (first["work_right"], first["alone_right"], first["always_no"]) == (6, 9, 7)
    assert (second["work_right"], second["alone_right"], second["always_no"]) == (9, 7, 5)


def test_the_labels_of_the_blind_sets_are_the_ones_that_were_hashed():
    page = (real.ROOT / "docs" / "08-real-tenders.md").read_text(encoding="utf-8")
    for name in ("blind-1", "blind-2"):
        assert hashlib.sha256((real.LABELS / f"{name}.json").read_bytes()).hexdigest() in page


def test_a_tender_is_decided_by_the_graph_and_nothing_is_drafted():
    llm, seen = scripted_model(load_gold(TID))
    state = asyncio.run(real.decide(llm, tenders.get_specification(TID)["text"], Usage()))
    got = real.row(state, {"decides": ["SecNumCloud", "ISO"]})
    assert seen["writer"] == 0 and got["work"] == "core"
    assert got["alone"] is (not got["blockers"]) and got["named"] is bool(got["blockers"])