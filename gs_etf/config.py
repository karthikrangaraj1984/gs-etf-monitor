"""Paths and settings. Everything can be overridden with environment variables."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = Path(os.environ.get("GS_ETF_DATA", PROJECT_ROOT / "data"))
DB_PATH = Path(os.environ.get("GS_ETF_DB", DATA_DIR / "gs_etf.sqlite"))
SEED_DIR = PROJECT_ROOT / "data" / "seed"
FUNDS_SNAPSHOT = SEED_DIR / "funds_snapshot.csv"
NEOS_SNAPSHOT = SEED_DIR / "neos_snapshot.csv"
FRANCHISE_FACTS = SEED_DIR / "franchise.csv"
FUND_GROUPS = Path(os.environ.get("GS_ETF_GROUPS", PROJECT_ROOT / "config" / "fund_groups.csv"))

# Where the bundled snapshot came from. Refresh replaces assets and fees with live values where it can.
SNAPSHOT_AS_OF = "2026-10-26"
SNAPSHOT_SOURCE = "stockanalysis.com Goldman Sachs ETF provider list"
SNAPSHOT_URL = "https://stockanalysis.com/etf/provider/goldman-sachs/"
NEOS_AS_OF = "2026-12-13"
NEOS_SOURCE = "stockanalysis.com NEOS ETF provider list"
NEOS_URL = "https://stockanalysis.com/etf/provider/neos/"

# Brands covered. NEOS Investments was acquired by Goldman Sachs Asset Management on 2 December 2026;
# its funds keep the NEOS name. (file, brand, as_of, source)
SNAPSHOTS = [
    (FUNDS_SNAPSHOT, "Goldman Sachs", SNAPSHOT_AS_OF, SNAPSHOT_SOURCE),
    (NEOS_SNAPSHOT, "NEOS", NEOS_AS_OF, NEOS_SOURCE),
]
BRANDS = [b for _, b, _, _ in SNAPSHOTS]

GROUPS = [
    "US core equity",
    "Premium income",
    "International equity",
    "Active & thematic equity",
    "Fixed income",
    "Gold & alternatives",
]
APPROACHES = ["Index-based", "Active"]
