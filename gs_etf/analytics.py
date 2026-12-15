"""Questions the agent, the MCP server and the dashboard can ask. Every function returns plain data
(dicts and lists) with the as-of date and source of its figures, so answers can always cite them.

All take an optional `conn`; without one they open the default database read-only."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from . import config
from .store import connect_ro


@contextmanager
def _conn(conn: sqlite3.Connection | None):
    if conn is not None:
        yield conn
        return
    c = connect_ro()
    try:
        yield c
    finally:
        c.close()


def _rows(conn, sql: str, args=()) -> list[dict]:
    cur = conn.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _bn(v) -> float | None:
    return None if v is None else round(v / 1e9, 3)


def _fund_out(r: dict) -> dict:
    return {"ticker": r["ticker"], "name": r["name"], "brand": r["brand"], "fund_group": r["fund_group"], "approach": r["approach"],
            "aum_usd_bn": _bn(r["aum_usd"]), "expense_ratio_pct": r["expense_ratio_pct"],
            "dividend_yield_pct": r["dividend_yield_pct"], "change_1y_pct": r["change_1y_pct"],
            "as_of": r["as_of"], "source": r["source"]}


def _sources(conn) -> list[dict]:
    return _rows(conn, "SELECT brand, source, MIN(as_of) AS from_date, MAX(as_of) AS to_date, COUNT(*) AS funds "
                       "FROM funds GROUP BY brand, source ORDER BY brand, source")


def _brand_sql(brand: str | None, alias: str = "") -> tuple[str, tuple]:
    if not brand:
        return "1=1", ()
    if brand not in config.BRANDS:
        raise ValueError(f"brand must be one of {config.BRANDS}")
    return f"{alias}brand = ?", (brand,)


def _find(conn, query: str) -> dict:
    q = query.strip()
    r = _rows(conn, "SELECT * FROM funds WHERE UPPER(ticker) = UPPER(?)", (q,))
    if not r:
        r = _rows(conn, "SELECT * FROM funds WHERE name LIKE ? ORDER BY aum_usd DESC", (f"%{q}%",))
    if not r:
        raise LookupError(f"No Goldman Sachs or NEOS ETF matches '{query}'. Try a ticker such as GPIX or a word from the name.")
    return r[0]


# ---------------------------------------------------------------------------- tools

def data_status(conn=None) -> dict:
    """What is loaded and how fresh it is."""
    with _conn(conn) as c:
        n = c.execute("SELECT COUNT(*), SUM(aum_usd) FROM funds").fetchone()
        return {
            "funds": n[0], "total_aum_usd_bn": _bn(n[1]),
            "fund_sources": _sources(c),
            "funds_with_price_history": c.execute("SELECT COUNT(DISTINCT ticker) FROM prices").fetchone()[0],
            "funds_with_holdings": c.execute("SELECT COUNT(DISTINCT ticker) FROM holdings").fetchone()[0],
            "prices_through": c.execute("SELECT MAX(month) FROM prices").fetchone()[0],
            "holdings_as_of": c.execute("SELECT MAX(as_of) FROM holdings").fetchone()[0],
            "firm_facts_as_of": c.execute("SELECT MAX(as_of) FROM franchise").fetchone()[0],
            "last_loaded_at": c.execute("SELECT MAX(at) FROM load_log").fetchone()[0],
            "load_log": _rows(c, "SELECT * FROM load_log ORDER BY at DESC LIMIT 5"),
            "brands": _rows(c, "SELECT brand, COUNT(*) AS funds, ROUND(SUM(aum_usd) / 1e9, 3) AS aum_usd_bn, "
                               "MAX(as_of) AS as_of FROM funds GROUP BY brand ORDER BY SUM(aum_usd) DESC"),
            "scope": "US-listed ETFs under the Goldman Sachs brand, and under the NEOS brand (NEOS Investments was "
                     "acquired on 2 December 2026). Innovator defined-outcome ETFs (acquired April 2026) are covered "
                     "only as firm-level totals in franchise_summary.",
        }


def franchise_summary(brand: str | None = None, conn=None) -> dict:
    """Headline figures for the ETF range (all brands, or one brand), plus firm-level facts from Goldman's own releases."""
    bw, ba = _brand_sql(brand)
    with _conn(conn) as c:
        f = _rows(c, f"SELECT * FROM funds WHERE aum_usd IS NOT NULL AND {bw}", ba)
        total = sum(r["aum_usd"] for r in f)
        priced = [r for r in f if r["expense_ratio_pct"] is not None]
        w_er = sum(r["aum_usd"] * r["expense_ratio_pct"] for r in priced) / sum(r["aum_usd"] for r in priced)
        active = sum(r["aum_usd"] for r in f if r["approach"] == "Active")
        prem = sum(r["aum_usd"] for r in f if r["fund_group"] == "Premium income")
        top = sorted(f, key=lambda r: -r["aum_usd"])
        facts = {r["metric"]: r for r in _rows(c, "SELECT * FROM franchise")}
        by_brand = {}
        for r in f:
            b = by_brand.setdefault(r["brand"], {"brand": r["brand"], "funds": 0, "aum": 0.0})
            b["funds"] += 1; b["aum"] += r["aum_usd"]
        return {
            "brand": brand or "All brands",
            "funds": len(f),
            "by_brand": [{"brand": b["brand"], "funds": b["funds"], "aum_usd_bn": _bn(b["aum"]),
                          "share_pct": round(100 * b["aum"] / total, 1)}
                         for b in sorted(by_brand.values(), key=lambda b: -b["aum"])],
            "total_aum_usd_bn": _bn(total),
            "asset_weighted_expense_ratio_pct": round(w_er, 4),
            "active_share_of_assets_pct": round(100 * active / total, 1),
            "premium_income_aum_usd_bn": _bn(prem),
            "premium_income_share_pct": round(100 * prem / total, 1),
            "largest_fund": {"ticker": top[0]["ticker"], "aum_usd_bn": _bn(top[0]["aum_usd"]),
                             "share_pct": round(100 * top[0]["aum_usd"] / total, 1)},
            "top5_share_pct": round(100 * sum(r["aum_usd"] for r in top[:5]) / total, 1),
            "firm_facts": [{"metric": k, "value": v["value"], "unit": v["unit"], "as_of": v["as_of"],
                            "source": v["source"], "url": v["url"]} for k, v in facts.items()],
            "sources": _sources(c),
        }


