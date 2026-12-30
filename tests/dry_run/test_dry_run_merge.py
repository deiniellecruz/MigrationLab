"""The dry run of the merge-duplicates case: facts and forced changes."""

import pytest


pytestmark = pytest.mark.seed


@pytest.mark.parametrize("name", ["sweep", "redirect"])
def test_good_plans_stay_clean(dry, name):
    report = dry("merge-duplicates", name)
    assert (report["first_error"], report["flags"]) == (None, [])
    assert report["race"]["interrupted"] is True


@pytest.mark.parametrize("name, text", [
    ("delete-without-moving", "not as the change asks"),
    ("forgets-gift-cards", "giftcard"),
    ("counts-twice", "order count"),
    ("deletes-at-once", "could not be saved"),
    ("keeps-one-note", "note"),
    ("rule-before-lowercase", "cannot sign up"),
])
def test_bad_plans_are_flagged(dry, name, text):
    report = dry("merge-duplicates", name)
    assert report["first_error"] is None
    assert any(text in f for f in report["flags"]), report["flags"]


@pytest.mark.parametrize("name, stage", [("shared-address", "merge"), ("merge-once-rule-later", "finish")])
def test_failing_sql_is_reported(dry, name, stage):
    assert dry("merge-duplicates", name)["first_error"]["stage"] == stage
