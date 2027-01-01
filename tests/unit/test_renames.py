import pytest

from driftguard.infer import infer
from driftguard.renames import match_renames, name_similarity, tokens


def fields(**values):
    return {k: infer([v]) for k, v in values.items()}


def pairs(old, new):
    return [(r.old, r.new) for r in match_renames(old, new)]


def test_tokens_understand_every_casing_style():
    assert tokens("billingAddress") == tokens("billing_address") == tokens("billing-address")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (fields(user_id=101), fields(id=101)),
        (fields(userName="r"), fields(user_name="r")),
        (fields(cost=99.5), fields(price=99.5)),  # unrelated names, identical value
        (fields(address={"city": "x", "zip": "1"}), fields(location={"city": "y", "zip": "2"})),
    ],
    ids=["shortened", "casing", "same-value", "same-structure"],
)
def test_recognises_renames(old, new):
    assert pairs(old, new) == [(next(iter(old)), next(iter(new)))]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (fields(email="a@b.com"), fields(age=31)),
        (fields(email="a@b.com"), fields(nickname="ravi")),
        (fields(user_id=101), fields(user_id_hash="9f2c")),
    ],
    ids=["different-type", "different-meaning", "type-changed"],
)
def test_does_not_invent_renames(old, new):
    assert pairs(old, new) == []


def test_each_field_is_used_once_and_the_best_match_wins():
    old = fields(user_id=7)
    new = fields(id=7, uid=99)
    assert pairs(old, new) == [("user_id", "id")]


def test_identical_token_sets_score_full_marks():
    assert name_similarity("createdAt", "created_at") == 1.0
