"""SQLite store: schema, and loading the bundled snapshot.

Tables
  funds       one row per Goldman Sachs-branded US ETF (assets, fees, yield, 1-year change, group, approach)
  franchise   firm-level facts from Goldman's own releases (Innovator deal, total ETF assets)
  prices      month-end closing price per fund (filled by `refresh`)
  holdings    top holdings per fund (filled by `refresh`)
  sectors     sector weights per equity fund (filled by `refresh`)
  load_log    what was loaded, when, and from where
"""
from __future__ import annotations

import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS funds (
    ticker TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    fund_group TEXT,
    approach TEXT,
    aum_usd REAL,
    expense_ratio_pct REAL,
    dividend_yield_pct REAL,
    change_1y_pct REAL,
    as_of TEXT,
    source TEXT
);
CREATE TABLE IF NOT EXISTS franchise (
    metric TEXT PRIMARY KEY, value REAL, unit TEXT, as_of TEXT, source TEXT, url TEXT
);
CREATE TABLE IF NOT EXISTS prices (
    ticker TEXT, month TEXT, close REAL, PRIMARY KEY (ticker, month)
);
CREATE TABLE IF NOT EXISTS holdings (
    ticker TEXT, symbol TEXT, name TEXT, weight_pct REAL, as_of TEXT
);
CREATE TABLE IF NOT EXISTS sectors (
    ticker TEXT, sector TEXT, weight_pct REAL, as_of TEXT, PRIMARY KEY (ticker, sector)
);
CREATE TABLE IF NOT EXISTS load_log (
    at TEXT, step TEXT, detail TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def connect_ro(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    if not path.exists():
        raise FileNotFoundError(f"No database at {path}. Run `python -m gs_etf.cli init` first.")
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _num(x: str | None) -> float | None:
    x = (x or "").strip()
    return float(x) if x not in ("", "-") else None


def read_groups(path: Path | None = None) -> dict[str, tuple[str, str]]:
    with open(path or config.FUND_GROUPS, newline="", encoding="utf-8") as fh:
        return {r["ticker"].upper(): (r["fund_group"], r["approach"]) for r in csv.DictReader(fh)}


def load_snapshot(conn: sqlite3.Connection) -> int:
    """(Re)load the bundled fund snapshot and firm facts. Leaves prices and holdings alone."""
    groups = read_groups()
    rows = []
    with open(config.FUNDS_SNAPSHOT, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            t = r["ticker"].upper()
            g, a = groups.get(t, ("Unassigned", "Unknown"))
            rows.append((t, r["name"], g, a, _num(r["aum_usd"]), _num(r["expense_ratio_pct"]),
                         _num(r["dividend_yield_pct"]), _num(r["change_1y_pct"]),
                         config.SNAPSHOT_AS_OF, config.SNAPSHOT_SOURCE))
    with conn:
        conn.execute("DELETE FROM funds")
        conn.executemany("INSERT INTO funds VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        conn.execute("DELETE FROM franchise")
        with open(config.FRANCHISE_FACTS, newline="", encoding="utf-8") as fh:
            conn.executemany("INSERT INTO franchise VALUES (?,?,?,?,?,?)",
                             [(r["metric"], _num(r["value"]), r["unit"], r["as_of"], r["source"], r["url"])
                              for r in csv.DictReader(fh)])
        conn.execute("INSERT INTO load_log VALUES (?,?,?)",
                     (now_iso(), "snapshot", f"{len(rows)} funds from {config.SNAPSHOT_SOURCE}, as of {config.SNAPSHOT_AS_OF}"))
    return len(rows)


def ensure_db(path: Path | str | None = None) -> Path:
    """Create the database from the bundled snapshot if it does not exist yet."""
    path = Path(path or config.DB_PATH)
    if not path.exists():
        conn = connect(path)
        try:
            load_snapshot(conn)
        finally:
            conn.close()
    return path
