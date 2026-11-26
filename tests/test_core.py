import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from src import audit, mapper, pipeline, quality
from src.contract import EXCLUDE, UNMAPPED, load_contract
from src.evaluate import evaluate_client
from src.pii import detect_pii, looks_like_card_number, mask_value, tokenize
from src.profile import profile_column, profile_dataframe, shareable_view
from src.transforms import infer_date_format, to_number

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = load_contract()


@pytest.fixture(scope="session", autouse=True)
def generated_data():
    from src import generate_data
    generate_data.main()


# ---------- pii / pci ----------
def test_tokenize_camel_and_snake():
    assert tokenize("ShopperID") == ["shopper", "id"]
    assert tokenize("txn_id") == ["txn", "id"]


def test_pii_by_name_and_value():
    assert detect_pii("cust_email", pd.Series(["x"]))
    assert detect_pii("notes", pd.Series(["ok", "mail me at a@b.com"]))
    assert not detect_pii("store", pd.Series(["S001", "S002"]))


def test_card_number_detection_uses_luhn():
    assert looks_like_card_number("4111 1111 1111 1111")       # published test number
    assert not looks_like_card_number("4111 1111 1111 1112")   # fails Luhn
    assert detect_pii("payment_ref", pd.Series(["4111 1111 1111 1111"]))


def test_mask_value_hides_content():
    assert mask_value("Ab-1234") == "Aa-9999"


# ---------- transforms ----------
def test_date_format_inference():
    assert infer_date_format(["2026-03-14"])[0] == "iso"
    assert infer_date_format(["25/03/2026", "01/04/2026"])[0] == "dmy"
    assert infer_date_format(["03-25-2026", "04-01-2026"])[0] == "mdy"
    assert infer_date_format(["20260314"])[0] == "compact"
    assert infer_date_format(["04/05/2026", "06/07/2026"])[0] == "ambiguous"
    assert infer_date_format(["hello"])[0] == "unknown"


def test_to_number_strips_separators():
    out = to_number(pd.Series(["1,234.50", "12", None, "abc"]))
    assert out.iloc[0] == 1234.5 and out.iloc[1] == 12
    assert pd.isna(out.iloc[2]) and pd.isna(out.iloc[3])


# ---------- privacy of what is shared with the LLM ----------
def test_llm_prompt_contains_no_raw_values():
    df = pd.read_csv(ROOT / "data" / "client_d.csv")
    prompt = mapper.build_llm_prompt(profile_dataframe(df), CONTRACT)
    for secret in ["4111", "@example.com", df["buyer_mail"].iloc[0], df["doc_ref"].iloc[0]]:
        assert secret not in prompt


def test_sensitive_column_view_has_no_values():
    p = profile_column("buyer_mail", pd.Series(["a.b@example.com"] * 3))
    assert "value_domain" not in shareable_view(p) and "value_shapes" not in shareable_view(p)


# ---------- mapper guardrails ----------
def test_policy_forces_exclude_even_if_llm_maps_pii():
    df = pd.read_csv(ROOT / "data" / "client_a.csv")
    profiles = profile_dataframe(df)
    bad_reply = json.dumps([{"source": "cust_email", "target": "customer_ref",
                             "confidence": 0.99, "rationale": "looks like a customer id"}])
    stub = SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(content=[SimpleNamespace(text=bad_reply)])))
    out = {p["source"]: p for p in mapper.propose_mapping_llm(profiles, CONTRACT, client=stub)}
    assert out["cust_email"]["target"] == EXCLUDE


def test_llm_reply_with_invented_columns_and_duplicates_is_sanitised():
    df = pd.read_csv(ROOT / "data" / "client_a.csv")
    profiles = profile_dataframe(df)
    reply = json.dumps([
        {"source": "txn_id", "target": "transaction_id", "confidence": 0.9, "rationale": "x"},
        {"source": "store", "target": "transaction_id", "confidence": 0.9, "rationale": "dup"},
        {"source": "ghost_column", "target": "amount", "confidence": 1, "rationale": "invented"},
        {"source": "amt", "target": "not_a_field", "confidence": 1, "rationale": "bad target"},
    ])
    out = {p["source"]: p for p in mapper.parse_llm_response(reply, profiles, CONTRACT)}
    assert out["txn_id"]["target"] == "transaction_id"
    assert out["store"]["target"] == UNMAPPED          # duplicate field use rejected
    assert out["amt"]["target"] == UNMAPPED            # invalid target rejected
    assert "ghost_column" not in out


