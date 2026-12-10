import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Every test run gets its own database built from the bundled snapshot.
os.environ["GS_ETF_DB"] = str(Path(tempfile.mkdtemp()) / "test.sqlite")


@pytest.fixture()
def conn():
    from gs_etf import store
    store.ensure_db()
    c = store.connect()
    yield c
    c.close()


@pytest.fixture()
def conn_with_holdings(conn):
    """Adds a few made-up holdings and prices, so overlap, look-through and performance can be tested."""
    with conn:
        conn.execute("DELETE FROM holdings"); conn.execute("DELETE FROM prices")
        conn.executemany("INSERT INTO holdings VALUES (?,?,?,?,?)", [
            ("GPIX", "AAPL", "Apple", 7.0, "2026-12-01"), ("GPIX", "MSFT", "Microsoft", 6.0, "2026-12-01"),
            ("GPIQ", "AAPL", "Apple", 8.0, "2026-12-01"), ("GPIQ", "NVDA", "Nvidia", 9.0, "2026-12-01"),
            ("GSLC", "MSFT", "Microsoft", 5.0, "2026-12-01")])
        conn.executemany("INSERT INTO prices VALUES (?,?,?)",
                         [("GPIX", f"2026-{m:02d}", 50 + m) for m in range(1, 13)])
    yield conn
    with conn:
        conn.execute("DELETE FROM holdings"); conn.execute("DELETE FROM prices")
