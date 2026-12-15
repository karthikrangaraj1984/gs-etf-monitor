"""MCP server: Goldman Sachs ETF Monitor tools, for Claude Desktop or Claude Code.

Run:  python -m gs_etf.server        (stdio transport)
"""
from __future__ import annotations

import json
from typing import Optional

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import analytics as a
from .store import ensure_db

INSTRUCTIONS = """Goldman Sachs Asset Management US-listed ETFs: assets, fees, yields, groups, active vs index,
holdings, overlap, look-through, and firm-level ETF facts (Innovator acquisition). Start with data_status to see
how fresh the data is. Always give as-of dates; 1-year change is price only; holdings are top holdings only."""

mcp = _Server("gs-etf-monitor", instructions=INSTRUCTIONS)


def _j(x) -> str:
    return json.dumps(x, default=str, indent=1)


@mcp.tool()
def data_status() -> str:
    """What is loaded and how fresh it is."""
    return _j(a.data_status())


@mcp.tool()
def franchise_summary(brand: Optional[str] = None) -> str:
    """Headline figures for the ETF range (all brands, or brand 'Goldman Sachs' or 'NEOS'), plus Goldman's firm-level
    ETF facts (Innovator and NEOS deals, total ETF assets)."""
    return _j(a.franchise_summary(brand))


@mcp.tool()
def group_breakdown(by: str = "fund_group", brand: Optional[str] = None) -> str:
    """Assets, fund count and asset-weighted fee by 'fund_group', 'approach' (Active / Index-based) or 'brand'
    (Goldman Sachs / NEOS), optionally within one brand."""
    return _j(a.group_breakdown(by, brand))


@mcp.tool()
def list_funds(fund_group: Optional[str] = None, approach: Optional[str] = None, sort_by: str = "aum",
               min_aum_usd_m: float = 0, max_expense_ratio_pct: Optional[float] = None,
               min_dividend_yield_pct: Optional[float] = None, limit: int = 50, brand: Optional[str] = None) -> str:
    """Screen and rank funds. sort_by: aum | expense_ratio | dividend_yield | change_1y. brand: Goldman Sachs | NEOS."""
    return _j(a.list_funds(fund_group, approach, sort_by, min_aum_usd_m, max_expense_ratio_pct,
                           min_dividend_yield_pct, limit, brand))


@mcp.tool()
def fund_profile(query: str) -> str:
    """One fund by ticker or name: figures, rank in group, peers, top holdings and sectors if loaded."""
    return _j(a.fund_profile(query))


@mcp.tool()
def compare_funds(tickers: list[str]) -> str:
    """Side-by-side figures for 2-6 funds, with holdings overlap where loaded."""
    return _j(a.compare_funds(tickers))


@mcp.tool()
def holdings_overlap(ticker_a: str, ticker_b: str) -> str:
    """Overlap of two funds' top holdings."""
    return _j(a.holdings_overlap(ticker_a, ticker_b))


@mcp.tool()
def lookthrough_holdings(top_n: int = 20, fund_group: Optional[str] = None) -> str:
    """Largest securities across all Goldman ETFs (weight x fund assets, summed)."""
    return _j(a.lookthrough_holdings(top_n, fund_group))


@mcp.tool()
def price_performance(tickers: Optional[list[str]] = None, months: int = 36) -> str:
    """Month-end price paths rebased to 100."""
    return _j(a.price_performance(tickers, months))


def main() -> None:
    ensure_db()
    mcp.run()


if __name__ == "__main__":
    main()