def group_breakdown(by: str = "fund_group", brand: str | None = None, conn=None) -> dict:
    """Assets, fund count and asset-weighted fee per fund group ('fund_group'), management approach ('approach')
    or brand ('brand'), optionally within one brand."""
    if by not in ("fund_group", "approach", "brand"):
        raise ValueError("by must be 'fund_group', 'approach' or 'brand'")
    bw, ba = _brand_sql(brand, "f.")
    bw2, ba2 = _brand_sql(brand, "f2.")
    with _conn(conn) as c:
        rows = _rows(c, f"""
            SELECT {by} AS name, COUNT(*) AS funds, SUM(aum_usd) AS aum,
                   SUM(aum_usd * expense_ratio_pct) / SUM(CASE WHEN expense_ratio_pct IS NOT NULL THEN aum_usd END) AS w_er,
                   (SELECT ticker FROM funds f2 WHERE f2.{by} = f.{by} AND {bw2} ORDER BY aum_usd DESC LIMIT 1) AS largest
            FROM funds f WHERE aum_usd IS NOT NULL AND {bw} GROUP BY {by} ORDER BY aum DESC""", (*ba2, *ba))
        total = sum(r["aum"] for r in rows)
        return {"by": by, "brand": brand or "All brands", "groups": [{
            "name": r["name"], "funds": r["funds"], "aum_usd_bn": _bn(r["aum"]),
            "share_pct": round(100 * r["aum"] / total, 1),
            "asset_weighted_expense_ratio_pct": round(r["w_er"], 4) if r["w_er"] is not None else None,
            "largest_fund": r["largest"]} for r in rows], "sources": _sources(c)}


