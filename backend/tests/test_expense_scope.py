from types import SimpleNamespace

from app.services.multi_session import expense_check

COFFEE_JAN = "I paid $3 for coffee in January."
COFFEE_FEB = "I paid $4 for coffee in February."
LUNCH_MAR = "I paid $9 for lunch in March."
QUESTION = "How much did I pay in total for coffee?"


def payment(text, *, confirmed=True):
    return {"atom": SimpleNamespace(
        content=text, source_quote=text, memory_type="EVENT", is_confirmed=confirmed,
    )}


def test_unrelated_payment_is_ignored_for_requested_total():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB), payment(LUNCH_MAR)]
    assert expense_check(QUESTION, rows) == "Listed payments: 3 + 4 = $7"


def test_missing_requested_evidence_abstains():
    assert not expense_check(QUESTION, [payment(LUNCH_MAR)])


def test_multiple_requested_targets_do_not_yield_partial_total():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB)]
    assert not expense_check("How much did I pay in total for coffee and lunch?", rows)


def test_duplicate_month_requested_payment_abstains():
    rows = [payment(COFFEE_JAN), payment("I paid $5 for coffee in January."), payment(LUNCH_MAR)]
    assert not expense_check(QUESTION, rows)


def test_mixed_currency_requested_payments_abstain():
    rows = [payment(COFFEE_JAN), payment("I paid €4 for coffee in February."), payment(LUNCH_MAR)]
    assert not expense_check(QUESTION, rows)


def test_unrelated_unconfirmed_payment_is_ignored():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB), payment(LUNCH_MAR, confirmed=False)]
    assert expense_check(QUESTION, rows) == "Listed payments: 3 + 4 = $7"


def test_unrelated_duplicate_month_and_currency_are_ignored():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB), payment("I paid €9 for lunch in January.")]
    assert expense_check(QUESTION, rows) == "Listed payments: 3 + 4 = $7"


def test_unconfirmed_requested_payment_abstains():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB, confirmed=False), payment(LUNCH_MAR)]
    assert not expense_check(QUESTION, rows)


def test_malformed_requested_payment_abstains():
    rows = [payment(COFFEE_JAN), payment("I paid $4 for coffee.")]
    assert not expense_check(QUESTION, rows)


def test_related_purchase_may_be_in_scope():
    rows = [payment(COFFEE_JAN), payment(COFFEE_FEB),
            payment("I paid $5 for iced coffee in March.")]
    assert not expense_check(QUESTION, rows)
