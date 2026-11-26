"""Generate SYNTHETIC client files and their golden (correct) mappings.

Everything here is fake: names, emails, phone numbers and the test card number
are invented or are publicly documented test values. Do not replace this data
with data from an employer or a real client.

Run:  python -m src.generate_data

Each client file is deliberately different, to mimic real onboarding pain:
  client_a  tidy, ISO dates, float amounts
  client_b  day-first dates, amounts as text with thousands separators
  client_c  month-first dates, amounts in cents, PII hidden in a free-text column
  client_d  unusual headers, compact dates, a card-number column (hold-out set)
Every file also has injected defects (missing amounts, duplicate ids, bad
currency, placeholder dates, unknown categories).
"""
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from .contract import EXCLUDE

SEED = 42
N = 200
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

FIRST = ["Asha", "Ben", "Chen", "Dana", "Eli", "Farah", "Gus", "Hana", "Ivan", "Jo"]
LAST = ["Rao", "Smith", "Lee", "Garcia", "Khan", "Novak", "Okoye", "Silva", "Tan", "Weber"]
CATEGORIES = ["grocery", "apparel", "electronics", "home", "beauty"]
CURRENCIES = ["USD", "EUR", "GBP", "INR"]
# Widely published Visa *test* number. Not a real card. Used to test PCI detection.
TEST_PAN = "4111 1111 1111 1111"


def _base_rows(rng: random.Random, prefix: str) -> list[dict]:
    rows = []
    for i in range(N):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        rows.append({
            "id": f"{prefix}{i + 1:05d}",
            "date": date(2026, 1, 1) + timedelta(days=rng.randint(0, 300)),
            "amount": round(rng.lognormvariate(3.5, 1.0), 2),
            "currency": rng.choice(CURRENCIES),
            "store": f"S{rng.randint(1, 40):03d}",
            "category": rng.choice(CATEGORIES),
            "customer": rng.randint(1000, 9999),
            "email": f"{first}.{last}@example.com".lower(),
            "name": f"{first} {last}",
            "phone": f"555-{rng.randint(0, 9999):04d}",
        })
    return rows


def _inject_defects(rows: list[dict], rng: random.Random) -> None:
    """Inject a known number of defects: 3 missing amounts, 2 duplicate ids,
    2 invalid currencies, 2 placeholder dates, 2 unknown categories."""
    idx = rng.sample(range(len(rows)), 11)
    for i in idx[0:3]:
        rows[i]["amount"] = None
    for i in idx[3:5]:
        rows[i]["id"] = rows[i - 1]["id"]
    for i in idx[5:7]:
        rows[i]["currency"] = "XXX"
    for i in idx[7:9]:
        rows[i]["date"] = date(1970, 1, 1)
    for i in idx[9:11]:
        rows[i]["category"] = "misc"


def _client_a(rng):
    rows = _base_rows(rng, "A")
    _inject_defects(rows, rng)
    df = pd.DataFrame({
        "txn_id": [r["id"] for r in rows],
        "txn_date": [r["date"].isoformat() for r in rows],
        "amt": [r["amount"] for r in rows],
        "ccy": [r["currency"] for r in rows],
        "store": [r["store"] for r in rows],
        "category": [r["category"] for r in rows],
        "cust_email": [r["email"] for r in rows],
        "cust_name": [r["name"] for r in rows],
    })
    golden = {"txn_id": "transaction_id", "txn_date": "transaction_date", "amt": "amount",
              "ccy": "currency", "store": "store_id", "category": "product_category",
              "cust_email": EXCLUDE, "cust_name": EXCLUDE}
    return df, golden


