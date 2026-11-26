"""Load the data contract (contracts/client_transactions.yaml)."""
from pathlib import Path

import yaml

DEFAULT_CONTRACT = Path(__file__).resolve().parent.parent / "contracts" / "client_transactions.yaml"

# Special targets a column can be mapped to besides a contract field.
UNMAPPED = "__UNMAPPED__"   # reviewed, intentionally not loaded
EXCLUDE = "__EXCLUDE__"     # PII / PCI: dropped by policy


def load_contract(path=DEFAULT_CONTRACT) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def field_names(contract: dict) -> list[str]:
    return [f["name"] for f in contract["fields"]]


def get_field(contract: dict, name: str) -> dict:
    for f in contract["fields"]:
        if f["name"] == name:
            return f
    raise KeyError(name)


def valid_targets(contract: dict) -> list[str]:
    return field_names(contract) + [UNMAPPED, EXCLUDE]