def list_funds(fund_group: str | None = None, approach: str | None = None, sort_by: str = "aum",
               min_aum_usd_m: float = 0, max_expense_ratio_pct: float | None = None,
               min_dividend_yield_pct: float | None = None, limit: int = 50, brand: str | None = None,
               conn=None) -> dict:
    """Screen the fund range. sort_by: aum | expense_ratio | dividend_yield | change_1y."""
    order = {"aum": "aum_usd DESC", "expense_ratio": "expense_ratio_pct ASC", "dividend_yield": "dividend_yield_pct DESC",
             "change_1y": "change_1y_pct DESC"}.get(sort_by)
    if order is None:
        raise ValueError("sort_by must be aum, expense_ratio, dividend_yield or change_1y")
    where, args = ["COALESCE(aum_usd, 0) >= ?"], [min_aum_usd_m * 1e6]
    if brand:
        bw, ba = _brand_sql(brand); where.append(bw); args += list(ba)
    if fund_group:
        where.append("fund_group = ?"); args.append(fund_group)
    if approach:
        where.append("approach = ?"); args.append(approach)
    if max_expense_ratio_pct is not None:
        where.append("expense_ratio_pct <= ?"); args.append(max_expense_ratio_pct)
    if min_dividend_yield_pct is not None:
        where.append("dividend_yield_pct >= ?"); args.append(min_dividend_yield_pct)
    with _conn(conn) as c:
        rows = _rows(c, f"SELECT * FROM funds WHERE {' AND '.join(where)} ORDER BY {order} NULLS LAST LIMIT ?",
                     (*args, int(limit)))
        return {"count": len(rows), "results": [_fund_out(r) for r in rows],
                "groups": config.GROUPS, "approaches": config.APPROACHES, "brands": config.BRANDS}


def fund_profile(query: str, conn=None) -> dict:
    """One fund, found by ticker or name: figures, rank in its group, cheaper or larger peers, top holdings, sectors."""
    with _conn(conn) as c:
        r = _find(c, query)
        peers = _rows(c, "SELECT * FROM funds WHERE fund_group = ? ORDER BY aum_usd DESC", (r["fund_group"],))
        rank = [p["ticker"] for p in peers].index(r["ticker"]) + 1
        hold = _rows(c, "SELECT symbol, name, weight_pct, as_of FROM holdings WHERE ticker = ? ORDER BY weight_pct DESC", (r["ticker"],))
        sect = _rows(c, "SELECT sector, weight_pct FROM sectors WHERE ticker = ? ORDER BY weight_pct DESC", (r["ticker"],))
        px = _rows(c, "SELECT month, close FROM prices WHERE ticker = ? ORDER BY month", (r["ticker"],))
        return {
            **_fund_out(r),
            "rank_in_group_by_assets": f"{rank} of {len(peers)}",
            "group_peers": [{"ticker": p["ticker"], "brand": p["brand"], "aum_usd_bn": _bn(p["aum_usd"]), "expense_ratio_pct": p["expense_ratio_pct"]}
                            for p in peers if p["ticker"] != r["ticker"]][:8],
            "top_holdings": hold or "Not loaded. Run `python -m gs_etf.cli refresh` to fetch holdings.",
            "sector_weights": sect or None,
            "price_months": len(px),
        }


def compare_funds(tickers: list[str], conn=None) -> dict:
    """Side-by-side figures for 2-6 funds, plus holdings overlap for each pair where holdings are loaded."""
    if not tickers or len(tickers) < 2:
        raise ValueError("Give at least two tickers")
    with _conn(conn) as c:
        funds = [_find(c, t) for t in tickers[:6]]
        out = {"funds": [_fund_out(f) for f in funds], "overlap": []}
        for i in range(len(funds)):
            for j in range(i + 1, len(funds)):
                ov = holdings_overlap(funds[i]["ticker"], funds[j]["ticker"], conn=c)
                if ov.get("loaded"):
                    out["overlap"].append({k: ov[k] for k in ("a", "b", "overlap_weight_pct", "common_holdings")})
        return out


