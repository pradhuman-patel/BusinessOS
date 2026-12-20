"""Reconcile lender statements independently of bank activity and ledger postings."""
from babel.numbers import get_currency_precision

from banking import minor, parse_date

PARTS = ("principal", "interest", "escrow", "late charge")
FIELDS = ("amount", *PARTS, "balance")


def calculate(headers, items, currency):
    keys = [h.strip().lower() for h in headers]
    for key in ("date", "type", *FIELDS):
        if keys.count(key) != 1:
            raise ValueError(f"Expected one {key.title()} column in the loan export.")
    precision = get_currency_precision(currency)
    events = []
    dates = set()
    for item in items:
        try:
            row = dict(zip(keys, item["cells"], strict=True))
            day = parse_date(row["date"], False)
            if day in dates:
                raise ValueError("Multiple entries on this date. Verify their order and check for duplicates.")
            dates.add(day)
            values = {k: minor(row[k], precision) for k in FIELDS}
            kind = row["type"].lower()
            if values["balance"] < 0:
                raise ValueError("Negative principal balance")
            if kind == "payment":
                if values["amount"] <= 0 or any(values[k] < 0 for k in PARTS):
                    raise ValueError("Expected a positive payment and nonnegative components")
                if sum(values[k] for k in PARTS) != values["amount"]:
                    raise ValueError("Principal, interest, escrow and late charges must equal the payment")
                values["assessed"] = 0
            elif kind == "misc. fee assessment":
                amount = values["amount"]
                if amount >= 0 or values["principal"] not in (0, amount) or any(values[k] for k in PARTS[1:]):
                    raise ValueError("Unrecognized fee split")
                values.update(amount=0, principal=0, assessed=-amount)
            else:
                raise ValueError("Unsupported loan entry type")
            events.append((day, item["position"], values))
        except ValueError as exc:
            raise ValueError(f"Row {item['position']} · {exc}") from exc

    events.sort()
    first = events[0][2]
    if first["assessed"]:
        raise ValueError("Include the payment before the first fee to verify its balance.")
    starting = balance = first["balance"] + first["principal"]
    periods = {}
    for day, position, values in events:
        balance -= values["principal"]
        if balance != values["balance"]:
            raise ValueError(f"Row {position} · Principal does not reconcile with the previous balance. Check for missing or repeated rows.")
        for period in ("Total", day[:4]):
            totals = periods.setdefault(period, dict.fromkeys(("payments", *FIELDS[:-1], "assessed"), 0))
            totals["payments"] += int(values["amount"] > 0)
            for key in (*FIELDS[:-1], "assessed"):
                totals[key] += values[key]
    return dict(currency=currency, start=events[0][0], end=events[-1][0],
                starting=str(starting), balance=str(balance),
                periods=[dict(period=p, **{k: str(v) for k, v in totals.items()})
                         for p, totals in periods.items()])
