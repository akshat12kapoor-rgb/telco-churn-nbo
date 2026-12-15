"""Download and verify the IBM Telco Customer Churn dataset.

IBM's repository publishes the file as ``Telco-Customer-Churn.csv``. It is saved
locally under its better-known name, ``WA_Fn-UseC_-Telco-Customer-Churn.csv``.

Usage:
    python src/fetch_data.py            # download unless a verified copy exists
    python src/fetch_data.py --force    # always download again
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from pathlib import Path

import requests

DATA_URL = (
    "https://raw.githubusercontent.com/IBM/telco-customer-churn-on-icp4d/"
    "master/data/Telco-Customer-Churn.csv"
)
EXPECTED_SHA256 = "16320c9c1ec72448db59aa0a26a0b95401046bef5d02fd3aeb906448e3055e91"
EXPECTED_ROWS = 7043

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "WA_Fn-UseC_-Telco-Customer-Churn.csv"


def verify(content: bytes) -> None:
    """Raise ValueError unless content is exactly the expected dataset."""
    rows = sum(1 for _ in csv.DictReader(io.StringIO(content.decode("utf-8"))))
    if rows != EXPECTED_ROWS:
        raise ValueError(f"Row count mismatch: expected {EXPECTED_ROWS}, got {rows}")
    digest = hashlib.sha256(content).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError(f"SHA-256 mismatch: expected {EXPECTED_SHA256}, got {digest}")


def fetch(force: bool = False) -> Path:
    """Return the path to a verified raw CSV, downloading it if necessary."""
    if RAW_PATH.exists() and not force:
        verify(RAW_PATH.read_bytes())
        print(f"Verified existing file: {RAW_PATH.relative_to(PROJECT_ROOT)}")
        return RAW_PATH

    response = requests.get(DATA_URL, timeout=60)
    response.raise_for_status()
    verify(response.content)  # verify before writing, so a bad file is never saved
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_bytes(response.content)
    print(
        f"Downloaded {RAW_PATH.relative_to(PROJECT_ROOT)} "
        f"({EXPECTED_ROWS:,} rows, SHA-256 verified)"
    )
    return RAW_PATH


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="download again")
    fetch(force=parser.parse_args().force)