def holdings_overlap(ticker_a: str, ticker_b: str, conn=None) -> dict:
    """Overlap of two funds' top holdings: sum over common securities of the smaller weight."""
    with _conn(conn) as c:
        a, b = _find(c, ticker_a)["ticker"], _find(c, ticker_b)["ticker"]
        ha = {r["symbol"]: r for r in _rows(c, "SELECT * FROM holdings WHERE ticker = ?", (a,))}
        hb = {r["symbol"]: r for r in _rows(c, "SELECT * FROM holdings WHERE ticker = ?", (b,))}
        if not ha or not hb:
            return {"a": a, "b": b, "loaded": False,
                    "note": "Holdings not loaded for one or both funds. Run `python -m gs_etf.cli refresh`."}
        common = sorted(set(ha) & set(hb), key=lambda s: -min(ha[s]["weight_pct"], hb[s]["weight_pct"]))
        return {"a": a, "b": b, "loaded": True,
                "overlap_weight_pct": round(sum(min(ha[s]["weight_pct"], hb[s]["weight_pct"]) for s in common), 2),
                "common_holdings": [{"symbol": s, "name": ha[s]["name"], f"{a}_pct": round(ha[s]["weight_pct"], 2),
                                     f"{b}_pct": round(hb[s]["weight_pct"], 2)} for s in common],
                "note": "Based on each fund's published top holdings only (usually the top 10).",
                "as_of": max(r["as_of"] for r in list(ha.values()) + list(hb.values()))}


def lookthrough_holdings(top_n: int = 20, fund_group: str | None = None, conn=None) -> dict:
    """Largest securities across all funds: each holding's weight times its fund's assets, summed."""
    with _conn(conn) as c:
        args: tuple = ()
        filt = ""
        if fund_group:
            filt, args = "AND f.fund_group = ?", (fund_group,)
        rows = _rows(c, f"""
            SELECT h.symbol, MAX(h.name) AS name, SUM(h.weight_pct / 100.0 * f.aum_usd) AS exposure,
                   COUNT(*) AS funds_holding, GROUP_CONCAT(f.ticker, ', ') AS fund_list, MAX(h.as_of) AS as_of
            FROM holdings h JOIN funds f ON f.ticker = h.ticker
            WHERE f.aum_usd IS NOT NULL {filt}
            GROUP BY h.symbol ORDER BY exposure DESC LIMIT ?""", (*args, int(top_n)))
        if not rows:
            return {"loaded": False, "note": "Holdings not loaded. Run `python -m gs_etf.cli refresh`."}
        covered = c.execute("SELECT COUNT(DISTINCT ticker) FROM holdings").fetchone()[0]
        return {"loaded": True, "funds_with_holdings": covered,
                "results": [{"symbol": r["symbol"], "name": r["name"], "exposure_usd_bn": _bn(r["exposure"]),
                             "funds_holding": r["funds_holding"], "fund_list": r["fund_list"], "as_of": r["as_of"]}
                            for r in rows],
                "note": "Top holdings only (usually 10 per fund), so totals understate full exposure."}


def price_performance(tickers: list[str] | None = None, months: int = 36, conn=None) -> dict:
    """Month-end prices rebased to 100, per fund, for the last `months` months. Needs refresh."""
    with _conn(conn) as c:
        tk = [_find(c, t)["ticker"] for t in tickers] if tickers else \
             [r[0] for r in c.execute("SELECT ticker FROM funds ORDER BY aum_usd DESC LIMIT 5")]
        series = []
        for t in tk:
            px = _rows(c, "SELECT month, close FROM prices WHERE ticker = ? ORDER BY month DESC LIMIT ?", (t, int(months)))[::-1]
            if px:
                base = px[0]["close"]
                series.append({"ticker": t, "from": px[0]["month"], "to": px[-1]["month"],
                               "change_pct": round(100 * (px[-1]["close"] / base - 1), 2),
                               "points": [{"month": p["month"], "index": round(100 * p["close"] / base, 2)} for p in px]})
        if not series:
            return {"loaded": False, "note": "Price history not loaded. Run `python -m gs_etf.cli refresh`."}
        return {"loaded": True, "series": series, "note": "Price only; excludes distributions."}
