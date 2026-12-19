import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import create_app
from ledger import Entry, Line, Posting, MAX_UNITS
from test_backend import sample

DAY = date(2025, 1, 2)
LINES = [("supplies", "debit", 1001), ("fees", "debit", 2), ("card", "credit", 1003)]


@pytest.fixture
def books(tmp_path):
    path = tmp_path / "books.db"
    app = create_app(path)
    client = TestClient(app)
    hotel = client.put("/api/profile", json=sample).json()["id"]
    endpoint = f"/api/accounts/{uuid4()}"
    card = client.put(endpoint, json={"name": "Example", "kind": "Credit card"}).json()
    ledger = app.state.ledger
    ledger.register(hotel, "card", "liability", card["id"])
    ledger.register(hotel, "supplies", "expense")
    ledger.register(hotel, "fees", "expense")
    return ledger, hotel, client, endpoint


def entry(hotel, lines=LINES, **changes):
    fields = dict(hotel_id=hotel, source="manual:1", actor="reviewer", description="Test",
                  currency="USD", effective_date=DAY)
    return Entry(**(fields | changes), lines=[Line(code=c, side=s, units=u) for c, s, u in lines])


def correction(hotel, source="adjustment:1", **changes):
    return Posting(**entry(hotel, source=source, description="Entered twice",
                           **changes).model_dump(exclude={"lines"}))


def test_atomic_retry_reversal_and_history(books):
    ledger, hotel, client, endpoint = books
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(ledger.post, [entry(hotel)] * 3))
    assert len(set(ids)) == 1
    with pytest.raises(ValueError, match="Source"):
        ledger.post(entry(hotel, description="changed"))
    ledger = create_app(ledger.path).state.ledger
    original = ledger.history(hotel)[0]
    assert original["lines"] == entry(hotel).lines
    assert ledger.movement(hotel, DAY - timedelta(days=1))["minor_units"] == {}
    assert ledger.movement(hotel, DAY) == {
        "currency": "USD", "minor_units": {"supplies": 1001, "fees": 2, "card": 1003}}
    card = dict(name="Example", kind="Credit card", archived=True, version=1)
    assert client.put(endpoint, json=card).status_code == 200
    with pytest.raises(ValueError, match="archived"):
        ledger.post(entry(hotel, source="manual:2"))
    reason = correction(hotel, effective_date=DAY + timedelta(days=1))
    reverse_id = ledger.reverse(ids[0], reason)
    assert ledger.reverse(ids[0], reason) == reverse_id
    assert ledger.history(hotel)[0] == original
    assert ledger.history(hotel)[1]["reversal_of"] == ids[0]
    assert ledger.movement(hotel, DAY)["minor_units"]["card"] == 1003
    assert set(ledger.movement(hotel, reason.effective_date)["minor_units"].values()) == {0}
    with pytest.raises(ValueError, match="already reversed"):
        ledger.reverse(ids[0], correction(hotel, source="adjustment:2"))
    with pytest.raises(ValueError):
        ledger.reverse(reverse_id, correction(hotel, source="adjustment:3", effective_date=reason.effective_date))


@pytest.mark.parametrize("bad", [0, -1, True, 0.1, 1.0, "100", MAX_UNITS + 1])
def test_integer_minor_units_only(bad):
    with pytest.raises(ValueError):
        Line(code="test", side="debit", units=bad)


def test_posting_rules(books):
    ledger, hotel, client, endpoint = books
    for lines in [[], LINES[:1], LINES[1:], [("card", "debit", 1003), LINES[-1]],
                  LINES[:2] + [("missing", "credit", 1003)]]:
        with pytest.raises(ValueError):
            ledger.post(entry(hotel, lines))
    for changes in [dict(currency="CAD"), dict(hotel_id="other"), dict(source=" "),
                    dict(effective_date=date(2020, 1, 1))]:
        with pytest.raises(ValueError):
            ledger.post(entry(hotel, **changes))
    assert not ledger.history(hotel)
    with sqlite3.connect(ledger.path) as db:
        assert db.execute("SELECT count(*) FROM journal_line").fetchone() == (0,)
    with pytest.raises(ValueError):
        ledger.register(hotel, "bad", "asset", endpoint.split("/")[-1])
    ledger.post(entry(hotel))
    assert client.put(endpoint, json=dict(name="Example", kind="Cash", version=1)).status_code == 409
    for change in [dict(currency="EUR"), dict(start_date="2026-01-01")]:
        assert client.put("/api/profile", json=sample | change).status_code == 409
    assert client.put("/api/profile", json=sample | dict(rooms=45)).status_code == 200


def test_sealed_entries(books):
    ledger, hotel, *_ = books
    identifier = ledger.post(entry(hotel))
    with sqlite3.connect(ledger.path) as db:
        for statement in ["DELETE FROM journal", "UPDATE journal_line SET units=3",
                          "DELETE FROM journal_line", "UPDATE journal SET actor='other'",
                          "UPDATE ledger_account SET class='expense'"]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO journal_line VALUES(?,?,5,'fees','credit',1)", (hotel, identifier))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("""INSERT INTO journal VALUES(?, 'bad', '2025-01-01','USD','s','a','d',NULL,'t')""",
                       (hotel,))


def test_large_amounts(books):
    ledger, hotel, *_ = books
    ledger.register(hotel, "bank", "asset")
    ledger.register(hotel, "sales", "income")
    amount = 2**53 + 1
    ledger.post(entry(hotel, [("bank", "debit", amount), ("sales", "credit", amount)]))
    assert ledger.movement(hotel, DAY)["minor_units"] == {"bank": amount, "sales": amount}


def test_property_scope_and_currency(tmp_path):
    ledgers = []
    for name, currency in [("First", "USD"), ("Second", "CAD")]:
        app = create_app(tmp_path / name)
        client = TestClient(app)
        hotel = client.put("/api/profile", json=dict(sample, name=name, currency=currency)).json()["id"]
        ledger = app.state.ledger
        ledger.register(hotel, "cash", "asset")
        ledger.register(hotel, "equity", "equity")
        ledgers.append((ledger, hotel))
    first, first_id = ledgers[0]
    second, second_id = ledgers[1]
    lines = [("cash", "debit", 1), ("equity", "credit", 1)]
    posted = first.post(entry(first_id, lines))
    with pytest.raises(ValueError, match="Unknown hotel"):
        second.post(entry(first_id, lines))
    with pytest.raises(ValueError, match="currency"):
        second.post(entry(second_id, lines))
    with pytest.raises(ValueError, match="Original"):
        second.reverse(posted, correction(second_id, currency="CAD"))
    with pytest.raises(ValueError, match="Active"):
        second.register(second_id, "foreign", "asset", str(uuid4()))
    assert not second.history(second_id)
    second.post(entry(second_id, lines, currency="CAD"))
    assert second.movement(second_id, DAY)["currency"] == "CAD"
