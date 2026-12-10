"""Refresh live data from Yahoo Finance (optional; the app works on the bundled snapshot without it).

    python -m gs_etf.cli refresh                 # all funds: assets, fees, prices, holdings, sectors
    python -m gs_etf.cli refresh --tickers GPIX GPIQ

For each fund it updates, where Yahoo has a value:
  * total net assets and net expense ratio (otherwise the snapshot value stays, with its date)
  * month-end closing prices for the last 3 years, and the 1-year price change from them
  * top holdings (usually 10) and sector weights, for look-through and overlap

Needs `pip install yfinance` and internet access. Every value it writes keeps its own date and source.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date

from .store import now_iso

SOURCE = "Yahoo Finance via yfinance"


def _float(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v  # drop NaN


def _expense_ratio_pct(info: dict) -> float | None:
    v = _float(info.get("netExpenseRatio"))
    if v is None:
        v = _float(info.get("annualReportExpenseRatio"))
        if v is not None and v < 0.05:   # Yahoo sometimes gives this one as a fraction
            v *= 100
    return v


def refresh_fund(conn: sqlite3.Connection, ticker: str, yf) -> dict:
    t = yf.Ticker(ticker)
    today = date.today().isoformat()
    out = {"ticker": ticker, "assets": False, "prices": 0, "holdings": 0, "sectors": 0}

    info = {}
    try:
        info = t.info or {}
    except Exception as exc:  # network or parsing error: keep the snapshot values
        out["error"] = f"info: {exc}"
    aum = _float(info.get("totalAssets"))
    er = _expense_ratio_pct(info)
    yld = _float(info.get("yield"))
    if aum or er is not None:
        conn.execute(
            "UPDATE funds SET aum_usd = COALESCE(?, aum_usd), expense_ratio_pct = COALESCE(?, expense_ratio_pct), "
            "dividend_yield_pct = COALESCE(?, dividend_yield_pct), as_of = ?, source = ? WHERE ticker = ?",
            (aum, er, yld * 100 if yld is not None and yld < 1 else yld, today, SOURCE, ticker))
        out["assets"] = True

    try:
        hist = t.history(period="3y", interval="1mo", auto_adjust=False)
    except Exception as exc:
        hist = None
        out["error"] = f"history: {exc}"
    if hist is not None and len(hist):
        rows = [(ticker, idx.strftime("%Y-%m"), _float(row["Close"])) for idx, row in hist.iterrows()]
        rows = [r for r in rows if r[2] is not None]
        conn.execute("DELETE FROM prices WHERE ticker = ?", (ticker,))
        conn.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?)", rows)
        out["prices"] = len(rows)
        if len(rows) >= 13:
            last, year_ago = rows[-1][2], rows[-13][2]
            if year_ago:
                conn.execute("UPDATE funds SET change_1y_pct = ? WHERE ticker = ?",
                             (round(100 * (last / year_ago - 1), 2), ticker))

    try:
        fd = t.funds_data
        top = fd.top_holdings
        sect = fd.sector_weightings or {}
    except Exception:
        top, sect = None, {}
    if top is not None and len(top):
        conn.execute("DELETE FROM holdings WHERE ticker = ?", (ticker,))
        name_col = "Name" if "Name" in top.columns else top.columns[0]
        pct_col = "Holding Percent" if "Holding Percent" in top.columns else top.columns[-1]
        rows = [(ticker, str(sym), str(r[name_col]), 100 * float(r[pct_col]), today) for sym, r in top.iterrows()]
        conn.executemany("INSERT INTO holdings VALUES (?,?,?,?,?)", rows)
        out["holdings"] = len(rows)
    if sect:
        conn.execute("DELETE FROM sectors WHERE ticker = ?", (ticker,))
        rows = [(ticker, k.replace("_", " ").title(), 100 * float(v), today) for k, v in sect.items() if _float(v)]
        conn.executemany("INSERT INTO sectors VALUES (?,?,?,?)", rows)
        out["sectors"] = len(rows)
    return out


def refresh(conn: sqlite3.Connection, tickers: list[str] | None = None, verbose: bool = True) -> list[dict]:
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Refresh needs yfinance: pip install yfinance")
    tickers = [x.upper() for x in tickers] if tickers else [r[0] for r in conn.execute("SELECT ticker FROM funds ORDER BY aum_usd DESC")]
    results = []
    for tk in tickers:
        with conn:
            r = refresh_fund(conn, tk, yf)
        results.append(r)
        if verbose:
            print(f"{tk:6} assets={'yes' if r['assets'] else 'no ':3} prices={r['prices']:3} "
                  f"holdings={r['holdings']:3} sectors={r['sectors']:3} {r.get('error', '')}")
    with conn:
        conn.execute("INSERT INTO load_log VALUES (?,?,?)",
                     (now_iso(), "refresh", f"{len(results)} funds from {SOURCE}"))
    return results
