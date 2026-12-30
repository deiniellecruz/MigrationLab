"""Saleor scores accept Saleor reviews only. Synthetic run folders only."""
import json

import pytest
from review_records import call, solo_run, write

from migproto import evals

MODEL = "qwen3.8-27b"


def scenario(app_id):
    return {"kind": "scenario", "scenario": "rename-note", "app_id": app_id}


@pytest.mark.parametrize("events, summary", [
    ([scenario("tickets")], None),
    ([], {"verdict": "PASS", "app_id": "tickets"}),
    ([scenario("saleor")], {"verdict": "PASS", "app_id": "tickets"}),   # contradiction: refused
])
def test_another_application_is_refused_and_skipped(tmp_path, events, summary):
    run = write(tmp_path, {"transcript-planner-1.json": [call()]}, events, summary)
    review = evals.read_review(run)
    assert review["app_id"] == "tickets"
    with pytest.raises(ValueError, match="'tickets' cannot be scored as a Saleor review"):
        evals.score(review)
    assert evals.reviews(tmp_path, MODEL) == []


def test_saleor_and_older_reviews_score_as_before(tmp_path):
    old = evals.read_review(solo_run(tmp_path))
    assert old["app_id"] is None   # not recorded, not guessed
    assert evals.score(old)["passed"] is True
    write(tmp_path, {"transcript-planner-1.json": [call()]}, [scenario("saleor")],
          {"verdict": "PASS"}, run_id="20261225-000001-agent-loop-llm")
    found = evals.reviews(tmp_path, MODEL)
    assert [r["app_id"] for r in found] == [None, "saleor"]
    assert evals.score(found[1])["passed"] is True


def test_a_review_dict_without_the_field_still_scores(tmp_path):
    review = evals.read_review(solo_run(tmp_path))
    before = evals.score(review)
    del review["app_id"]
    assert evals.score(review) == before


def test_reading_does_not_write_to_the_run(tmp_path):
    run = solo_run(tmp_path)
    before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
    evals.score(evals.read_review(run))
    assert {p: p.read_bytes() for p in run.rglob("*") if p.is_file()} == before
    assert json.loads((run / "summary.json").read_text())["verdict"] == "PASS"