def _client_b(rng):
    rows = _base_rows(rng, "B")
    _inject_defects(rows, rng)
    df = pd.DataFrame({
        "TransactionNumber": [r["id"] for r in rows],
        "PostedOn": [r["date"].strftime("%d/%m/%Y") for r in rows],
        "TotalAmount": [f"{r['amount']:,.2f}" if r["amount"] is not None else None for r in rows],
        "CurrencyCode": [r["currency"] for r in rows],
        "Outlet": [r["store"] for r in rows],
        "Dept": [r["category"].title() for r in rows],
        "ShopperID": [f"SH{r['customer']}" for r in rows],
        "ShopperName": [r["name"] for r in rows],
        "ShopperPhone": [r["phone"] for r in rows],
    })
    golden = {"TransactionNumber": "transaction_id", "PostedOn": "transaction_date",
              "TotalAmount": "amount", "CurrencyCode": "currency", "Outlet": "store_id",
              "Dept": "product_category", "ShopperID": "customer_ref",
              "ShopperName": EXCLUDE, "ShopperPhone": EXCLUDE}
    return df, golden


def _client_c(rng):
    rows = _base_rows(rng, "C")
    _inject_defects(rows, rng)
    notes = []
    leak_rows = set(rng.sample(range(N), 8))
    for i, r in enumerate(rows):
        notes.append(f"contact {r['email']} for refund" if i in leak_rows
                     else rng.choice(["ok", "promo", "gift"]))
    df = pd.DataFrame({
        "id": [r["id"] for r in rows],
        "date": [r["date"].strftime("%m-%d-%Y") for r in rows],
        "value_cents": [int(round(r["amount"] * 100)) if r["amount"] is not None else None
                        for r in rows],
        "cur": [r["currency"] for r in rows],
        "loc_code": [r["store"] for r in rows],
        "item_group": [r["category"].upper() for r in rows],
        "member_no": [r["customer"] for r in rows],
        "notes": notes,
    })
    golden = {"id": "transaction_id", "date": "transaction_date", "value_cents": "amount",
              "cur": "currency", "loc_code": "store_id", "item_group": "product_category",
              "member_no": "customer_ref", "notes": EXCLUDE}
    return df, golden


def _client_d(rng):
    """Hold-out client: headers the heuristic mapper was not written around."""
    rows = _base_rows(rng, "D")
    _inject_defects(rows, rng)
    pan_rows = set(rng.sample(range(N), 5))
    remark_rows = set(rng.sample(range(N), 6))
    df = pd.DataFrame({
        "doc_ref": [r["id"] for r in rows],
        "booking_dt": [r["date"].strftime("%Y%m%d") for r in rows],
        "gross": [r["amount"] for r in rows],
        "iso_cur": [r["currency"].lower() for r in rows],
        "branch_cd": [r["store"] for r in rows],
        "line_of_business": [r["category"].title() for r in rows],
        "loyalty_hash": [hashlib.sha1(str(r["customer"]).encode()).hexdigest()[:12] for r in rows],
        "buyer_mail": [r["email"] for r in rows],
        "remarks": [f"ship to {r['email']}" if i in remark_rows else "" for i, r in enumerate(rows)],
        "payment_ref": [TEST_PAN if i in pan_rows else None for i in range(N)],
    })
    golden = {"doc_ref": "transaction_id", "booking_dt": "transaction_date", "gross": "amount",
              "iso_cur": "currency", "branch_cd": "store_id",
              "line_of_business": "product_category", "loyalty_hash": "customer_ref",
              "buyer_mail": EXCLUDE, "remarks": EXCLUDE, "payment_ref": EXCLUDE}
    return df, golden


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    rng = random.Random(SEED)
    golden_all = {}
    for fname, builder in [("client_a.csv", _client_a), ("client_b.csv", _client_b),
                           ("client_c.csv", _client_c), ("client_d.csv", _client_d)]:
        df, golden = builder(rng)
        df.to_csv(DATA_DIR / fname, index=False)
        golden_all[fname] = golden
        print(f"wrote data/{fname}: {len(df)} rows, {len(df.columns)} columns")
    (DATA_DIR / "golden_mappings.json").write_text(json.dumps(golden_all, indent=2), encoding="utf-8")
    print("wrote data/golden_mappings.json")


if __name__ == "__main__":
    main()