def test_llm_failure_falls_back_to_heuristic():
    df = pd.read_csv(ROOT / "data" / "client_a.csv")
    boom = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: 1 / 0))
    out = mapper.propose_mapping_llm(profile_dataframe(df), CONTRACT, client=boom)
    assert {p["source"]: p["target"] for p in out}["amt"] == "amount"
    assert "LLM unavailable" in out[0]["rationale"]


# ---------- pipeline + quality ----------
@pytest.mark.parametrize("fname", ["client_a.csv", "client_b.csv", "client_c.csv", "client_d.csv"])
def test_golden_mapping_finds_exactly_the_injected_defects(fname):
    golden = json.loads((ROOT / "data" / "golden_mappings.json").read_text())[fname]
    df = pd.read_csv(ROOT / "data" / fname)
    _, _, rep = pipeline.run(df, [{"source": k, "target": v} for k, v in golden.items()], CONTRACT)
    counts = {(r["rule"], r["field"]): r["count"] for r in rep["rules"]}
    assert counts == {("required_value_missing", "amount"): 3,
                      ("duplicate_value", "transaction_id"): 2,
                      ("out_of_range", "transaction_date"): 2,
                      ("value_not_allowed", "currency"): 2,
                      ("value_not_allowed", "product_category"): 2}
    assert rep["valid_rows"] == 189 and rep["can_load"]


def test_cents_are_converted_to_units():
    df = pd.read_csv(ROOT / "data" / "client_c.csv")
    golden = json.loads((ROOT / "data" / "golden_mappings.json").read_text())["client_c.csv"]
    canon, _, _ = pipeline.run(df, [{"source": k, "target": v} for k, v in golden.items()], CONTRACT)
    first = df["value_cents"].dropna().iloc[0]
    assert canon["amount"].dropna().iloc[0] == round(first / 100, 2)


def test_missing_required_field_blocks_load():
    df = pd.read_csv(ROOT / "data" / "client_a.csv")
    mapping = [{"source": "txn_id", "target": "transaction_id"}]
    _, _, rep = pipeline.run(df, mapping, CONTRACT)
    assert not rep["can_load"]
    assert {"transaction_date", "amount", "currency"} <= set(rep["missing_required_fields"])


def test_validate_mapping_blocks_pii_and_duplicates():
    mapping = [{"source": "a", "target": "customer_ref"}, {"source": "b", "target": "customer_ref"}]
    problems = pipeline.validate_mapping(mapping, CONTRACT, pii_sources={"a"})
    assert any("sensitive" in p for p in problems)
    assert any("both" in p for p in problems)


def test_client_data_request_has_no_data_values():
    df = pd.read_csv(ROOT / "data" / "client_a.csv")
    golden = json.loads((ROOT / "data" / "golden_mappings.json").read_text())["client_a.csv"]
    _, _, rep = pipeline.run(df, [{"source": k, "target": v} for k, v in golden.items()], CONTRACT)
    text = quality.draft_client_data_request("client_a.csv", rep)
    assert "duplicate_value" in text and "@example.com" not in text


# ---------- audit ----------
def test_audit_log_roundtrip(tmp_path):
    p = tmp_path / "log.jsonl"
    audit.log_event(p, reviewer="r", column="amt", action="edited")
    audit.log_event(p, reviewer="r", column="ccy", action="approved_as_proposed")
    rows = audit.read_log(p)
    assert [r["column"] for r in rows] == ["amt", "ccy"] and "ts" in rows[0]


# ---------- evaluation ----------
def test_no_pii_leaks_in_heuristic_proposals_on_any_client():
    golden = json.loads((ROOT / "data" / "golden_mappings.json").read_text())
    for fname, g in golden.items():
        assert evaluate_client(fname, g, CONTRACT, use_llm=False)["pii_leaks"] == 0
